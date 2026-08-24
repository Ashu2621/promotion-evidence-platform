import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  decideAgentBranch,
  GatewayError,
  getAgentRun,
  listAgentRuns,
  reviewAgentRun,
  startAgentRun,
  type AgentCitation,
} from "./api";

function errorMessage(error: unknown): string {
  return error instanceof GatewayError ? error.message : "The agent action could not be completed.";
}

function sourceLabel(citation: AgentCitation): string {
  const locator = Object.entries(citation.source_locator)
    .map(([key, value]) => `${key.replaceAll("_", " ")} ${String(value)}`)
    .join(" · ");
  return `${citation.filename}${locator ? ` · ${locator}` : ` · line ${String(citation.line)}`}`;
}

export default function AgentWorkspace({ packetId, persona }: {
  packetId: string;
  persona: string;
}) {
  const queryClient = useQueryClient();
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [proposalDecisions, setProposalDecisions] = useState<Record<string, boolean>>({});
  const [findingDecisions, setFindingDecisions] = useState<Record<string, boolean>>({});
  const canStart = persona === "employee";
  const canDecide = persona === "reviewer";
  const runs = useQuery({
    queryKey: ["agent-runs", packetId],
    queryFn: ({ signal }) => listAgentRuns(packetId, signal),
    refetchInterval: 10_000,
  });
  useEffect(() => {
    if (!selectedRunId && runs.data?.items[0]) setSelectedRunId(runs.data.items[0].id);
  }, [runs.data, selectedRunId]);
  const run = useQuery({
    queryKey: ["agent-run", packetId, selectedRunId],
    queryFn: ({ signal }) => getAgentRun(packetId, selectedRunId ?? "", signal),
    enabled: selectedRunId !== null,
    refetchInterval: (query) =>
      ["STARTING", "RUNNING"].includes(query.state.data?.status ?? "") ? 2_000 : false,
  });
  useEffect(() => {
    setProposalDecisions({});
    setFindingDecisions({});
  }, [selectedRunId, run.data?.status]);

  const refresh = async (runId?: string) => {
    if (runId) setSelectedRunId(runId);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["agent-runs", packetId] }),
      queryClient.invalidateQueries({ queryKey: ["agent-run", packetId, runId ?? selectedRunId] }),
    ]);
  };
  const start = useMutation({
    mutationFn: (recovery: boolean) =>
      startAgentRun(packetId, `agent-start-${crypto.randomUUID()}`, recovery),
    onSuccess: async (result) => refresh(result.id),
  });
  const branch = useMutation({
    mutationFn: (decision: "retry" | "skip" | "escalate") => {
      if (!selectedRunId) throw new Error("Select a run first.");
      return decideAgentBranch(
        packetId, selectedRunId, decision, `agent-branch-${crypto.randomUUID()}`,
      );
    },
    onSuccess: async (result) => refresh(result.id),
  });
  const review = useMutation({
    mutationFn: () => {
      if (!selectedRunId || !run.data) throw new Error("Select a run first.");
      return reviewAgentRun(
        packetId,
        selectedRunId,
        run.data.proposals.map((proposal) => ({
          proposal_id: proposal.id,
          approved: proposalDecisions[proposal.id] ?? false,
        })),
        run.data.findings.map((finding) => ({
          finding_id: finding.id,
          approved: findingDecisions[finding.id] ?? false,
        })),
        `agent-review-${crypto.randomUUID()}`,
      );
    },
    onSuccess: async (result) => refresh(result.id),
  });
  const allDecided = useMemo(() => {
    if (!run.data) return false;
    return run.data.proposals.every((item) => item.id in proposalDecisions)
      && run.data.findings.every((item) => item.id in findingDecisions);
  }, [findingDecisions, proposalDecisions, run.data]);
  const mutationError = start.error ?? branch.error ?? review.error;

  return <section className="agentWorkspace" id="agent-workflow" aria-label="Durable agent workflow">
    <div className="reviewHeader">
      <div>
        <p className="eyebrow">Task 1 · Durable agent</p>
        <h3>Plan, inspect, branch and approve every item</h3>
        <p>Each claim carries its canonical chunk plus exact PDF page, DOCX block, CSV row or text line.</p>
      </div>
      <div className="agentActions">
        <button type="button" disabled={!canStart || start.isPending}
          onClick={() => start.mutate(false)}>Start grounded run</button>
        <button type="button" disabled={!canStart || start.isPending}
          onClick={() => start.mutate(true)}>Start recovery demo</button>
      </div>
    </div>
    {!canStart && <p className="workspaceHint">Switch to employee to start a run. Switch back to reviewer for branch and item decisions.</p>}
    {mutationError && <p className="formError" role="alert">{errorMessage(mutationError)}</p>}
    <div className="agentLayout">
      <aside className="agentRunList">
        <h4>Durable runs</h4>
        {runs.isPending && <p>Loading runs…</p>}
        {(runs.data?.items ?? []).map((item) => <button
          type="button" key={item.id} className={selectedRunId === item.id ? "selected" : ""}
          onClick={() => setSelectedRunId(item.id)}>
          <strong>{item.id}</strong><span>{item.status}</span>
        </button>)}
        {runs.data?.items.length === 0 && <p>No agent runs yet.</p>}
      </aside>
      <div className="agentDetail">
        {run.isError && <p className="formError" role="alert">{errorMessage(run.error)}</p>}
        {!run.data && !run.isError && <p>Select or start a run to inspect its plan.</p>}
        {run.data && <>
          <div className="agentSummary">
            <span className="coverageState">{run.data.status}</span>
            <strong>{run.data.execution_plan.join(" → ") || "Planning"}</strong>
            <small>{run.data.planning_reason || "The corpus is being inventoried."}</small>
          </div>
          <ol className="stageTrace">
            {run.data.stage_trace.map((stage, index) => <li key={`${stage.stage}-${String(index)}`}>
              <strong>{stage.stage}</strong><span>{stage.outcome}</span>
              <small>{stage.duration_ms.toFixed(3)} ms</small>
            </li>)}
          </ol>
          {run.data.status === "BRANCH_REQUIRED" && <div className="branchGate">
            <h4>Path-changing decision required</h4>
            <p>{run.data.interrupt?.failed_stage}: {run.data.interrupt?.message}</p>
            <div className="roleActions">
              {(["retry", "skip", "escalate"] as const).map((decision) => <button
                type="button" key={decision} disabled={!canDecide || branch.isPending}
                onClick={() => branch.mutate(decision)}>{decision}</button>)}
            </div>
          </div>}
          {run.data.status === "AWAITING_REVIEW" && <div className="agentReviewGate">
            <h4>Item-level human gate</h4>
            {run.data.zero_findings && <p className="formSuccess">No rule violations or conflicts found. This is an explicit zero-findings result.</p>}
            {run.data.proposals.map((proposal) => <article key={proposal.id}>
              <strong>{proposal.text}</strong>
              {proposal.citations.map((citation) => <div className="agentCitation" key={citation.evidence_id}>
                <span>{sourceLabel(citation)}</span><blockquote>{citation.quote}</blockquote>
              </div>)}
              <div className="roleActions">
                <button type="button" className={proposalDecisions[proposal.id] === true ? "selected" : ""}
                  onClick={() => setProposalDecisions((current) => ({ ...current, [proposal.id]: true }))}>Approve</button>
                <button type="button" className={proposalDecisions[proposal.id] === false ? "selected" : ""}
                  onClick={() => setProposalDecisions((current) => ({ ...current, [proposal.id]: false }))}>Reject</button>
              </div>
            </article>)}
            {run.data.findings.map((finding) => <article key={finding.id}>
              <strong>{finding.code} · {finding.severity}</strong><p>{finding.message}</p>
              <div className="roleActions">
                <button type="button" className={findingDecisions[finding.id] === true ? "selected" : ""}
                  onClick={() => setFindingDecisions((current) => ({ ...current, [finding.id]: true }))}>Accept finding</button>
                <button type="button" className={findingDecisions[finding.id] === false ? "selected" : ""}
                  onClick={() => setFindingDecisions((current) => ({ ...current, [finding.id]: false }))}>Dismiss finding</button>
              </div>
            </article>)}
            <button type="button" disabled={!canDecide || !allDecided || review.isPending}
              onClick={() => review.mutate()}>Commit reviewed items</button>
            {!canDecide && <p className="workspaceHint">Reviewer role is required to commit decisions.</p>}
          </div>}
          {run.data.status === "COMPLETE" && <div className="formSuccess">
            Complete · {String(run.data.committed_claims.length)} grounded claim(s) · result {run.data.result_hash.slice(0, 12)}…
          </div>}
        </>}
      </div>
    </div>
  </section>;
}
