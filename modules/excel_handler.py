import io
from typing import Dict, List, Tuple
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from config.settings import ATTENDANCE_STATUSES


def generate_attendance_template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Attendance_Import"

    headers = ["admission_number", "attendance_date", "status", "remarks"]
    ws.append(headers)
    ws.append(["ADM2025001", "2025-09-15", "Present", ""])
    ws.append(["ADM2025002", "2025-09-15", "Absent", "Parent informed via phone"])
    ws.append(["ADM2025003", "2025-09-15", "Late", "Arrived 15 mins late"])

    header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for col in ws.columns:
        max_len = max(len(str(c.value or "")) for c in col) + 4
        ws.column_dimensions[col[0].column_letter].width = max(max_len, 18)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def validate_attendance_excel(
    uploaded_file,
    students_df: pd.DataFrame,
    holidays_df: pd.DataFrame,
) -> Tuple[List[Dict], pd.DataFrame]:
    try:
        df = pd.read_excel(uploaded_file, dtype={"admission_number": str})
    except Exception as exc:
        return [], pd.DataFrame([{"Row": "-", "Error": f"Unable to read Excel file: {exc}"}])

    df.columns = [str(c).strip().lower() for c in df.columns]
    required_cols = {"admission_number", "attendance_date", "status"}
    missing = required_cols - set(df.columns)
    if missing:
        return [], pd.DataFrame(
            [{"Row": "-", "Error": f"Missing required column(s): {', '.join(sorted(missing))}"}]
        )

    student_map = {
        str(r["admission_number"]).strip().upper(): r["id"]
        for _, r in students_df.iterrows()
    }
    holiday_set = set()
    if holidays_df is not None and not holidays_df.empty:
        holiday_set = set(pd.to_datetime(holidays_df["holiday_date"]).dt.date.tolist())

    valid_records: List[Dict] = []
    errors: List[Dict] = []
    seen_pairs = set()

    for idx, row in df.iterrows():
        excel_row = idx + 2
        adm = str(row.get("admission_number", "")).strip().upper()
        raw_date = row.get("attendance_date")
        raw_status = str(row.get("status", "")).strip().title()
        remarks = "" if pd.isna(row.get("remarks")) else str(row.get("remarks")).strip()

        if not adm or adm == "NAN":
            errors.append({"Row": excel_row, "Admission No": adm, "Error": "Empty admission_number"})
            continue

        if adm not in student_map:
            errors.append({"Row": excel_row, "Admission No": adm, "Error": f"Unknown admission_number '{adm}'"})
            continue

        try:
            parsed_date = pd.to_datetime(raw_date).date()
        except Exception:
            errors.append({"Row": excel_row, "Admission No": adm, "Error": f"Invalid date '{raw_date}'"})
            continue

        if parsed_date in holiday_set:
            errors.append(
                {"Row": excel_row, "Admission No": adm, "Error": f"{parsed_date} is a configured school holiday"}
            )
            continue

        if raw_status not in ATTENDANCE_STATUSES:
            errors.append(
                {
                    "Row": excel_row,
                    "Admission No": adm,
                    "Error": f"Invalid status '{raw_status}'. Must be Present, Absent, or Late.",
                }
            )
            continue

        pair_key = (student_map[adm], parsed_date.isoformat())
        if pair_key in seen_pairs:
            errors.append(
                {
                    "Row": excel_row,
                    "Admission No": adm,
                    "Error": f"Duplicate entry in uploaded file for {adm} on {parsed_date}",
                }
            )
            continue

        seen_pairs.add(pair_key)
        valid_records.append(
            {
                "student_id": student_map[adm],
                "admission_number": adm,
                "attendance_date": parsed_date.isoformat(),
                "status": raw_status,
                "remarks": remarks,
            }
        )

    return valid_records, pd.DataFrame(errors)


def export_dataframe_to_excel(df: pd.DataFrame, sheet_name: str = "Report") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name[:31]

    headers = list(df.columns)
    ws.append(headers)

    header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for _, row in df.iterrows():
        ws.append([("" if pd.isna(v) else str(v)) if isinstance(v, (list, dict)) else (None if pd.isna(v) else v) for v in row.tolist()])

    for col in ws.columns:
        max_len = max(len(str(c.value or "")) for c in col) + 3
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len, 12), 45)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
