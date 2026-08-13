export interface ProposedChange {
  change_id: string;
  operation: "edit" | "create" | "delete";
  chunk_id: string | null;
  insert_after_chunk_id: string | null;
  old_html: string | null;
  new_html: string | null;
}

export interface ChangeDecision {
  change_id: string;
  decision: "APPROVE" | "REJECT";
  reason?: string;
}

export interface ChunkSnapshot {
  chunkId: string;
  text: string;
}

export interface WordApplication {
  changeId: string;
  targetChunkId: string;
  expectedText: string;
  replacementText: string;
  location: "replace" | "after";
}

const normalize = (value: string) => value.replace(/\s+/g, " ").trim();

export function htmlToText(value: string | null): string {
  if (!value) return "";
  const parsed = new DOMParser().parseFromString(value, "text/html");
  return normalize(parsed.body.textContent ?? "");
}

export function buildWordApplicationPlan(
  changes: ProposedChange[],
  decisions: ChangeDecision[],
  chunks: ChunkSnapshot[],
): WordApplication[] {
  const decisionById = new Map(decisions.map((item) => [item.change_id, item]));
  if (decisionById.size !== changes.length
      || changes.some((change) => !decisionById.has(change.change_id))) {
    throw new Error("Every proposed change requires one explicit decision.");
  }
  const chunkById = new Map<string, ChunkSnapshot>();
  for (const chunk of chunks) {
    if (chunkById.has(chunk.chunkId)) {
      throw new Error(`Word target '${chunk.chunkId}' is ambiguous.`);
    }
    chunkById.set(chunk.chunkId, chunk);
  }
  const targeted = new Set<string>();
  const plan: WordApplication[] = [];
  for (const change of changes) {
    const decision = decisionById.get(change.change_id);
    if (!decision) throw new Error("A proposed change is missing its decision.");
    if (decision.decision === "REJECT") {
      if (!decision.reason || decision.reason.trim().length < 3) {
        throw new Error("Rejected changes require revision feedback.");
      }
      continue;
    }
    const targetChunkId = change.operation === "create"
      ? change.insert_after_chunk_id
      : change.chunk_id;
    if (!targetChunkId) throw new Error("An approved change has no exact Word target.");
    const target = chunkById.get(targetChunkId);
    if (!target) throw new Error(`Word target '${targetChunkId}' is missing.`);
    if (targeted.has(targetChunkId)) {
      throw new Error(`More than one approved change targets '${targetChunkId}'.`);
    }
    targeted.add(targetChunkId);
    const expectedText = normalize(target.text);
    const proposalOldText = htmlToText(change.old_html);
    if (change.operation !== "create" && expectedText !== proposalOldText) {
      throw new Error(`Word target '${targetChunkId}' is stale; resync before applying.`);
    }
    plan.push({
      changeId: change.change_id,
      targetChunkId,
      expectedText,
      replacementText: change.operation === "delete" ? "" : htmlToText(change.new_html),
      location: change.operation === "create" ? "after" : "replace",
    });
  }
  return plan;
}

const tagFor = (chunkId: string) => `promotion-chunk:${chunkId}`;

async function currentChunkSnapshots(): Promise<ChunkSnapshot[]> {
  return Word.run(async (context) => {
    const controls = context.document.contentControls;
    controls.load("items/tag,text");
    await context.sync();
    return controls.items
      .filter((item) => item.tag.startsWith("promotion-chunk:"))
      .map((item) => ({
        chunkId: item.tag.slice("promotion-chunk:".length),
        text: item.text,
      }));
  });
}

export async function validateWordChanges(
  changes: ProposedChange[], decisions: ChangeDecision[],
): Promise<WordApplication[]> {
  return buildWordApplicationPlan(changes, decisions, await currentChunkSnapshots());
}

export async function applyWordPlan(plan: WordApplication[]): Promise<number> {
  return Word.run(async (context) => {
    const controls = context.document.contentControls;
    controls.load("items/tag,text");
    await context.sync();
    let applied = 0;
    for (const change of plan) {
      const matches = controls.items.filter((item) => item.tag === tagFor(change.targetChunkId));
      if (matches.length !== 1) {
        throw new Error(`Word target '${change.targetChunkId}' is missing or ambiguous.`);
      }
      const control = matches[0];
      const existing = normalize(control.text);
      if (change.location === "replace" && existing === normalize(change.replacementText)) {
        continue;
      }
      if (existing !== change.expectedText) {
        throw new Error(`Word target '${change.targetChunkId}' changed; no edit was applied.`);
      }
      if (change.location === "replace") {
        control.insertText(change.replacementText, Word.InsertLocation.replace);
      } else {
        control.getRange(Word.RangeLocation.after).insertText(
          change.replacementText, Word.InsertLocation.replace,
        );
      }
      applied += 1;
    }
    await context.sync();
    return applied;
  });
}

export async function synchronizeWordChunks(contentHtml: string): Promise<number> {
  const parsed = new DOMParser().parseFromString(contentHtml, "text/html");
  const blocks = [...parsed.querySelectorAll<HTMLElement>("[data-chunk-id]")].map((element) => ({
    chunkId: element.dataset.chunkId ?? "",
    text: normalize(element.textContent ?? ""),
  }));
  if (!blocks.length || blocks.some((item) => !item.chunkId || !item.text)) {
    throw new Error("Backend document did not contain mappable stable chunks.");
  }
  return Word.run(async (context) => {
    const paragraphs = context.document.body.paragraphs;
    const controls = context.document.contentControls;
    paragraphs.load("items/text");
    controls.load("items/tag");
    await context.sync();
    const existing = new Set(controls.items.map((item) => item.tag));
    const consumed = new Set<number>();
    let mapped = 0;
    for (const block of blocks) {
      if (existing.has(tagFor(block.chunkId))) {
        mapped += 1;
        continue;
      }
      const matches = paragraphs.items
        .map((paragraph, index) => ({ paragraph, index }))
        .filter((item) => !consumed.has(item.index) && normalize(item.paragraph.text) === block.text);
      if (matches.length !== 1) {
        throw new Error(`Chunk '${block.chunkId}' cannot be mapped to one exact Word paragraph.`);
      }
      const match = matches[0];
      consumed.add(match.index);
      const control = match.paragraph.insertContentControl();
      control.tag = tagFor(block.chunkId);
      control.title = `Promotion Evidence: ${block.chunkId}`;
      control.cannotEdit = false;
      control.cannotDelete = true;
      mapped += 1;
    }
    await context.sync();
    return mapped;
  });
}
