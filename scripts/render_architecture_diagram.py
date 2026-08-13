"""Render the one-page submission architecture diagram as a polished PDF."""

from __future__ import annotations

import math
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "output" / "pdf" / "promotion-evidence-architecture.pdf"

INK = HexColor("#17231d")
MUTED = HexColor("#5d665f")
PAPER = HexColor("#f6f2e9")
WHITE = HexColor("#fffdf8")
GREEN = HexColor("#315521")
GREEN_LIGHT = HexColor("#e7f0df")
BLUE = HexColor("#dfeaf1")
AMBER = HexColor("#f5e8c9")
LINE = HexColor("#a9aa9f")


def wrapped_lines(text: str, width: float, font: str, size: float) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and stringWidth(candidate, font, size) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def box(
    canvas: Canvas,
    x: float,
    y: float,
    width: float,
    height: float,
    title: str,
    detail: str,
    *,
    fill: object = WHITE,
    accent: object = GREEN,
) -> None:
    canvas.setFillColor(fill)
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.8)
    canvas.roundRect(x, y, width, height, 10, fill=1, stroke=1)
    canvas.setFillColor(accent)
    canvas.roundRect(x, y, 6, height, 3, fill=1, stroke=0)
    canvas.setFillColor(INK)
    canvas.setFont("Helvetica-Bold", 10.2)
    canvas.drawString(x + 14, y + height - 18, title)
    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 7.6)
    text_y = y + height - 32
    for line in wrapped_lines(detail, width - 27, "Helvetica", 7.6)[:3]:
        canvas.drawString(x + 14, text_y, line)
        text_y -= 10


def arrow(
    canvas: Canvas,
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    color: object = GREEN,
    width: float = 1.25,
) -> None:
    x1, y1 = start
    x2, y2 = end
    canvas.setStrokeColor(color)
    canvas.setFillColor(color)
    canvas.setLineWidth(width)
    canvas.line(x1, y1, x2, y2)
    angle = math.atan2(y2 - y1, x2 - x1)
    size = 5.5
    left = (x2 - size * math.cos(angle - 0.55), y2 - size * math.sin(angle - 0.55))
    right = (x2 - size * math.cos(angle + 0.55), y2 - size * math.sin(angle + 0.55))
    path = canvas.beginPath()
    path.moveTo(x2, y2)
    path.lineTo(*left)
    path.lineTo(*right)
    path.close()
    canvas.drawPath(path, fill=1, stroke=0)


def label(canvas: Canvas, x: float, y: float, value: str) -> None:
    canvas.setFillColor(PAPER)
    canvas.roundRect(
        x - 3, y - 3, stringWidth(value, "Helvetica", 6.8) + 6, 10, 3, fill=1, stroke=0
    )
    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 6.8)
    canvas.drawString(x, y, value)


