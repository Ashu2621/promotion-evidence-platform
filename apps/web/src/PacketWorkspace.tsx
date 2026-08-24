import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createPacket,
  GatewayError,
  getCurrentSession,
  getEvidenceProcessingSummary,
  listArtifacts,
  listEvidenceChunks,
  listPackets,
  startDemoSession,
  uploadArtifact,
} from "./api";
import ReviewWorkspace from "./ReviewWorkspace";
import DocumentWorkspace from "./DocumentWorkspace";
import AgentWorkspace from "./AgentWorkspace";
import { beginOidcSignIn, productionAuthEnabled } from "./auth";

function errorMessage(error: unknown): string {
  return error instanceof GatewayError ? error.message : "The request could not be completed.";
}

export default function PacketWorkspace() {
  const queryClient = useQueryClient();
  const [selectedPacket, setSelectedPacket] = useState<string | null>(null);
  const [title, setTitle] = useState("Synthetic Staff Engineer packet");
  const [targetRole, setTargetRole] = useState("Staff Engineer");
  const [targetLevel, setTargetLevel] = useState("L6");
  const [file, setFile] = useState<File | null>(null);
  const [createKey, setCreateKey] = useState(() => `packet-${crypto.randomUUID()}`);
  const [uploadKey, setUploadKey] = useState(() => `artifact-${crypto.randomUUID()}`);
  const [packetCursor, setPacketCursor] = useState<string | undefined>();
  const [packetHistory, setPacketHistory] = useState<(string | undefined)[]>([]);
  const [chunkCursor, setChunkCursor] = useState<string | undefined>();
  const [chunkHistory, setChunkHistory] = useState<(string | undefined)[]>([]);
  const processingStartedAt = useRef<number | null>(null);
  const productionAuth = productionAuthEnabled();

  const session = useQuery({
    queryKey: ["current-session"],
    queryFn: ({ signal }) => getCurrentSession(signal),
    retry: false,
  });
  const packets = useQuery({
    queryKey: ["packets", packetCursor],
    queryFn: ({ signal }) => listPackets(packetCursor, signal),
    enabled: session.isSuccess,
  });
  const artifacts = useQuery({
    queryKey: ["artifacts", selectedPacket],
    queryFn: ({ signal }) => listArtifacts(selectedPacket ?? "", signal),
    enabled: selectedPacket !== null,
    refetchInterval: (query) =>
      query.state.data?.items.some((artifact) =>
        ["QUARANTINED", "SCANNING", "PARSING", "INDEXING"].includes(artifact.status),
      ) && processingStartedAt.current !== null
        && Date.now() - processingStartedAt.current < 120_000
        ? Math.min(15_000, 1500 + (Date.now() - processingStartedAt.current) / 10)
        : false,
  });
  const processing = useQuery({
    queryKey: ["evidence-processing", selectedPacket],
    queryFn: ({ signal }) => getEvidenceProcessingSummary(selectedPacket ?? "", signal),
    enabled: selectedPacket !== null,
    refetchInterval: (query) => {
      const current = query.state.data;
      if (!current || current.queued + current.running === 0) {
        processingStartedAt.current = null;
        return false;
      }
      processingStartedAt.current ??= Date.now();
      const elapsed = Date.now() - processingStartedAt.current;
      return elapsed < 120_000 ? Math.min(15_000, 1500 + elapsed / 10) : false;
    },
  });
  const chunks = useQuery({
    queryKey: ["evidence-chunks", selectedPacket, chunkCursor],
    queryFn: ({ signal }) => listEvidenceChunks(selectedPacket ?? "", chunkCursor, signal),
    enabled: selectedPacket !== null,
    refetchInterval: () => {
      if (!processing.data || processing.data.queued + processing.data.running === 0
        || processingStartedAt.current === null) return false;
      const elapsed = Date.now() - processingStartedAt.current;
      return elapsed < 120_000 ? Math.min(15_000, 1500 + elapsed / 10) : false;
    },
  });
  const activeProcessing = (processing.data?.queued ?? 0) + (processing.data?.running ?? 0);
  const previousActiveProcessing = useRef(0);
  useEffect(() => {
    const completed = previousActiveProcessing.current > 0 && activeProcessing === 0;
    previousActiveProcessing.current = activeProcessing;
    if (!completed || !selectedPacket) return;
    void Promise.all([
      queryClient.invalidateQueries({ queryKey: ["artifacts", selectedPacket] }),
      queryClient.invalidateQueries({ queryKey: ["evidence-chunks", selectedPacket] }),
      queryClient.invalidateQueries({ queryKey: ["packets"] }),
    ]);
  }, [activeProcessing, queryClient, selectedPacket]);
  const login = useMutation({
    mutationFn: startDemoSession,
    onSuccess: async (data) => {
      queryClient.setQueryData(["current-session"], data);
      await queryClient.invalidateQueries({
        predicate: (query) => query.queryKey[0] !== "current-session",
      });
    },
  });
  const productionLogin = useMutation({ mutationFn: beginOidcSignIn });
  const create = useMutation({
    mutationFn: createPacket,
    onSuccess: async (packet) => {
      setCreateKey(`packet-${crypto.randomUUID()}`);
      setSelectedPacket(packet.id);
      await queryClient.invalidateQueries({ queryKey: ["packets"] });
    },
  });
  const upload = useMutation({
    mutationFn: async (value: { file: File; idempotencyKey: string }) => {
      if (!selectedPacket) throw new Error("Select a packet first.");
      return uploadArtifact(selectedPacket, value.file, value.idempotencyKey);
    },
    onSuccess: async () => {
      setUploadKey(`artifact-${crypto.randomUUID()}`);
      setFile(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["artifacts", selectedPacket] }),
        queryClient.invalidateQueries({ queryKey: ["packets"] }),
        queryClient.invalidateQueries({ queryKey: ["evidence-processing", selectedPacket] }),
        queryClient.invalidateQueries({ queryKey: ["evidence-chunks", selectedPacket] }),
      ]);
    },
  });

  const packetItems = packets.data?.items ?? [];
  useEffect(() => {
    const firstPacket = packetItems[0];
    if (selectedPacket === null && firstPacket) {
      setSelectedPacket(firstPacket.id);
    }
  }, [packetItems, selectedPacket]);

  if (!session.isSuccess) {
    return (
      <section className="packetWorkspace" id="packets">
        <div>
          <p className="eyebrow">Durable workspace</p>
          <h2>Create a real local packet.</h2>
          <p className="workspaceCopy">{productionAuth
            ? "Sign in through the configured company identity provider."
            : "Start a synthetic local session. The browser receives an HttpOnly cookie; no API key enters the client bundle."}
          </p>
        </div>
        <div className="workspacePanel authPanel">
          <span className="stepTag">Authentication</span>
          <h3>{productionAuth ? "Company sign-in" : "Choose a synthetic role"}</h3>
          <p>{productionAuth
            ? "Tenant, user and scopes must already be provisioned by an administrator."
            : "Employee creates evidence. Reviewer controls mappings and claims."}</p>
          <div className="roleActions">
            {productionAuth
              ? <button type="button" onClick={() => productionLogin.mutate()} disabled={productionLogin.isPending}>
                  Sign in securely
                </button>
              : <>
                  <button type="button" onClick={() => login.mutate("employee")} disabled={login.isPending}>
                    Start employee session
                  </button>
                  <button type="button" onClick={() => login.mutate("reviewer")} disabled={login.isPending}>
                    Start reviewer session
                  </button>
                </>}
          </div>
          {(login.isError || productionLogin.isError) && <p className="formError" role="alert">
            {errorMessage(login.error ?? productionLogin.error)}
          </p>}
        </div>
      </section>
    );
  }

  const canWrite = session.data.persona === "employee";

  const selectPacket = (packetId: string | null) => {
    setSelectedPacket(packetId);
    setChunkCursor(undefined);
    setChunkHistory([]);
  };

  return (
    <section className="packetWorkspace" id="packets">
      <div className="workspaceHeader">
        <div>
          <p className="eyebrow">Durable workspace</p>
          <h2>Packet and evidence intake.</h2>
        </div>
        <div className="sessionControls">
          {selectedPacket && <a className="chatShortcut" href="#superdocs-chat">Open SuperDocs chat</a>}
          <span className="sessionBadge">{session.data.display_name} · {session.data.persona}</span>
          {!productionAuth && <button
            type="button"
            onClick={() => login.mutate(canWrite ? "reviewer" : "employee")}
            disabled={login.isPending}
            aria-busy={login.isPending}
          >
            {login.isPending ? "Switching role…" : `Switch to ${canWrite ? "reviewer" : "employee"}`}
          </button>}
          {login.isError && <p className="formError roleSwitchError" role="alert">
            {errorMessage(login.error)}
          </p>}
        </div>
      </div>

      <div className="workspaceColumns">
        <form
          className="workspacePanel"
          onSubmit={(event) => {
            event.preventDefault();
            if (!canWrite) {
              login.mutate("employee");
              return;
            }
            create.mutate({ title, target_role: targetRole, target_level: targetLevel,
              idempotencyKey: createKey });
          }}
        >
          <span className="stepTag">1 · Packet</span>
          <label>Packet title<input value={title} onChange={(event) => { setTitle(event.target.value); setCreateKey(`packet-${crypto.randomUUID()}`); }} minLength={3} maxLength={120} required /></label>
          <label>Target role<input value={targetRole} onChange={(event) => { setTargetRole(event.target.value); setCreateKey(`packet-${crypto.randomUUID()}`); }} required /></label>
          <label>Target level<input value={targetLevel} onChange={(event) => { setTargetLevel(event.target.value); setCreateKey(`packet-${crypto.randomUUID()}`); }} required /></label>
          <button
            type={canWrite ? "submit" : "button"}
            disabled={canWrite ? create.isPending : login.isPending}
            onClick={!canWrite ? () => login.mutate("employee") : undefined}
          >
            {!canWrite
              ? login.isPending ? "Switching role…" : "Switch to employee to create packet"
              : create.isPending ? "Creating…" : "Create packet"}
          </button>
          {create.isError && <p className="formError" role="alert">{errorMessage(create.error)}</p>}
        </form>

        <div className="workspacePanel">
          <span className="stepTag">2 · Select</span>
          <h3>Authorized packets</h3>
          {packets.isPending && <p>Loading canonical state…</p>}
          {packets.isError && <p className="formError" role="alert">{errorMessage(packets.error)}</p>}
          {!packets.isPending && packetItems.length === 0 && <p>No packets yet.</p>}
          <div className="packetList">
            {packetItems.map((packet) => (
              <button
                className={selectedPacket === packet.id ? "selected" : ""}
                key={packet.id}
                type="button"
                onClick={() => selectPacket(packet.id)}
              >
                <strong>{packet.title}</strong>
                <span>{packet.target_role} · {packet.target_level}</span>
                <em>{packet.status.replaceAll("_", " ")} · v{packet.version}</em>
              </button>
            ))}
          </div>
          {(packetHistory.length > 0 || packets.data?.page.has_more) && <nav className="pagination" aria-label="Packet pages">
            <button type="button" disabled={packetHistory.length === 0} onClick={() => {
              const previous = packetHistory.at(-1);
              setPacketHistory((current) => current.slice(0, -1));
              setPacketCursor(previous);
              selectPacket(null);
            }}>Previous</button>
            <button type="button" disabled={!packets.data?.page.next_cursor} onClick={() => {
              setPacketHistory((current) => [...current, packetCursor]);
              setPacketCursor(packets.data?.page.next_cursor ?? undefined);
              selectPacket(null);
            }}>Next</button>
          </nav>}
        </div>

        <form
          className="workspacePanel"
          onSubmit={(event) => {
            event.preventDefault();
            if (!canWrite) {
              login.mutate("employee");
              return;
            }
            if (file) upload.mutate({ file, idempotencyKey: uploadKey });
          }}
        >
          <span className="stepTag">3 · Evidence</span>
          <h3>Private artifact intake</h3>
          <p>{selectedPacket ? "PDF, DOCX, Markdown, TXT or KPI CSV." : "Select a packet first."}</p>
          <label className="fileInput">Synthetic evidence file<input type="file" accept=".pdf,.docx,.md,.markdown,.txt,.csv" onChange={(event) => { setFile(event.target.files?.[0] ?? null); setUploadKey(`artifact-${crypto.randomUUID()}`); }} disabled={!selectedPacket || !canWrite} /></label>
          <button
            type={canWrite ? "submit" : "button"}
            disabled={canWrite ? !selectedPacket || !file || upload.isPending : login.isPending}
            onClick={!canWrite ? () => login.mutate("employee") : undefined}
          >
            {!canWrite
              ? login.isPending ? "Switching role…" : "Switch to employee to upload evidence"
              : upload.isPending ? "Validating and storing…" : "Upload artifact"}
          </button>
          {upload.isError && <p className="formError" role="alert">{errorMessage(upload.error)}</p>}
          {upload.isSuccess && <p className="formSuccess" role="status">Artifact accepted into quarantine.</p>}
          {processing.data && (
            <p className="processingSummary" aria-live="polite">
              {activeProcessing > 0
                ? `Processing ${String(activeProcessing)} artifact(s)…`
                : `${String(processing.data.ready)} ready · ${String(processing.data.chunks)} evidence chunk(s)`}
            </p>
          )}
          {activeProcessing > 0 && processingStartedAt.current !== null
            && Date.now() - processingStartedAt.current >= 120_000 &&
            <p className="formError" role="alert">Processing has not advanced for two minutes.
              Refresh the status before retrying the upload.</p>}
          <ul className="artifactList">
            {(artifacts.data?.items ?? []).map((artifact) => (
              <li key={artifact.id}>
                <strong>{artifact.filename}</strong>
                <span>{artifact.status} · {(artifact.size_bytes / 1024).toFixed(1)} KiB</span>
                {artifact.classification && (
                  <small>
                    {artifact.classification.replaceAll("_", " ")} · {String(artifact.chunk_count)} chunk(s)
                  </small>
                )}
                {artifact.error_code && (
                  <small className="formError">
                    Review: {artifact.error_code.replaceAll("_", " ")}
                  </small>
                )}
              </li>
            ))}
          </ul>
          {(chunks.data?.items.length ?? 0) > 0 && (
            <div className="chunkPreview">
              <h4>Extracted evidence</h4>
              {chunks.data?.items.map((chunk) => (
                <blockquote key={chunk.id}>
                  <span>{chunk.source_locator.kind} · chunk {String(chunk.ordinal + 1)}</span>
                  {chunk.content}
                </blockquote>
              ))}
              {(chunkHistory.length > 0 || chunks.data?.has_more) && <nav className="pagination" aria-label="Evidence pages">
                <button type="button" disabled={chunkHistory.length === 0} onClick={() => {
                  const previous = chunkHistory.at(-1);
                  setChunkHistory((current) => current.slice(0, -1));
                  setChunkCursor(previous);
                }}>Previous evidence</button>
                <button type="button" disabled={!chunks.data?.next_cursor} onClick={() => {
                  setChunkHistory((current) => [...current, chunkCursor]);
                  setChunkCursor(chunks.data?.next_cursor ?? undefined);
                }}>Next evidence</button>
              </nav>}
            </div>
          )}
        </form>
      </div>
      {selectedPacket && (
        <ReviewWorkspace packetId={selectedPacket} canDecide={session.data.persona === "reviewer"} />
      )}
      {selectedPacket && <AgentWorkspace packetId={selectedPacket} persona={session.data.persona} />}
      {selectedPacket && <DocumentWorkspace packetId={selectedPacket} persona={session.data.persona} />}
    </section>
  );
}
