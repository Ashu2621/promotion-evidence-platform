from evidence_worker.chunking import chunk_units
from evidence_worker.embeddings import local_hash_embedding
from evidence_worker.extractors import extract_artifact
from evidence_worker.scanner import ScanDisposition, scan_artifact


def test_text_extraction_preserves_line_locators_and_chunks() -> None:
    extracted = extract_artifact(
        b"Led reliability program\nReduced incidents by 42 percent\n",
        "TEXT",
        "evidence.txt",
    )
    chunks = chunk_units(
        extracted.units,
        maximum_chars=256,
        artifact_version_public_id="av_synthetic_test",
    )

    assert extracted.classification == "PROJECT_EVIDENCE"
    assert len(chunks) == 1
    assert chunks[0].source_locator == {
        "kind": "text",
        "line_start": 1,
        "line_end": 2,
        "segments": [
            {
                "text_line_start": 1,
                "text_line_end": 1,
                "kind": "text",
                "line_start": 1,
                "line_end": 1,
            },
            {
                "text_line_start": 2,
                "text_line_end": 2,
                "kind": "text",
                "line_start": 2,
                "line_end": 2,
            },
        ],
    }
    assert chunks[0].content == "Led reliability program\nReduced incidents by 42 percent"


def test_scanner_blocks_standard_malware_test_signature() -> None:
    content = (
        b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$"
        b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
    )

    result = scan_artifact(content, "TEXT")

    assert result.disposition is ScanDisposition.BLOCKED
    assert result.code == "MALWARE_TEST_SIGNATURE"


def test_local_hash_embedding_is_deterministic_and_normalized() -> None:
    first = local_hash_embedding("source-linked promotion evidence", 64)
    second = local_hash_embedding("source-linked promotion evidence", 64)

    assert first == second
    assert abs(sum(value * value for value in first) - 1.0) < 1e-9


def test_classifier_matches_whole_words_not_substrings() -> None:
    extracted = extract_artifact(
        b"Led the operating model for a reliability project.\n",
        "TEXT",
        "evidence.txt",
    )

    assert extracted.classification == "PROJECT_EVIDENCE"
