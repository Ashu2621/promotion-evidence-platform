from promotion_gateway.document_rendering import (
    DocumentClaim,
    render_docx,
    render_html_docx,
    render_html_pdf,
    render_pdf,
    verify_export,
)


def _claims() -> list[DocumentClaim]:
    return [
        DocumentClaim(
            ordinal=1,
            criterion_title="Measurable impact",
            content="Reduced service latency by 42 percent.",
            marker="[C1]",
            quote="Reduced service latency by 42 percent.",
            filename="impact.txt",
            locator={"kind": "text", "line_start": 1, "line_end": 1},
        )
    ]


def test_docx_and_pdf_reparse_with_claims_and_exact_citations() -> None:
    claims = _claims()
    docx = render_docx("Promotion brief", "Staff Engineer", "L6", claims)
    pdf = render_pdf("Promotion brief", "Staff Engineer", "L6", claims)

    docx_result = verify_export(docx, "DOCX", claims)
    pdf_result = verify_export(pdf, "PDF", claims)

    assert docx_result["verified"] is True
    assert pdf_result["verified"] is True
    assert docx.startswith(b"PK")
    assert pdf.startswith(b"%PDF")


def test_verification_fails_when_claim_is_not_present() -> None:
    claims = _claims()
    other = [
        DocumentClaim(
            1,
            "Impact",
            "Different claim.",
            "[C1]",
            "Different quote.",
            "other.txt",
            {"kind": "text"},
        )
    ]
    content = render_docx("Promotion brief", "Staff Engineer", "L6", other)

    result = verify_export(content, "DOCX", claims)

    assert result["verified"] is False
    assert result["missing_claims"] == ["[C1]"]


def test_provider_html_exports_preserve_approved_grounding() -> None:
    html = (
        '<article><h1 data-chunk-id="title">Phase 5 verified</h1>'
        '<p data-chunk-id="claim">Reduced service latency by 42 percent. '
        '<strong>[C1]</strong></p><li data-chunk-id="source"><strong>[C1]</strong> '
        "impact.txt: Reduced service latency by 42 percent.</li></article>"
    )
    claims = _claims()

    for file_format, content in (
        ("DOCX", render_html_docx(html)),
        ("PDF", render_html_pdf(html)),
    ):
        assert verify_export(content, file_format, claims)["verified"] is True
