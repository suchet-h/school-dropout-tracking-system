import io
from datetime import datetime
from typing import Any, Dict
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def generate_student_pdf_report(
    student_row: Dict[str, Any],
    monthly_df: pd.DataFrame,
    followups_df: pd.DataFrame,
    settings: Dict[str, Any],
) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        rightMargin=0.6 * inch,
        leftMargin=0.6 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle", parent=styles["Heading1"], fontSize=16, textColor=colors.HexColor("#1E3A8A"), spaceAfter=4
    )
    sub_style = ParagraphStyle(
        "SubTitle", parent=styles["Normal"], fontSize=10, textColor=colors.HexColor("#475569"), spaceAfter=12
    )
    section_style = ParagraphStyle(
        "SectionHdr", parent=styles["Heading2"], fontSize=12, textColor=colors.HexColor("#0F172A"), spaceBefore=12, spaceAfter=6
    )

    elements = [
        Paragraph(settings.get("school_name", "School Dropout Tracking System"), title_style),
        Paragraph(
            f"Individual Student Attendance & Risk Report | Academic Year: {settings.get('academic_year', '')} | Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            sub_style,
        ),
    ]

    elig_text = "ELIGIBLE (>= Threshold)" if student_row["eligible"] else "BELOW ELIGIBILITY THRESHOLD"
    info_data = [
        ["Student Name", student_row["full_name"], "Admission No.", student_row["admission_number"]],
        ["Class & Section", student_row["class_label"], "Guardian", f"{student_row['guardian_name']} ({student_row['guardian_phone']})"],
        ["Working Days", str(student_row["total_working_days"]), "Present Days", str(student_row["present_days"])],
        ["Absent Days", str(student_row["absent_days"]), "Late Days", str(student_row["late_days"])],
        ["Attendance %", f"{student_row['attendance_pct']:.2f}%", "Eligibility", elig_text],
        ["Risk Classification", student_row["effective_risk_level"], "Consecutive Absences", str(student_row["consecutive_absences"])],
    ]
    info_table = Table(info_data, colWidths=[1.4 * inch, 2.1 * inch, 1.5 * inch, 2.2 * inch])
    info_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F1F5F9")),
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(info_table)

    elements.append(Paragraph("Risk Assessment Factors", section_style))
    for reason in student_row.get("reasons", []):
        elements.append(Paragraph(f"• {reason}", styles["Normal"]))

    elements.append(Paragraph("Monthly Attendance Breakdown", section_style))
    if monthly_df.empty:
        elements.append(Paragraph("No monthly records available.", styles["Normal"]))
    else:
        m_data = [list(monthly_df.columns)] + monthly_df.astype(str).values.tolist()
        m_table = Table(m_data, colWidths=[1.5 * inch, 1.1 * inch, 1.1 * inch, 1.1 * inch, 1.1 * inch, 1.3 * inch])
        m_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E40AF")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elements.append(m_table)

    elements.append(Paragraph("Intervention & Follow-up History", section_style))
    if followups_df.empty:
        elements.append(Paragraph("No follow-up interventions recorded.", styles["Normal"]))
    else:
        f_headers = ["Date", "Action Type", "Priority", "Status", "Remarks"]
        f_rows = [f_headers]
        for _, r in followups_df.head(15).iterrows():
            f_rows.append(
                [
                    str(r.get("followup_date", "")),
                    str(r.get("action_type", "")),
                    str(r.get("priority", "")),
                    str(r.get("status", "")),
                    Paragraph(str(r.get("remarks", "")), styles["Normal"]),
                ]
            )
        f_table = Table(f_rows, colWidths=[0.9 * inch, 1.5 * inch, 0.8 * inch, 0.9 * inch, 3.1 * inch])
        f_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elements.append(f_table)

    elements.append(Spacer(1, 14))
    elements.append(
        Paragraph(
            "Note: Risk classifications support teacher intervention and follow-up; they do not automatically classify any student as a dropout.",
            sub_style,
        )
    )
    doc.build(elements)
    return buf.getvalue()


def generate_class_pdf_report(
    class_label: str,
    analytics_df: pd.DataFrame,
    settings: Dict[str, Any],
) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        rightMargin=0.5 * inch,
        leftMargin=0.5 * inch,
        topMargin=0.5 * inch,
        bottomMargin=0.5 * inch,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ClassTitle", parent=styles["Heading1"], fontSize=15, textColor=colors.HexColor("#1E3A8A"), spaceAfter=4
    )
    sub_style = ParagraphStyle(
        "ClassSub", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#475569"), spaceAfter=10
    )

    avg_pct = analytics_df["attendance_pct"].mean() if not analytics_df.empty else 0.0
    below_cnt = int((~analytics_df["eligible"]).sum()) if not analytics_df.empty else 0

    elements = [
        Paragraph(f"{settings.get('school_name', 'School')} — Attendance & Dropout Risk Summary", title_style),
        Paragraph(
            f"Scope: {class_label} | Students: {len(analytics_df)} | Avg Attendance: {avg_pct:.1f}% | Below {settings.get('eligibility_threshold', 75.0):.0f}%: {below_cnt} | Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            sub_style,
        ),
    ]

    if analytics_df.empty:
        elements.append(Paragraph("No student records found for the selected filter.", styles["Normal"]))
    else:
        headers = [
            "Adm No.", "Student Name", "Class", "Work Days", "Present", "Absent", "Late", "Att %", "Consec. Abs", "Risk Level"
        ]
        rows = [headers]
        for _, r in analytics_df.sort_values("attendance_pct").iterrows():
            rows.append(
                [
                    r["admission_number"],
                    r["full_name"],
                    r["class_label"],
                    str(r["total_working_days"]),
                    str(r["present_days"]),
                    str(r["absent_days"]),
                    str(r["late_days"]),
                    f"{r['attendance_pct']:.1f}%",
                    str(r["consecutive_absences"]),
                    r["effective_risk_level"],
                ]
            )
        col_widths = [1.0 * inch, 1.8 * inch, 1.3 * inch, 0.8 * inch, 0.7 * inch, 0.7 * inch, 0.6 * inch, 0.8 * inch, 0.9 * inch, 1.0 * inch]
        tbl = Table(rows, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E40AF")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("ALIGN", (3, 0), (-1, -1), "CENTER"),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elements.append(tbl)

    doc.build(elements)
    return buf.getvalue()
