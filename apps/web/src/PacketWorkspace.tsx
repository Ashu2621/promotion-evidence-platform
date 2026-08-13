import { useEffect, useState } from "react";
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
  const productionAuth = productionAuthEnabled();

  const session = useQuery({
    queryKey: ["current-session"],
    queryFn: ({ signal }) => getCurrentSession(signal),
    retry: false,
  });
  const packets = useQuery({
    queryKey: ["packets"],
    queryFn: ({ signal }) => listPackets(signal),
    enabled: session.isSuccess,
  });
  const artifacts = useQuery({
    queryKey: ["artifacts", selectedPacket],
    queryFn: ({ signal }) => listArtifacts(selectedPacket ?? "", signal),
    enabled: selectedPacket !== null,
    refetchInterval: (query) =>
      query.state.data?.items.some((artifact) =>
        ["QUARANTINED", "SCANNING", "PARSING", "INDEXING"].includes(artifact.status),
      ) ? 1500 : false,
  });
  const processing = useQuery({
    queryKey: ["evidence-processing", selectedPacket],
    queryFn: ({ signal }) => getEvidenceProcessingSummary(selectedPacket ?? "", signal),
    enabled: selectedPacket !== null,
    refetchInterval: (query) => {
      const current = query.state.data;
      return current && current.queued + current.running > 0 ? 1500 : false;
    },
  });
  const chunks = useQuery({
    queryKey: ["evidence-chunks", selectedPacket],
    queryFn: ({ signal }) => listEvidenceChunks(selectedPacket ?? "", signal),
    enabled: selectedPacket !== null,
    refetchInterval: processing.data && processing.data.queued + processing.data.running > 0
      ? 1500
      : false,
  });
  const activeProcessing = (processing.data?.queued ?? 0) + (processing.data?.running ?? 0);
  useEffect(() => {
    if (!processing.data || activeProcessing > 0 || !selectedPacket) return;
    void Promise.all([
      queryClient.invalidateQueries({ queryKey: ["artifacts", selectedPacket] }),
      queryClient.invalidateQueries({ queryKey: ["evidence-chunks", selectedPacket] }),
      queryClient.invalidateQueries({ queryKey: ["packets"] }),
    ]);
  }, [activeProcessing, processing.data, queryClient, selectedPacket]);
  const login = useMutation({
    mutationFn: startDemoSession,
    onSuccess: async (data) => {
      queryClient.setQueryData(["current-session"], data);
      await queryClient.invalidateQueries({ queryKey: ["packets"] });
    },
  });
  const productionLogin = useMutation({ mutationFn: beginOidcSignIn });
  const create = useMutation({
    mutationFn: createPacket,
    onSuccess: async (packet) => {
      setSelectedPacket(packet.id);
      await queryClient.invalidateQueries({ queryKey: ["packets"] });
    },
  });
  const upload = useMutation({
    mutationFn: async () => {
      if (!selectedPacket || !file) throw new Error("Select a packet and file first.");
      return uploadArtifact(selectedPacket, file);
    },
    onSuccess: async () => {
      setFile(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["artifacts", selectedPacket] }),
        queryClient.invalidateQueries({ queryKey: ["packets"] }),
        queryClient.invalidateQueries({ queryKey: ["evidence-processing", selectedPacket] }),
        queryClient.invalidateQueries({ queryKey: ["evidence-chunks", selectedPacket] }),
      ]);
    },
  });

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

  const packetItems = packets.data?.items ?? [];
  const canWrite = session.data.persona === "employee";

  return (
    <section className="packetWorkspace" id="packets">
      <div className="workspaceHeader">
        <div>
          <p className="eyebrow">Durable workspace</p>
          <h2>Packet and evidence intake.</h2>
        </div>
        <div className="sessionControls">
          <span className="sessionBadge">{session.data.display_name} · {session.data.persona}</span>
          {!productionAuth && <button
            type="button"
            onClick={() => login.mutate(canWrite ? "reviewer" : "employee")}
            disabled={login.isPending}
          >
            Switch to {canWrite ? "reviewer" : "employee"}
          </button>}
        </div>
      </div>

      <div className="workspaceColumns">
        <form
          className="workspacePanel"
          onSubmit={(event) => {
            event.preventDefault();
            create.mutate({ title, target_role: targetRole, target_level: targetLevel });
          }}
        >
          <span className="stepTag">1 · Packet</span>
          <label>Packet title<input value={title} onChange={(event) => setTitle(event.target.value)} minLength={3} maxLength={120} required /></label>
          <label>Target role<input value={targetRole} onChange={(event) => setTargetRole(event.target.value)} required /></label>
          <label>Target level<input value={targetLevel} onChange={(event) => setTargetLevel(event.target.value)} required /></label>
          <button type="submit" disabled={create.isPending || !canWrite}>
            {!canWrite ? "Employee role required" : create.isPending ? "Creating…" : "Create packet"}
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
                onClick={() => setSelectedPacket(packet.id)}
              >
                <strong>{packet.title}</strong>
                <span>{packet.target_role} · {packet.target_level}</span>
                <em>{packet.status.replaceAll("_", " ")} · v{packet.version}</em>
              </button>
            ))}
          </div>
        </div>

        <form
          className="workspacePanel"
          onSubmit={(event) => {
            event.preventDefault();
            upload.mutate();
          }}
        >
          <span className="stepTag">3 · Evidence</span>
          <h3>Private artifact intake</h3>
          <p>{selectedPacket ? "PDF, DOCX, Markdown, TXT or KPI CSV." : "Select a packet first."}</p>
          <label className="fileInput">Synthetic evidence file<input type="file" accept=".pdf,.docx,.md,.markdown,.txt,.csv" onChange={(event) => setFile(event.target.files?.[0] ?? null)} disabled={!selectedPacket || !canWrite} /></label>
          <button type="submit" disabled={!selectedPacket || !file || upload.isPending || !canWrite}>
            {!canWrite ? "Employee role required" : upload.isPending ? "Validating and storing…" : "Upload artifact"}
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
              {chunks.data?.items.slice(0, 3).map((chunk) => (
                <blockquote key={chunk.id}>
                  <span>{chunk.source_locator.kind} · chunk {String(chunk.ordinal + 1)}</span>
                  {chunk.content}
                </blockquote>
              ))}
            </div>
          )}
        </form>
      </div>
      {selectedPacket && (
        <ReviewWorkspace packetId={selectedPacket} canDecide={session.data.persona === "reviewer"} />
      )}
      {selectedPacket && <DocumentWorkspace packetId={selectedPacket} persona={session.data.persona} />}
    </section>
  );
}
