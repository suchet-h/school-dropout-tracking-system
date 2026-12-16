import io
from typing import Any, Dict, List, Tuple
import numpy as np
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
    ws.append(["1ZZ25CS005", "2025-09-15", "Present", ""])
    ws.append(["1ZZ23CV001", "2025-09-15", "Absent", "Parent informed via phone"])
    ws.append(["1ZZ23CS003", "2025-09-15", "Late", "Arrived 15 mins late"])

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
    if "usn" in df.columns and "admission_number" not in df.columns:
        df = df.rename(columns={"usn": "admission_number"})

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
            errors.append({"Row": excel_row, "USN": adm, "Error": "Empty USN / admission_number"})
            continue

        if adm not in student_map:
            errors.append({"Row": excel_row, "USN": adm, "Error": f"Unknown USN '{adm}'"})
            continue

        try:
            parsed_date = pd.to_datetime(raw_date).date()
        except Exception:
            errors.append({"Row": excel_row, "USN": adm, "Error": f"Invalid date '{raw_date}'"})
            continue

        if parsed_date in holiday_set:
            errors.append(
                {"Row": excel_row, "USN": adm, "Error": f"{parsed_date} is a configured holiday"}
            )
            continue

        if raw_status not in ATTENDANCE_STATUSES:
            errors.append(
                {
                    "Row": excel_row,
                    "USN": adm,
                    "Error": f"Invalid status '{raw_status}'. Must be Present, Absent, or Late.",
                }
            )
            continue

        pair_key = (student_map[adm], parsed_date.isoformat())
        if pair_key in seen_pairs:
            errors.append(
                {
                    "Row": excel_row,
                    "USN": adm,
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


def _clean_numeric(val: Any) -> float:
    if pd.isna(val):
        return np.nan
    s = str(val).strip()
    if s in ("", "?", "-", "Not Available", "nan", "None", "NA", "N/A", "null"):
        return np.nan
    s = s.replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return np.nan


def _clean_text(val: Any, default: str = "Unknown") -> str:
    if pd.isna(val):
        return default
    s = str(val).strip()
    if s in ("", "?", "-", "Not Available", "nan", "None", "NA", "N/A"):
        return default
    return s


def clean_and_analyze_vtu_dataset(uploaded_file, settings: Dict[str, Any]) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    name = uploaded_file.name.lower()
    if name.endswith(".csv"):
        raw_df = pd.read_csv(uploaded_file, dtype=str)
    else:
        raw_df = pd.read_excel(uploaded_file, dtype=str)

    raw_rows = len(raw_df)
    df = raw_df.copy()
    df.columns = [str(c).strip() for c in df.columns]

    if "Student_ID" in df.columns and "USN" not in df.columns:
        df = df.rename(columns={
            "Student_ID": "USN",
            "Consecutive_Absences": "Consecutive_Absence_Days",
            "Previous_Month_Attendance": "Previous_Month_Attendance_Percentage",
        })

    if "USN" not in df.columns:
        raise ValueError("Dataset must contain a 'USN' or 'Student_ID' column.")

    df["USN"] = df["USN"].astype(str).str.strip().str.upper()
    df = df[df["USN"].ne("") & df["USN"].ne("NAN")]

    duplicates_removed = int(df["USN"].duplicated().sum())
    df = df.drop_duplicates(subset=["USN"], keep="first").reset_index(drop=True)

    if "Branch" not in df.columns:
        df["Branch"] = "GEN"
    if "Semester" not in df.columns:
        df["Semester"] = "4"
    if "Academic_Year" not in df.columns:
        df["Academic_Year"] = settings.get("academic_year", "2025-26")

    df["Branch"] = df["Branch"].apply(lambda v: _clean_text(v, "GEN").upper())
    df["Semester"] = df["Semester"].apply(_clean_numeric).fillna(4).astype(int)
    df["Academic_Year"] = df["Academic_Year"].apply(lambda v: _clean_text(v, "2025-26"))

    num_cols = [
        "Total_Working_Days",
        "Present_Days",
        "Absent_Days",
        "Attendance_Percentage",
        "Previous_Month_Attendance_Percentage",
        "Consecutive_Absence_Days",
        "Late_Arrivals",
        "Internal_Assessment_Average",
        "Assignment_Completion_Percentage",
        "Previous_Follow_Up_Count",
        "Days_Since_Last_Follow_Up",
    ]
    dirty_cells_cleaned = 0
    for col in num_cols:
        if col in df.columns:
            before_na = int(df[col].isna().sum())
            df[col] = df[col].apply(_clean_numeric)
            after_na = int(df[col].isna().sum())
            dirty_cells_cleaned += max(0, after_na - before_na)
        else:
            df[col] = np.nan

    imputed_fields = 0
    m_tot = df["Total_Working_Days"].isna() & df["Present_Days"].notna() & df["Absent_Days"].notna()
    df.loc[m_tot, "Total_Working_Days"] = df.loc[m_tot, "Present_Days"] + df.loc[m_tot, "Absent_Days"]
    imputed_fields += int(m_tot.sum())

    m_pres = df["Present_Days"].isna() & df["Total_Working_Days"].notna() & df["Absent_Days"].notna()
    df.loc[m_pres, "Present_Days"] = (df.loc[m_pres, "Total_Working_Days"] - df.loc[m_pres, "Absent_Days"]).clip(lower=0)
    imputed_fields += int(m_pres.sum())

    m_abs = df["Absent_Days"].isna() & df["Total_Working_Days"].notna() & df["Present_Days"].notna()
    df.loc[m_abs, "Absent_Days"] = (df.loc[m_abs, "Total_Working_Days"] - df.loc[m_abs, "Present_Days"]).clip(lower=0)
    imputed_fields += int(m_abs.sum())

    m_pct = df["Attendance_Percentage"].isna() & df["Present_Days"].notna() & df["Total_Working_Days"].gt(0)
    df.loc[m_pct, "Attendance_Percentage"] = (
        (df.loc[m_pct, "Present_Days"] / df.loc[m_pct, "Total_Working_Days"]) * 100.0
    ).round(1)
    imputed_fields += int(m_pct.sum())

    df["Total_Working_Days"] = df["Total_Working_Days"].fillna(90).astype(int)
    df["Present_Days"] = df["Present_Days"].fillna(0).astype(int)
    df["Absent_Days"] = df["Absent_Days"].fillna(0).astype(int)
    df["Attendance_Percentage"] = df["Attendance_Percentage"].fillna(0.0).round(2)
    df["Consecutive_Absence_Days"] = df["Consecutive_Absence_Days"].fillna(0).astype(int)
    df["Late_Arrivals"] = df["Late_Arrivals"].fillna(0).astype(int)

    if "Reported_Absence_Reason" in df.columns:
        df["Reported_Absence_Reason"] = df["Reported_Absence_Reason"].apply(lambda v: _clean_text(v, "Not reported"))
    else:
        df["Reported_Absence_Reason"] = "Not reported"

    if "Parent_Guardian_Contact_Status" in df.columns:
        df["Parent_Guardian_Contact_Status"] = df["Parent_Guardian_Contact_Status"].apply(lambda v: _clean_text(v, "Pending"))
    else:
        df["Parent_Guardian_Contact_Status"] = "Pending"

    elig_thr = float(settings.get("eligibility_threshold", 75.0))
    warn_thr = float(settings.get("warning_threshold", 80.0))
    crit_thr = float(settings.get("critical_threshold", 60.0))
    warn_con = int(settings.get("warning_consecutive_absences", 3))
    crit_con = int(settings.get("critical_consecutive_absences", 5))
    drop_thr = float(settings.get("declining_drop_threshold", 10.0))

    risk_levels = []
    follow_labels = []
    reason_texts = []
    elig_labels = []

    for _, r in df.iterrows():
        pct = float(r["Attendance_Percentage"])
        consec = int(r["Consecutive_Absence_Days"])
        prev_pct = r["Previous_Month_Attendance_Percentage"]
        ia = r["Internal_Assessment_Average"]
        asg = r["Assignment_Completion_Percentage"]

        reasons = []
        crit = False
        risk = False
        warn = False

        if pct < crit_thr:
            crit = True
            reasons.append(f"Attendance {pct:.1f}% < {crit_thr:.0f}%")
        elif pct < elig_thr:
            risk = True
            reasons.append(f"Attendance {pct:.1f}% < {elig_thr:.0f}%")
        elif pct < warn_thr:
            warn = True
            reasons.append(f"Approaching {elig_thr:.0f}% threshold")

        if consec >= crit_con:
            crit = True
            reasons.append(f"{consec} consecutive absences")
        elif consec >= warn_con:
            risk = True
            reasons.append(f"{consec} consecutive absences")

        if pd.notna(prev_pct) and (float(prev_pct) - pct) >= drop_thr:
            warn = True
            reasons.append(f"Declined {float(prev_pct) - pct:.1f}% vs last month")

        if pd.notna(ia) and float(ia) < 40.0:
            warn = True
            reasons.append(f"Low IA ({float(ia):.1f})")
        if pd.notna(asg) and float(asg) < 60.0:
            warn = True
            reasons.append(f"Low assignments ({float(asg):.1f}%)")

        if crit:
            lvl = "Critical"
            fu = "Yes - Immediate"
        elif risk:
            lvl = "At Risk"
            fu = "Yes - Scheduled"
        elif warn:
            lvl = "Warning"
            fu = "Monitor"
        else:
            lvl = "Safe"
            fu = "No"
            reasons.append("Meets VTU eligibility")

        risk_levels.append(lvl)
        follow_labels.append(fu)
        reason_texts.append(" | ".join(reasons))
        elig_labels.append("Eligible" if pct >= elig_thr else "Not Eligible")

    df["Attendance_Eligibility_75pct"] = elig_labels
    df["Risk_Level"] = risk_levels
    df["Follow_Up_Required_Label"] = follow_labels
    df["Risk_Reasons"] = reason_texts

    audit = {
        "raw_rows": raw_rows,
        "clean_rows": len(df),
        "duplicates_removed": duplicates_removed,
        "dirty_tokens_cleaned": dirty_cells_cleaned,
        "fields_imputed": imputed_fields,
    }
    return df, audit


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