def render(output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    page_width, page_height = landscape(A4)
    canvas = Canvas(str(output), pagesize=(page_width, page_height))
    canvas.setTitle("Promotion Evidence Platform - Architecture")
    canvas.setAuthor("Ashutosh")
    canvas.setFillColor(PAPER)
    canvas.rect(0, 0, page_width, page_height, fill=1, stroke=0)

    canvas.setFillColor(GREEN)
    canvas.setFont("Helvetica-Bold", 8)
    canvas.drawString(32, page_height - 31, "SUPERDOCS ENGINEERING SUBMISSION  /  RELEASE 0.7.0")
    canvas.setFillColor(INK)
    canvas.setFont("Helvetica-Bold", 24)
    canvas.drawString(32, page_height - 63, "Promotion Evidence Platform")
    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 9.2)
    canvas.drawString(
        32,
        page_height - 82,
        "Evidence-grounded drafting, durable human review and provider-verified document export",
    )

    client_y = 422
    box(
        canvas,
        55,
        client_y,
        180,
        64,
        "React workspace",
        "Allowlisted rich-text editing with stable chunks",
        fill=GREEN_LIGHT,
    )
    box(
        canvas,
        330,
        client_y,
        180,
        64,
        "Microsoft Word add-in",
        "Exact paragraph/content-control mapping; stale targets fail closed",
        fill=GREEN_LIGHT,
    )
    box(
        canvas,
        605,
        client_y,
        180,
        64,
        "Machine API",
        "Start, inspect, branch, review and audit workflows",
        fill=GREEN_LIGHT,
    )

    gateway = (276, 326, 288, 66)
    box(
        canvas,
        *gateway,
        "FastAPI gateway and policy boundary",
        "Tenant authorization, idempotency, validation, audit and backend-only credentials",
        fill=WHITE,
    )
    for center_x, target_x in ((145, 360), (420, 420), (695, 480)):
        arrow(canvas, (center_x, client_y), (target_x, gateway[1] + gateway[3]))
    label(canvas, 385, 402, "authenticated commands")

    row_y = 222
    box(
        canvas,
        55,
        row_y,
        208,
        72,
        "PostgreSQL - authority",
        "Packets, immutable evidence, decisions, audit and LangGraph checkpoints",
        fill=BLUE,
        accent=HexColor("#355f77"),
    )
    box(
        canvas,
        316,
        row_y,
        208,
        72,
        "LangGraph agent",
        "Inventory -> extract -> rules -> conflicts -> draft -> explicit item review",
        fill=AMBER,
        accent=HexColor("#8a6326"),
    )
    box(
        canvas,
        577,
        row_y,
        208,
        72,
        "SuperDocs MCP",
        "Document upload, async chat, proposed changes, approval and strict export",
        fill=GREEN_LIGHT,
    )
    arrow(canvas, (366, gateway[1]), (200, row_y + 72))
    arrow(canvas, (420, gateway[1]), (420, row_y + 72))
    arrow(canvas, (474, gateway[1]), (681, row_y + 72))
    arrow(canvas, (263, row_y + 38), (316, row_y + 38))
    arrow(canvas, (524, row_y + 38), (577, row_y + 38))
    label(canvas, 532, row_y + 43, "reviewed edits")

    bottom_y = 105
    box(
        canvas,
        55,
        bottom_y,
        158,
        68,
        "MinIO / S3",
        "Immutable source and verified export bytes",
        fill=WHITE,
    )
    box(
        canvas,
        246,
        bottom_y,
        158,
        68,
        "Qdrant",
        "Rebuildable semantic evidence projection",
        fill=WHITE,
    )
    box(
        canvas,
        437,
        bottom_y,
        158,
        68,
        "Redis / Celery",
        "Recoverable evidence and criteria jobs",
        fill=WHITE,
    )
    box(
        canvas,
        628,
        bottom_y,
        158,
        68,
        "Outbox / Kafka",
        "Idempotent lifecycle delivery and consumer inbox",
        fill=WHITE,
    )
    arrow(canvas, (148, row_y), (134, bottom_y + 68), color=HexColor("#355f77"))
    arrow(canvas, (355, row_y), (325, bottom_y + 68), color=HexColor("#8a6326"))
    arrow(canvas, (420, row_y), (516, bottom_y + 68), color=HexColor("#8a6326"))
    arrow(canvas, (205, row_y), (707, bottom_y + 68), color=HexColor("#355f77"))

    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.7)
    canvas.line(32, 76, page_width - 32, 76)
    canvas.setFillColor(INK)
    canvas.setFont("Helvetica-Bold", 7.8)
    canvas.drawString(32, 59, "CORE INVARIANTS")
    canvas.setFont("Helvetica", 7.4)
    canvas.setFillColor(MUTED)
    canvas.drawString(
        122,
        59,
        "No factual claim without a resolvable source  |  No document write without explicit "
        "review  |  PostgreSQL wins when projections disagree",
    )
    canvas.setFont("Helvetica", 6.8)
    canvas.drawRightString(
        page_width - 32,
        28,
        "Synthetic demo architecture - generated from committed release artifacts",
    )
    canvas.showPage()
    canvas.save()


if __name__ == "__main__":
    render(OUTPUT)
    print(OUTPUT)
