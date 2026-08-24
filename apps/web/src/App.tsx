import { lazy, Suspense, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { getHealth, getSuperDocsStatus } from "./api";

const PacketWorkspace = lazy(() => import("./PacketWorkspace"));

const workflow = [
  {
    number: "01",
    title: "Evidence intake",
    text: "Upload and normalize source files in a private, controlled workspace.",
    state: "Collect",
    icon: "document",
  },
  {
    number: "02",
    title: "Criteria mapping",
    text: "Surface coverage, missing proof and conflicting evidence against the rubric.",
    state: "Ground",
    icon: "mapping",
  },
  {
    number: "03",
    title: "Human review",
    text: "Approve claims and exact document changes before anything is applied.",
    state: "Control",
    icon: "review",
  },
  {
    number: "04",
    title: "Verified export",
    text: "Reparse DOCX and PDF outputs while preserving the complete audit trail.",
    state: "Deliver",
    icon: "export",
  },
] as const;

function Icon({ name }: { name: "document" | "mapping" | "review" | "export" | "shield" | "arrow" }) {
  const paths: Record<typeof name, ReactNode> = {
    document: <><path d="M7 3.75h6l4 4v12.5H7z"/><path d="M13 3.75v4h4M9.75 12h4.5M9.75 15.5h4.5"/></>,
    mapping: <><circle cx="7" cy="7" r="2.25"/><circle cx="17" cy="7" r="2.25"/><circle cx="12" cy="17" r="2.25"/><path d="m8.9 8.2 2 6.5m4.2-6.5-2 6.5M9.25 7h5.5"/></>,
    review: <><path d="M8 4.25h8v3.5H8zM6.25 6h-1.5v14h14V6h-1.5"/><path d="m8.75 14 2.1 2.1 4.65-5"/></>,
    export: <><path d="M13.5 4.25h5.25V9.5M18.5 4.5l-7.25 7.25"/><path d="M10 6H5.25v12.75H18v-5"/></>,
    shield: <><path d="M12 3.25 19 6v5.3c0 4.5-2.7 7.65-7 9.45-4.3-1.8-7-4.95-7-9.45V6z"/><path d="m8.75 11.8 2.1 2.1 4.45-4.65"/></>,
    arrow: <><path d="M5 12h13M14 8l4 4-4 4"/></>,
  };
  return <svg aria-hidden="true" className="uiIcon" viewBox="0 0 24 24">
    <g fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.7">
      {paths[name]}
    </g>
  </svg>;
}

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
    <main className="appShell">
      <header className="topbar">
        <div className="topbarInner">
          <a className="brand" href="#top" aria-label="Promotion Evidence home">
            <span className="brandMark" aria-hidden="true"><Icon name="shield" /></span>
            <span className="brandCopy"><strong>Promotion Evidence</strong><small>Controlled packet workspace</small></span>
          </a>
          <nav className="mainNav" aria-label="Primary navigation">
            <a href="#workflow">Process</a>
            <a href="#packets">Workspace</a>
            <a href="#superdocs-chat">SuperDocs</a>
          </nav>
          <div className="topbarActions">
            <a className="docsLink" href="http://127.0.0.1:8000/api/docs" target="_blank" rel="noreferrer">API docs</a>
            <div className={`statusCluster ${gatewayOnline ? "isOnline" : "isOffline"}`} aria-label="System status">
              <span className={`statusDot ${gatewayOnline ? "online" : "offline"}`} />
              <span>Gateway {gatewayOnline ? "online" : "offline"}</span>
            </div>
          </div>
        </div>
      </header>

      <section className="hero" id="top">
        <div className="heroCopy">
          <p className="eyebrow">Evidence-grounded promotion packet</p>
          <h1>Build a case that stays tied to the source.</h1>
          <p className="lede">
            Turn scattered evidence into a reviewer-ready promotion packet with source-linked
            claims, explicit human decisions and verified final documents.
          </p>
          <div className="heroActions">
            <a className="primaryAction" href="#packets">Open workspace <Icon name="arrow" /></a>
            <a className="secondaryAction" href="#workflow">Review the process</a>
          </div>
          <div className="assuranceRow" aria-label="Workflow assurances">
            <span><Icon name="shield" /> Source-linked</span>
            <span><Icon name="review" /> Human-approved</span>
            <span><Icon name="export" /> Audit-ready</span>
          </div>
        </div>

        <aside className="signalCard" aria-label="Development readiness">
          <div className="signalHeader">
            <div>
              <p className="cardLabel">Workspace status</p>
              <h2>Ready for controlled work</h2>
            </div>
            <span className="liveBadge"><i /> Live</span>
          </div>
          <div className="readinessList">
            <div className="metric">
              <span className={`metricIcon ${gatewayOnline ? "ready" : "waiting"}`}><Icon name="mapping" /></span>
              <div><strong>{gatewayOnline ? "Ready" : "Waiting"}</strong><span>API gateway</span></div>
              <small>{health.data ? `v${health.data.version}` : "Checking"}</small>
            </div>
            <div className="metric">
              <span className={`metricIcon ${providerReady ? "ready" : "waiting"}`}><Icon name="document" /></span>
              <div><strong>{providerReady ? "Configured" : "Key needed"}</strong><span>SuperDocs backend</span></div>
              <small>{providerReady ? "Connected" : "Local mode"}</small>
            </div>
            <div className="metric">
              <span className="metricIcon ready"><Icon name="review" /></span>
              <div><strong>Ask every time</strong><span>AI approval mode</span></div>
              <small>Protected</small>
            </div>
          </div>
          <p className="signalNote"><Icon name="shield" /> System checks refresh automatically. No secret enters the browser bundle.</p>
        </aside>
      </section>

      <section className="workflow" id="workflow">
        <div className="sectionHeading">
          <div>
            <p className="eyebrow">Controlled workflow</p>
            <h2>From source evidence to a verified packet.</h2>
          </div>
          <p>Every meaningful change is visible, resumable and gated by an explicit checkpoint.</p>
        </div>
        <div className="workflowGrid">
          {workflow.map(({ number, title, text, state, icon }) => (
            <article key={number}>
              <div className="workflowTopline">
                <span className="workflowIcon"><Icon name={icon} /></span>
                <span className="workflowNumber">{number}</span>
              </div>
              <h3>{title}</h3>
              <p>{text}</p>
              <span className="workflowState">{state}</span>
            </article>
          ))}
        </div>
      </section>

      <Suspense fallback={<div className="packetWorkspace workspaceLoading">Loading packet workspace…</div>}>
        <PacketWorkspace />
      </Suspense>
    </main>
  );
}
