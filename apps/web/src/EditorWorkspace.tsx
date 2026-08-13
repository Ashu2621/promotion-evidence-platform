import { useEffect, useRef, useState } from "react";
import { Extension, mergeAttributes, Node } from "@tiptap/core";
import Bold from "@tiptap/extension-bold";
import Document from "@tiptap/extension-document";
import Heading from "@tiptap/extension-heading";
import { BulletList, ListItem, ListKeymap, OrderedList } from "@tiptap/extension-list";
import Paragraph from "@tiptap/extension-paragraph";
import Text from "@tiptap/extension-text";
import { EditorContent, useEditor } from "@tiptap/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  GatewayError,
  getEditorDocument,
  saveEditorDocument,
} from "./api";

const Article = Node.create({
  name: "article",
  group: "block",
  content: "block+",
  parseHTML: () => [{ tag: "article" }],
  renderHTML: ({ HTMLAttributes }) => ["article", mergeAttributes(HTMLAttributes), 0],
});

const Section = Node.create({
  name: "section",
  group: "block",
  content: "block+",
  parseHTML: () => [{ tag: "section" }],
  renderHTML: ({ HTMLAttributes }) => ["section", mergeAttributes(HTMLAttributes), 0],
});

const StableChunkIdentity = Extension.create({
  name: "stableChunkIdentity",
  addGlobalAttributes() {
    return [{
      types: ["heading", "paragraph", "listItem"],
      attributes: {
        dataChunkId: {
          default: null,
          parseHTML: (element) => element.getAttribute("data-chunk-id"),
          renderHTML: (attributes) => attributes.dataChunkId
            ? { "data-chunk-id": String(attributes.dataChunkId) }
            : {},
        },
      },
    }];
  },
});

const saveErrorMessage = (error: unknown) => error instanceof GatewayError
  ? error.message
  : "The controlled document could not be saved.";
const loadErrorMessage = (error: unknown) => error instanceof GatewayError
  ? error.message
  : "The controlled document could not be loaded.";

const chunkHtml = (html: string): Map<string, string> => {
  const root = new DOMParser().parseFromString(html, "text/html");
  const chunks = new Map<string, string>();
  for (const element of root.querySelectorAll<HTMLElement>("[data-chunk-id]")) {
    const id = element.dataset.chunkId;
    if (id) chunks.set(id, element.outerHTML);
  }
  return chunks;
};

const changedChunkIds = (beforeHtml: string, afterHtml: string): Set<string> => {
  const before = chunkHtml(beforeHtml);
  const after = chunkHtml(afterHtml);
  const changed = new Set<string>();
  for (const id of new Set([...before.keys(), ...after.keys()])) {
    if (before.get(id) !== after.get(id)) changed.add(id);
  }
  return changed;
};

