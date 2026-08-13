import io
import re
import zipfile
from dataclasses import dataclass
from enum import StrEnum


class ScanDisposition(StrEnum):
    CLEAN = "CLEAN"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True, slots=True)
class ScanResult:
    disposition: ScanDisposition
    code: str


_EICAR_MARKER = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
_PDF_ACTIVE_MARKERS = (b"/JavaScript", b"/JS", b"/Launch", b"/OpenAction")
_EXTERNAL_RELATIONSHIP = re.compile(
    rb"TargetMode\s*=\s*[\"']External[\"']",
    flags=re.IGNORECASE,
)


def scan_artifact(content: bytes, artifact_type: str) -> ScanResult:
    """Apply deterministic fail-closed checks before any parser sees the bytes.

    This is a local policy scanner adapter, not a replacement for an enterprise AV engine.
    It blocks the standard EICAR test marker and routes active document content for review.
    """

    if _EICAR_MARKER in content:
        return ScanResult(ScanDisposition.BLOCKED, "MALWARE_TEST_SIGNATURE")
    if artifact_type == "PDF" and any(marker in content for marker in _PDF_ACTIVE_MARKERS):
        return ScanResult(ScanDisposition.MANUAL_REVIEW, "PDF_ACTIVE_CONTENT")
    if artifact_type == "DOCX":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                names = {name.lower() for name in archive.namelist()}
                if any(name.endswith("vbaproject.bin") for name in names):
                    return ScanResult(ScanDisposition.MANUAL_REVIEW, "DOCX_MACRO_CONTENT")
                for name in names:
                    if not name.endswith(".rels"):
                        continue
                    if _EXTERNAL_RELATIONSHIP.search(archive.read(name)):
                        return ScanResult(
                            ScanDisposition.MANUAL_REVIEW,
                            "DOCX_EXTERNAL_RELATIONSHIP",
                        )
        except (KeyError, OSError, zipfile.BadZipFile):
            return ScanResult(ScanDisposition.BLOCKED, "DOCX_PACKAGE_UNREADABLE")
    return ScanResult(ScanDisposition.CLEAN, "POLICY_SCAN_CLEAN")
