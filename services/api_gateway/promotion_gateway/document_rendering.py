import hashlib
import io
import re
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
from typing import ClassVar
from uuid import NAMESPACE_URL, uuid5

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from pypdf import PdfReader
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


@dataclass(frozen=True, slots=True)
class DocumentClaim:
    ordinal: int
    criterion_title: str
    content: str
    marker: str
    quote: str
    filename: str
    locator: dict[str, object]


class _BlockParser(HTMLParser):
    block_tags: ClassVar[frozenset[str]] = frozenset(
        {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.current_tag: str | None = None
        self.current_text: list[str] = []
        self.blocks: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.block_tags:
            self._flush()
            self.current_tag = tag

    def handle_endtag(self, tag: str) -> None:
        if tag == self.current_tag:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self.current_tag is not None:
            self.current_text.append(data)

    def _flush(self) -> None:
        if self.current_tag is not None:
            value = re.sub(r"\s+", " ", "".join(self.current_text)).strip()
            if value:
                self.blocks.append((self.current_tag, value))
        self.current_tag = None
        self.current_text = []

    def close(self) -> None:
        super().close()
        self._flush()


def _html_blocks(content_html: str) -> list[tuple[str, str]]:
    parser = _BlockParser()
    parser.feed(content_html)
    parser.close()
    if not parser.blocks:
        raise ValueError("document HTML did not contain renderable blocks")
    return parser.blocks


def build_html(title: str, role: str, level: str, claims: list[DocumentClaim]) -> str:
    def chunk_id(value: str) -> str:
        return str(uuid5(NAMESPACE_URL, f"promotion-evidence-platform:{value}"))

    sections = "".join(
        f'<section><h2 data-chunk-id="{chunk_id(f"criterion:{c.ordinal}")}">'
        f"{escape(c.criterion_title)}</h2>"
        f'<p data-chunk-id="{chunk_id(f"claim:{c.ordinal}")}">'
        f"{escape(c.content)} <strong>{c.marker}</strong></p></section>"
        for c in claims
    )
    sources = "".join(
        f'<li data-chunk-id="{chunk_id(f"source:{c.ordinal}")}"><strong>{c.marker}</strong> '
        f"{escape(c.filename)}: &quot;{escape(c.quote)}&quot;</li>"
        for c in claims
    )
    return (
        f'<article><h1 data-chunk-id="{chunk_id("title")}">{escape(title)}</h1>'
        f'<p data-chunk-id="{chunk_id("target")}">Target: {escape(role)} - '
        f"{escape(level)}</p>"
        f'<h2 data-chunk-id="{chunk_id("evidence-heading")}">Promotion evidence</h2>'
        f'{sections}<h2 data-chunk-id="{chunk_id("register-heading")}">'
        f"Evidence register</h2><ol>{sources}</ol>"
        "</article>"
    )


def render_docx(title: str, role: str, level: str, claims: list[DocumentClaim]) -> bytes:
    document = Document()
    section = document.sections[0]
    section.top_margin = section.right_margin = section.bottom_margin = section.left_margin = (
        Inches(1)
    )
    normal = document.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.1
    for name, size in (("Heading 1", 16), ("Heading 2", 13), ("Heading 3", 12)):
        style = document.styles[name]
        style.font.name = "Calibri"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(46, 116, 181)
    heading = document.add_paragraph()
    heading.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = heading.add_run(title)
    run.bold = True
    run.font.size = Pt(24)
    run.font.color.rgb = RGBColor(11, 37, 69)
    document.add_paragraph(f"Target role: {role} | Target level: {level}")
    document.add_heading("Promotion evidence", level=1)
    for claim in claims:
        document.add_heading(claim.criterion_title, level=2)
        paragraph = document.add_paragraph(claim.content + " ")
        marker = paragraph.add_run(claim.marker)
        marker.bold = True
        marker.font.color.rgb = RGBColor(46, 116, 181)
    document.add_heading("Evidence register", level=1)
    for claim in claims:
        paragraph = document.add_paragraph(style="List Number")
        paragraph.add_run(f"{claim.marker} {claim.filename}: ").bold = True
        paragraph.add_run(claim.quote)
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def render_pdf(title: str, role: str, level: str, claims: list[DocumentClaim]) -> bytes:
    output = io.BytesIO()
    styles = getSampleStyleSheet()
    story = [
        Paragraph(escape(title), styles["Title"]),
        Paragraph(f"Target role: {escape(role)} | Target level: {escape(level)}", styles["Normal"]),
        Spacer(1, 0.2 * inch),
        Paragraph("Promotion evidence", styles["Heading1"]),
    ]
    for claim in claims:
        story.extend(
            [
                Paragraph(escape(claim.criterion_title), styles["Heading2"]),
                Paragraph(f"{escape(claim.content)} <b>{claim.marker}</b>", styles["BodyText"]),
                Spacer(1, 0.08 * inch),
            ]
        )
    story.append(Paragraph("Evidence register", styles["Heading1"]))
    for claim in claims:
        story.append(
            Paragraph(
                f"<b>{claim.marker} {escape(claim.filename)}</b>: {escape(claim.quote)}",
                styles["BodyText"],
            )
        )
    SimpleDocTemplate(
        output,
        pagesize=letter,
        rightMargin=inch,
        leftMargin=inch,
        topMargin=inch,
        bottomMargin=inch,
    ).build(story)
    return output.getvalue()


def render_html_docx(content_html: str) -> bytes:
    document = Document()
    section = document.sections[0]
    section.top_margin = section.right_margin = section.bottom_margin = section.left_margin = (
        Inches(1)
    )
    normal = document.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    for tag, value in _html_blocks(content_html):
        if tag == "h1":
            document.add_heading(value, level=0)
        elif tag in {"h2", "h3", "h4", "h5", "h6"}:
            document.add_heading(value, level=min(int(tag[1]), 3))
        elif tag == "li":
            document.add_paragraph(value, style="List Bullet")
        elif tag == "blockquote":
            paragraph = document.add_paragraph(value)
            paragraph.paragraph_format.left_indent = Inches(0.3)
        else:
            document.add_paragraph(value)
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def render_html_pdf(content_html: str) -> bytes:
    output = io.BytesIO()
    styles = getSampleStyleSheet()
    story = []
    for tag, value in _html_blocks(content_html):
        if tag == "h1":
            style = styles["Title"]
        elif tag in {"h2", "h3", "h4", "h5", "h6"}:
            style = styles["Heading2"] if tag != "h2" else styles["Heading1"]
        else:
            style = styles["BodyText"]
        prefix = "• " if tag == "li" else ""
        story.extend([Paragraph(prefix + escape(value), style), Spacer(1, 0.08 * inch)])
    SimpleDocTemplate(
        output,
        pagesize=letter,
        rightMargin=inch,
        leftMargin=inch,
        topMargin=inch,
        bottomMargin=inch,
    ).build(story)
    return output.getvalue()


def verify_export(
    content: bytes, file_format: str, claims: list[DocumentClaim]
) -> dict[str, object]:
    if file_format == "DOCX":
        parsed = "\n".join(p.text for p in Document(io.BytesIO(content)).paragraphs)
    elif file_format == "PDF":
        parsed = "\n".join(
            page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages
        )
    else:
        raise ValueError("unsupported export format")
    normalized = re.sub(r"\s+", " ", parsed).strip()
    missing_claims = [
        c.marker for c in claims if re.sub(r"\s+", " ", c.content).strip() not in normalized
    ]
    missing_markers = [c.marker for c in claims if c.marker not in parsed]
    missing_quotes = [
        c.marker for c in claims if re.sub(r"\s+", " ", c.quote).strip() not in normalized
    ]
    verified = not (missing_claims or missing_markers or missing_quotes)
    return {
        "verified": verified,
        "sha256": hashlib.sha256(content).hexdigest(),
        "claim_count": len(claims),
        "missing_claims": missing_claims,
        "missing_markers": missing_markers,
        "missing_quotes": missing_quotes,
    }