export default function EditorWorkspace({ packetId, documentId, editable }: {
  packetId: string; documentId: string; editable: boolean;
}) {
  const client = useQueryClient();
  const touched = useRef(new Set<string>());
  const baselineHtml = useRef("");
  const baselineVersion = useRef<number | null>(null);
  const [touchedIds, setTouchedIds] = useState<string[]>([]);
  const [remoteUpdateAvailable, setRemoteUpdateAvailable] = useState(false);
  const [mergeConflictIds, setMergeConflictIds] = useState<string[]>([]);
  const source = useQuery({
    queryKey: ["editor-document", packetId, documentId],
    queryFn: ({ signal }) => getEditorDocument(packetId, documentId, signal),
    refetchOnWindowFocus: false,
  });
  const editor = useEditor({
    extensions: [
      Document, Article, Section, Paragraph, Text,
      Heading.configure({ levels: [1, 2, 3, 4, 5, 6] }),
      Bold, BulletList, OrderedList, ListItem, ListKeymap, StableChunkIdentity,
    ],
    editable,
    onUpdate: ({ editor: current }) => {
      const changed = changedChunkIds(baselineHtml.current, current.getHTML());
      touched.current = changed;
      setTouchedIds([...changed].sort());
    },
  });
  useEffect(() => editor.setEditable(editable), [editable, editor]);
  useEffect(() => {
    if (touchedIds.length === 0) return;
    const guard = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    globalThis.addEventListener("beforeunload", guard);
    return () => globalThis.removeEventListener("beforeunload", guard);
  }, [touchedIds.length]);
  useEffect(() => {
    if (!source.data) return;
    if (baselineVersion.current !== null
      && source.data.edit_version !== baselineVersion.current
      && touched.current.size > 0) {
      setRemoteUpdateAvailable(true);
      return;
    }
    editor.commands.setContent(source.data.content_html, { emitUpdate: false });
    baselineHtml.current = editor.getHTML();
    baselineVersion.current = source.data.edit_version;
    touched.current.clear();
    setTouchedIds([]);
    setRemoteUpdateAvailable(false);
    setMergeConflictIds([]);
  }, [editor, source.data?.edit_version, source.data?.content_html]);
  const save = useMutation({
    mutationFn: async ({ document, html, chunkIds, idempotencyKey }: {
      document: NonNullable<typeof source.data>; html: string; chunkIds: string[];
      idempotencyKey: string;
    }) => {
      return saveEditorDocument(
        packetId, document, html, chunkIds, idempotencyKey,
      );
    },
    onSuccess: async (saved) => {
      baselineHtml.current = editor.getHTML();
      baselineVersion.current = saved.edit_version;
      touched.current.clear();
      setTouchedIds([]);
      setRemoteUpdateAvailable(false);
      setMergeConflictIds([]);
      await Promise.all([
        client.invalidateQueries({ queryKey: ["editor-document", packetId, documentId] }),
        client.invalidateQueries({ queryKey: ["documents", packetId] }),
      ]);
    },
  });

  if (source.isLoading) return <div className="editorShell editorLoading">Loading editor…</div>;
  if (source.error) return <p className="formError" role="alert">{loadErrorMessage(source.error)}</p>;
  const mergeRemoteChanges = () => {
    if (!source.data) return;
    const localHtml = editor.getHTML();
    const localChanges = changedChunkIds(baselineHtml.current, localHtml);
    const remoteChanges = changedChunkIds(baselineHtml.current, source.data.content_html);
    const conflicts = [...localChanges].filter((id) => remoteChanges.has(id));
    if (conflicts.length > 0) {
      setMergeConflictIds(conflicts);
      return;
    }
    const merged = new DOMParser().parseFromString(source.data.content_html, "text/html");
    const local = new DOMParser().parseFromString(localHtml, "text/html");
    for (const id of localChanges) {
      const remoteElement = [...merged.querySelectorAll<HTMLElement>("[data-chunk-id]")]
        .find((element) => element.dataset.chunkId === id);
      const localElement = [...local.querySelectorAll<HTMLElement>("[data-chunk-id]")]
        .find((element) => element.dataset.chunkId === id);
      if (remoteElement && localElement) remoteElement.replaceWith(localElement.cloneNode(true));
      else if (remoteElement) remoteElement.remove();
      else if (localElement) merged.body.append(localElement.cloneNode(true));
    }
    editor.commands.setContent(merged.body.innerHTML, { emitUpdate: false });
    baselineHtml.current = source.data.content_html;
    baselineVersion.current = source.data.edit_version;
    touched.current = changedChunkIds(baselineHtml.current, editor.getHTML());
    setTouchedIds([...touched.current].sort());
    setRemoteUpdateAvailable(false);
    setMergeConflictIds([]);
  };
  return <section className="workspacePreview" aria-label="Identity-preserving document editor">
    <div className="editorShell">
      <div className="editorToolbar" aria-label="Editor toolbar">
        <button type="button" onClick={() => editor.chain().focus().toggleBold().run()}
          disabled={!editable}>Bold</button>
        <button type="button" onClick={() => editor.chain().focus().toggleBulletList().run()}
          disabled={!editable}>List</button>
        <span>{String(touchedIds.length)} modified chunk(s)</span>
        <button type="button" onClick={() => source.data && save.mutate({
          document: source.data, html: editor.getHTML(), chunkIds: [...touched.current].sort(),
          idempotencyKey: `document-content-${source.data.id}-${String(source.data.edit_version)}`,
        })} disabled={!editable || touchedIds.length === 0 || save.isPending || remoteUpdateAvailable}>
          {save.isPending ? "Saving…" : "Save controlled edit"}
        </button>
      </div>
      {remoteUpdateAvailable && <div className="editorConflict" role="alert">
        <p>A newer server version is available. Your unsaved work was preserved and was not overwritten.</p>
        <button type="button" onClick={mergeRemoteChanges}>Merge non-overlapping server changes</button>
        <button type="button" onClick={() => {
          if (!source.data) return;
          editor.commands.setContent(source.data.content_html, { emitUpdate: false });
          baselineHtml.current = editor.getHTML();
          baselineVersion.current = source.data.edit_version;
          touched.current.clear();
          setTouchedIds([]);
          setRemoteUpdateAvailable(false);
          setMergeConflictIds([]);
        }}>Discard local edits and reload</button>
        {mergeConflictIds.length > 0 && <p>Automatic merge stopped because both versions changed {String(mergeConflictIds.length)} same chunk(s). Copy your local text, then discard and reconcile those chunks manually.</p>}
      </div>}
      <EditorContent editor={editor} />
      <div className="evidenceNote">
        <span>Evidence gate</span> Stable chunk IDs and citation order are validated on every save.
      </div>
    </div>
    {save.error && <p className="formError" role="alert">{saveErrorMessage(save.error)}</p>}
  </section>;
}
