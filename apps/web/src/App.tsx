import { lazy, Suspense } from "react";
import { useQuery } from "@tanstack/react-query";
import { getHealth, getSuperDocsStatus } from "./api";

const PacketWorkspace = lazy(() => import("./PacketWorkspace"));

const workflow = [
  ["01", "Evidence intake", "Upload and normalize synthetic source files."],
  ["02", "Criteria mapping", "Find coverage, gaps and conflicts."],
  ["03", "Human review", "Approve claims and exact document proposals."],
  ["04", "Verified export", "Reparse DOCX/PDF and preserve the audit trail."],
];

export function App() {
  const health = useQuery({
    queryKey: ["gateway-health"],
    queryFn: ({ signal }) => getHealth(signal),
    retry: 1,
    refetchInterval: 15_000,
  });
  const superdocs = useQuery({
    queryKey: ["superdocs-status"],
    queryFn: ({ signal }) => getSuperDocsStatus(signal),
    retry: 1,
    refetchInterval: 30_000,
  });
  const gatewayOnline = health.isSuccess;
  const providerReady = superdocs.data?.configured === true;

  return (
    <main>
      <header className="topbar">
        <a className="brand" href="#top" aria-label="Promotion Evidence home">
          <span className="brandMark" aria-hidden="true">PE</span>
          <span>Promotion Evidence</span>
        </a>
        <div className="statusCluster" aria-label="System status">
          <span className={`statusDot ${gatewayOnline ? "online" : "offline"}`} />
          Gateway {gatewayOnline ? "online" : "offline"}
        </div>
      </header>

      <section className="hero" id="top">
        <div>
          <p className="eyebrow">Evidence-grounded promotion packet</p>
          <h1>Build a case that stays tied to the source.</h1>
          <p className="lede">
            One controlled workspace for evidence, review decisions, document updates and a
            verifiable final export.
          </p>
          <div className="heroActions">
            <a className="primaryAction" href="#packets">Start local workflow</a>
            <a href="#workflow">See the workflow</a>
          </div>
        </div>
        <aside className="signalCard" aria-label="Development readiness">
          <p className="cardLabel">Development readiness</p>
          <div className="metric"><strong>{gatewayOnline ? "Ready" : "Waiting"}</strong><span>API gateway</span></div>
          <div className="metric"><strong>{providerReady ? "Configured" : "Key needed"}</strong><span>SuperDocs backend</span></div>
          <div className="metric"><strong>Ask every time</strong><span>AI approval mode</span></div>
        </aside>
      </section>

      <section className="workflow" id="workflow">
        <div className="sectionHeading">
          <p className="eyebrow">Controlled workflow</p>
          <h2>Every important effect has a checkpoint.</h2>
        </div>
        <div className="workflowGrid">
          {workflow.map(([number, title, text]) => (
            <article key={number}>
              <span>{number}</span>
              <h3>{title}</h3>
              <p>{text}</p>
            </article>
          ))}
        </div>
      </section>

      <Suspense fallback={<div className="packetWorkspace">Loading packet workspace…</div>}>
        <PacketWorkspace />
      </Suspense>

    </main>
  );
}
