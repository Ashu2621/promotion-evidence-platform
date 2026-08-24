from typing import Any

from agent_orchestrator.graph import source_records
from promotion_gateway.app import create_app
from promotion_gateway.proof import _citations_match_sources, build_claim_proofs

from agent_orchestrator import DocumentInput, SourceSegment


def _citation(document_id: str, quote: str) -> dict[str, object]:
    return {
        "document_id": document_id,
        "filename": f"{document_id}.txt",
        "line": 4,
        "quote": quote,
        "evidence_id": f"evidence_{document_id}",
    }


def test_proof_mode_exposes_bounded_read_endpoints() -> None:
    schema = create_app().openapi()
    paths = schema["paths"]

    assert "/api/v1/packets/{packet_id}/agent/runs" in paths
    assert "/api/v1/packets/{packet_id}/agent/runs/{run_id}/proof" in paths
    assert "/api/v1/packets/{packet_id}/agent/runs/{run_id}/proof/verify" in paths
    proof_parameters = paths[
        "/api/v1/packets/{packet_id}/agent/runs/{run_id}/proof"
    ]["get"]["parameters"]
    limits = {item["name"]: item["schema"].get("maximum") for item in proof_parameters}
    assert limits["claim_limit"] == 100
    assert limits["event_limit"] == 100


def test_incremental_proof_distinguishes_changed_and_preserved_claims() -> None:
    old_text = "Reduced request latency by 25 percent."
    new_text = "Reduced request latency by 31 percent."
    preserved_text = "Improved deployment reliability by 18 percent."
    old_hash = __import__("hashlib").sha256(old_text.encode()).hexdigest()
    new_hash = __import__("hashlib").sha256(new_text.encode()).hexdigest()
    preserved_hash = __import__("hashlib").sha256(preserved_text.encode()).hexdigest()
    state: dict[str, Any] = {
        "changed_document_ids": ["doc_changed"],
        "proposals": [
            {
                "id": "proposal_changed",
                "text": new_text,
                "citations": [_citation("doc_changed", new_text)],
            }
        ],
        "decisions": [
            {"proposal_id": "proposal_changed", "approved": True, "feedback": "Verified"}
        ],
        "superseded_claims": [
            {
                "id": "proposal_old",
                "text": old_text,
                "sha256": old_hash,
                "preserved": False,
                "citations": [_citation("doc_changed", old_text)],
            }
        ],
        "committed_claims": [
            {
                "id": "proposal_changed",
                "text": new_text,
                "sha256": new_hash,
                "preserved": False,
                "citations": [_citation("doc_changed", new_text)],
            },
            {
                "id": "proposal_preserved",
                "text": preserved_text,
                "sha256": preserved_hash,
                "preserved": True,
                "citations": [_citation("doc_stable", preserved_text)],
            },
        ],
        "unchanged_claim_hashes": {"proposal_preserved": preserved_hash},
    }

    proofs = build_claim_proofs(state, reveal_sources=True)

    assert [(proof.id, proof.hash_status) for proof in proofs] == [
        ("proposal_changed", "CHANGED"),
        ("proposal_preserved", "UNCHANGED"),
    ]
    assert proofs[0].before == old_text
    assert proofs[0].after == new_text
    assert proofs[0].changed_by_document is True
    assert proofs[1].before == proofs[1].after == preserved_text
    assert proofs[1].current_sha256 == preserved_hash
    assert proofs[0].citations[0].quote == new_text


def test_proof_sources_are_redacted_without_artifact_scope() -> None:
    text = "Increased retained revenue by 12 percent."
    state: dict[str, Any] = {
        "changed_document_ids": [],
        "proposals": [
            {
                "id": "proposal_restricted",
                "text": text,
                "citations": [_citation("doc_private", text)],
            }
        ],
        "decisions": [],
        "superseded_claims": [],
        "committed_claims": [],
        "unchanged_claim_hashes": {},
    }

    proof = build_claim_proofs(state, reveal_sources=False)[0]

    assert proof.citations[0].quote is None
    assert proof.citations[0].redacted is True
    assert proof.citations[0].filename == "doc_private.txt"


def test_source_verification_rejects_empty_or_tampered_citations() -> None:
    quote = "Reduced request latency by 31 percent."
    document = DocumentInput(
        id="doc_source",
        filename="doc_source.txt",
        content=quote,
        source_segments=(
            SourceSegment(
                chunk_id="chk_source",
                content=quote,
                source_locator={
                    "kind": "text",
                    "line_start": 8,
                    "line_end": 8,
                    "segments": [
                        {
                            "text_line_start": 1,
                            "text_line_end": 1,
                            "kind": "text",
                            "line_start": 8,
                            "line_end": 8,
                        }
                    ],
                },
            ),
        ),
    )
    citation = dict(source_records(document)[0])
    documents = {"doc_source": document}

    assert not _citations_match_sources([{"id": "claim", "citations": []}], documents)
    assert _citations_match_sources([{"id": "claim", "citations": [citation]}], documents)
    citation["quote"] = "Tampered quote"
    assert not _citations_match_sources(
        [{"id": "claim", "citations": [citation]}], documents
    )
