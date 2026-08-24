"""Render the final Task 4 Markdown write-up as a verified one-page PDF."""

from pathlib import Path

from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    FrameBreak,
    PageTemplate,
    Paragraph,
    Spacer,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "submission" / "ONE-PAGE-WRITE-UP.md"
OUTPUT = ROOT / "output" / "pdf" / "promotion-evidence-one-page-writeup.pdf"


def markdown_sections(text: str) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = []
    heading = ""
    paragraphs: list[str] = []
    buffer: list[str] = []
    for raw in text.splitlines()[1:]:
        line = raw.strip()
        if line.startswith("## "):
            if buffer:
                paragraphs.append(" ".join(buffer))
                buffer = []
            if heading:
                sections.append((heading, paragraphs))
            heading = line[3:]
            paragraphs = []
        elif not line:
            if buffer:
                paragraphs.append(" ".join(buffer))
                buffer = []
        else:
            buffer.append(line)
    if buffer:
        paragraphs.append(" ".join(buffer))
    if heading:
        sections.append((heading, paragraphs))
    return sections


def draw_page(canvas: object, document: object) -> None:
    del document
    canvas.saveState()
    width, height = letter
    canvas.setFillColor(colors.HexColor("#18352B"))
    canvas.rect(0, height - 0.72 * inch, width, 0.72 * inch, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 17)
    canvas.drawString(0.48 * inch, height - 0.39 * inch, "Promotion Evidence Platform")
    canvas.setFont("Helvetica", 8.2)
    canvas.drawRightString(
        width - 0.48 * inch,
        height - 0.38 * inch,
        "ONE-PAGE ENGINEERING WRITE-UP · ASHUTOSH",
    )
    canvas.setFillColor(colors.HexColor("#50645C"))
    canvas.setFont("Helvetica", 7.2)
    canvas.drawString(
        0.48 * inch,
        0.27 * inch,
        "Synthetic evidence only · raw measurements in docs/submission/raw/ · 20 August 2026",
    )
    canvas.restoreState()


def build() -> Path:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    width, height = letter
    margin = 0.48 * inch
    gutter = 0.24 * inch
    top = height - 0.86 * inch
    bottom = 0.42 * inch
    frame_width = (width - 2 * margin - gutter) / 2
    frames = [
        Frame(margin, bottom, frame_width, top - bottom, id="left", showBoundary=0),
        Frame(
            margin + frame_width + gutter,
            bottom,
            frame_width,
            top - bottom,
            id="right",
            showBoundary=0,
        ),
    ]
    document = BaseDocTemplate(
        str(OUTPUT),
        pagesize=letter,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=0.86 * inch,
        bottomMargin=bottom,
        title="Promotion Evidence Platform - One-Page Write-Up",
        author="Ashutosh",
    )
    document.addPageTemplates([PageTemplate(id="two-columns", frames=frames, onPage=draw_page)])

    sample = getSampleStyleSheet()
    heading = ParagraphStyle(
        "Section",
        parent=sample["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10.2,
        leading=12,
        textColor=colors.HexColor("#315521"),
        spaceBefore=7,
        spaceAfter=3,
        keepWithNext=True,
    )
    body = ParagraphStyle(
        "Body",
        parent=sample["BodyText"],
        fontName="Helvetica",
        fontSize=7.7,
        leading=9.65,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#202925"),
        spaceAfter=4.2,
    )
    story = []
    for index, (section, paragraphs) in enumerate(
        markdown_sections(SOURCE.read_text(encoding="utf-8"))
    ):
        if index == 2:
            story.append(FrameBreak())
        story.append(Paragraph(section.upper(), heading))
        for paragraph in paragraphs:
            story.append(Paragraph(paragraph, body))
        story.append(Spacer(1, 1.5))
    document.build(story)

    pages = len(PdfReader(str(OUTPUT)).pages)
    if pages != 1:
        raise RuntimeError(f"Write-up must be exactly one page; rendered {pages} pages")
    return OUTPUT


if __name__ == "__main__":
    print(build())
