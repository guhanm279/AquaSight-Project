
"""Generate official-looking AquaSight complaint PDFs for admin-reviewed reports.

This document is a citizen-complaint summary, not an official government notice.
"""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import config

from utils import image_utils
from utils.format_utils import rpt_id
from utils.location_utils import fmt_coords
from utils.time_utils import fmt_local
from utils.weather_utils import rain_text


def generate_complaint_pdf(report):
    """Generate a PDF for a saved flood report.

    Args:
        report: Dictionary returned by database.get_report().

    Returns:
        Path to the generated PDF file.
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER, TA_LEFT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import (
            SimpleDocTemplate,
            Paragraph,
            Spacer,
            Table,
            TableStyle,
            Image,
            KeepTogether,
        )
    except ImportError as exc:
        raise RuntimeError(
            "PDF generation requires ReportLab. "
            "Install it using: pip install reportlab"
        ) from exc

    if not report or not report.get("report_id"):
        raise ValueError("A valid saved report is required.")

    report_id = report["report_id"]
    reference = rpt_id(report)

    # Save generated PDFs separately from uploaded citizen photographs.
    output_dir = config.ROOT / "static" / "generated_complaints"
    output_dir.mkdir(parents=True, exist_ok=True)

    output_path = output_dir / f"complaint_{report_id}.pdf"

    # ---------------------------------------------------------
    # Document setup
    # ---------------------------------------------------------
    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=17 * mm,
        bottomMargin=17 * mm,
        title=f"AquaSight Complaint - {reference}",
        author="AquaSight Flood Intelligence",
    )

    styles = getSampleStyleSheet()

    navy = colors.HexColor("#102B46")
    cyan = colors.HexColor("#0891B2")
    muted = colors.HexColor("#64748B")
    light = colors.HexColor("#F1F5F9")

    title_style = ParagraphStyle(
        "AquaTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=21,
        leading=26,
        textColor=navy,
        alignment=TA_CENTER,
        spaceAfter=5,
    )

    subtitle_style = ParagraphStyle(
        "AquaSubtitle",
        parent=styles["Normal"],
        fontSize=9,
        leading=13,
        textColor=muted,
        alignment=TA_CENTER,
    )

    section_style = ParagraphStyle(
        "AquaSection",
        parent=styles["Heading2"],
        fontSize=11,
        leading=15,
        textColor=navy,
        spaceBefore=12,
        spaceAfter=7,
    )

    body_style = ParagraphStyle(
        "AquaBody",
        parent=styles["BodyText"],
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#243447"),
    )

    small_style = ParagraphStyle(
        "AquaSmall",
        parent=styles["BodyText"],
        fontSize=8,
        leading=11,
        textColor=muted,
    )

    story = []

    # ---------------------------------------------------------
    # Header
    # ---------------------------------------------------------
    story.append(Paragraph("AquaSight", title_style))
    story.append(
        Paragraph(
            "FLOOD INTELLIGENCE · CITIZEN COMPLAINT REPORT",
            subtitle_style,
        )
    )

    story.append(Spacer(1, 10))

    header_data = [
        [
            Paragraph("<b>Complaint reference</b>", body_style),
            Paragraph(f"<b>{escape(str(reference))}</b>", body_style),
        ],
        [
            Paragraph("Report ID", body_style),
            Paragraph(escape(str(report_id)), body_style),
        ],
        [
            Paragraph("Submitted", body_style),
            Paragraph(escape(fmt_local(report.get("timestamp"))), body_style),
        ],
        [
            Paragraph("Administrative status", body_style),
            Paragraph(
                escape(str(report.get("report_status") or "Unknown")),
                body_style,
            ),
        ],
    ]

    header_table = Table(
        header_data,
        colWidths=[48 * mm, 110 * mm],
    )

    header_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), light),
            ("TEXTCOLOR", (0, 0), (-1, -1), navy),
            ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
            ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ])
    )

    story.append(header_table)

    # ---------------------------------------------------------
    # Location details
    # ---------------------------------------------------------
    story.append(Paragraph("1. Flood location", section_style))

    landmark = report.get("landmark") or "Not provided"

    location_data = [
        ["Landmark / area", str(landmark)],
        [
            "Coordinates",
            fmt_coords(report.get("latitude"), report.get("longitude")),
        ],
        ["Latitude", str(report.get("latitude", "—"))],
        ["Longitude", str(report.get("longitude", "—"))],
    ]

    _add_table(
    story, location_data, body_style,
    colors, light, Table, TableStyle, Paragraph
)

    # ---------------------------------------------------------
    # Incident information
    # ---------------------------------------------------------
    story.append(Paragraph("2. Incident details", section_style))

    description = report.get("description") or "No description provided."

    incident_data = [
        ["Reported severity", str(report.get("severity") or "Unknown")],
        ["Citizen description", str(description)],
        [
            "Rainfall",
            rain_text(report.get("rainfall_mm")),
        ],
        [
            "Rainfall source",
            str(report.get("rainfall_source") or "Not available"),
        ],
    ]

    _add_table(
    story, incident_data, body_style,
    colors, light, Table, TableStyle, Paragraph
)

    # ---------------------------------------------------------
    # AI verification
    # ---------------------------------------------------------
    story.append(Paragraph("3. AI verification", section_style))

    confidence = report.get("ai_confidence")

    confidence_text = (
        f"{float(confidence):.1%}"
        if confidence is not None
        else "Not available"
    )

    ai_data = [
        ["AI prediction", str(report.get("ai_prediction") or "Not available")],
        ["AI confidence", confidence_text],
        ["AI backend", str(report.get("ai_backend") or "Not available")],
        ["Review status", str(report.get("report_status") or "Unknown")],
        ["Review note", str(report.get("review_note") or "—")],
    ]

    _add_table(
    story, ai_data, body_style,
    colors, light, Table, TableStyle, Paragraph
)

    # ---------------------------------------------------------
    # Supporting photograph
    # ---------------------------------------------------------
    story.append(Paragraph("4. Supporting photograph", section_style))

    photo_path = image_utils.resolve(report.get("photo_path"))

    if photo_path.is_file():
        try:
            photo = Image(str(photo_path))
            photo._restrictSize(155 * mm, 100 * mm)
            story.append(photo)
            story.append(Spacer(1, 5))
        except Exception:
            story.append(
                Paragraph(
                    "The original photograph could not be embedded.",
                    small_style,
                )
            )
    else:
        story.append(
            Paragraph(
                "The original photograph is unavailable.",
                small_style,
            )
        )

    # ---------------------------------------------------------
    # Administrative disclaimer
    # ---------------------------------------------------------
    story.append(Spacer(1, 12))

    disclaimer = (
        "This document was generated by AquaSight from a citizen-submitted "
        "flood report for administrative review and complaint forwarding. "
        "AI predictions are indicative and do not constitute an official "
        "government verification or determination."
    )

    story.append(
        Paragraph(
            escape(disclaimer),
            small_style,
        )
    )

    story.append(Spacer(1, 8))

    story.append(
        Paragraph(
            "Generated by AquaSight Flood Intelligence",
            small_style,
        )
    )

    # ---------------------------------------------------------
    # Generate and save PDF
    # ---------------------------------------------------------
    doc.build(story)

    output_path.write_bytes(buffer.getvalue())

    return output_path


def _add_table(
    story, rows, body_style,
    colors, light, Table, TableStyle, Paragraph
):
    """Add a consistently styled two-column details table."""

    data = []

    for label, value in rows:
        data.append([
            Paragraph(f"<b>{escape(str(label))}</b>", body_style),
            Paragraph(escape(str(value)), body_style),
        ])

    table = Table(
        data,
        colWidths=[48 * 1.0 * 2.8346457 * 5, 110 * 2.8346457 * 5],
    )

    table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (0, -1), light),
            ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#E2E8F0")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ])
    )

    story.append(table)
