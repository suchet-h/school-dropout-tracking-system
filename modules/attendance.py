import math
from datetime import date
from typing import Any, Dict, Optional, Set, Tuple
import pandas as pd


def filter_working_attendance(attendance_df: pd.DataFrame, holidays_df: pd.DataFrame) -> pd.DataFrame:
    if attendance_df.empty:
        return attendance_df.copy()
    df = attendance_df.copy()
    df["attendance_date_dt"] = pd.to_datetime(df["attendance_date"]).dt.date
    if holidays_df is not None and not holidays_df.empty:
        holiday_dates: Set[date] = set(pd.to_datetime(holidays_df["holiday_date"]).dt.date.tolist())
        df = df[~df["attendance_date_dt"].isin(holiday_dates)]
    return df


def compute_consecutive_absences(student_att_df: pd.DataFrame) -> Tuple[int, int]:
    if student_att_df.empty:
        return 0, 0
    ordered = student_att_df.sort_values("attendance_date_dt", ascending=False)
    current_streak = 0
    for status in ordered["status"].tolist():
        if status == "Absent":
            current_streak += 1
        else:
            break

    chronological = student_att_df.sort_values("attendance_date_dt", ascending=True)
    max_streak = 0
    running = 0
    for status in chronological["status"].tolist():
        if status == "Absent":
            running += 1
            if running > max_streak:
                max_streak = running
        else:
            running = 0
    return current_streak, max_streak


def calculate_student_metrics(
    student_att_df: pd.DataFrame,
    settings: Dict[str, Any],
    student_row: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    threshold = float(settings.get("eligibility_threshold", 75.0))
    late_as_present = bool(settings.get("late_counts_as_present", False))
    drop_threshold = float(settings.get("declining_drop_threshold", 10.0))

    base_total = int((student_row or {}).get("vtu_total_days") or 0)
    base_present = int((student_row or {}).get("vtu_present_days") or 0)
    base_absent = int((student_row or {}).get("vtu_absent_days") or 0)
    base_consec = int((student_row or {}).get("vtu_consec_absences") or 0)
    base_prev_pct = (student_row or {}).get("vtu_prev_month_pct")

    daily_total = len(student_att_df) if not student_att_df.empty else 0
    daily_present = int((student_att_df["status"] == "Present").sum()) if daily_total else 0
    daily_absent = int((student_att_df["status"] == "Absent").sum()) if daily_total else 0
    daily_late = int((student_att_df["status"] == "Late").sum()) if daily_total else 0

    total_days = base_total + daily_total
    present_days = base_present + daily_present
    absent_days = base_absent + daily_absent
    late_days = daily_late

    if total_days == 0:
        return {
            "total_working_days": 0,
            "present_days": 0,
            "absent_days": 0,
            "late_days": 0,
            "effective_present_days": 0,
            "attendance_pct": 0.0,
            "eligible": False,
            "consecutive_absences": 0,
            "max_consecutive_absences": 0,
            "declining_trend": False,
            "monthly_drop_pct": 0.0,
            "classes_needed_for_threshold": 0,
        }

    effective_present = present_days + late_days if late_as_present else present_days
    attendance_pct = round((effective_present / total_days) * 100.0, 2)

    if daily_total > 0:
        daily_streak, max_daily_streak = compute_consecutive_absences(student_att_df)
        ordered = student_att_df.sort_values("attendance_date_dt", ascending=False)
        if not ordered.empty and ordered.iloc[0]["status"] == "Absent" and daily_streak == daily_total:
            current_streak = base_consec + daily_streak
        elif daily_streak > 0:
            current_streak = daily_streak
        else:
            current_streak = 0
        max_streak = max(base_consec, max_daily_streak, current_streak)
    else:
        current_streak = base_consec
        max_streak = base_consec

    declining_trend = False
    monthly_drop_pct = 0.0
    if daily_total > 0:
        df_tmp = student_att_df.copy()
        df_tmp["year_month"] = pd.to_datetime(df_tmp["attendance_date_dt"]).dt.to_period("M")
        df_tmp["is_att_present"] = df_tmp["status"].isin(["Present", "Late"] if late_as_present else ["Present"])
        monthly = (
            df_tmp.groupby("year_month", as_index=False)
            .agg(total=("status", "count"), pres=("is_att_present", "sum"))
            .sort_values("year_month")
        )
        if len(monthly) >= 2:
            last_row = monthly.iloc[-1]
            prev_row = monthly.iloc[-2]
            if last_row["total"] >= 3 and prev_row["total"] >= 3:
                last_pct = (last_row["pres"] / last_row["total"]) * 100.0
                prev_pct = (prev_row["pres"] / prev_row["total"]) * 100.0
                diff = prev_pct - last_pct
                if diff >= drop_threshold:
                    declining_trend = True
                    monthly_drop_pct = round(diff, 2)

    if not declining_trend and base_prev_pct is not None:
        try:
            diff = float(base_prev_pct) - attendance_pct
            if diff >= drop_threshold:
                declining_trend = True
                monthly_drop_pct = round(diff, 2)
        except Exception:
            pass

    classes_needed = 0
    target = threshold / 100.0
    if attendance_pct < threshold and target < 1.0:
        numerator = (target * total_days) - effective_present
        denominator = 1.0 - target
        if numerator > 0:
            classes_needed = int(math.ceil(numerator / denominator))

    return {
        "total_working_days": total_days,
        "present_days": present_days,
        "absent_days": absent_days,
        "late_days": late_days,
        "effective_present_days": effective_present,
        "attendance_pct": attendance_pct,
        "eligible": attendance_pct >= threshold,
        "consecutive_absences": current_streak,
        "max_consecutive_absences": max_streak,
        "declining_trend": declining_trend,
        "monthly_drop_pct": monthly_drop_pct,
        "classes_needed_for_threshold": classes_needed,
    }


def build_monthly_summary(student_att_df: pd.DataFrame, settings: Dict[str, Any]) -> pd.DataFrame:
    if student_att_df.empty:
        return pd.DataFrame(columns=["Month", "Working Days", "Present", "Absent", "Late", "Attendance %"])
    late_as_present = bool(settings.get("late_counts_as_present", False))
    df = student_att_df.copy()
    df["ym"] = pd.to_datetime(df["attendance_date_dt"]).dt.to_period("M")

    rows = []
    for ym, grp in df.groupby("ym"):
        total = len(grp)
        pres = int((grp["status"] == "Present").sum())
        abse = int((grp["status"] == "Absent").sum())
        late = int((grp["status"] == "Late").sum())
        eff = pres + late if late_as_present else pres
        pct = round((eff / total) * 100.0, 2) if total > 0 else 0.0
        rows.append(
            {
                "ym_sort": str(ym),
                "Month": ym.strftime("%b %Y"),
                "Working Days": total,
                "Present": pres,
                "Absent": abse,
                "Late": late,
                "Attendance %": pct,
            }
        )
    out = pd.DataFrame(rows).sort_values("ym_sort")
    return out.drop(columns=["ym_sort"]).reset_index(drop=True)


def build_daily_trend(attendance_df: pd.DataFrame, settings: Dict[str, Any]) -> pd.DataFrame:
    if attendance_df.empty:
        return pd.DataFrame(columns=["Date", "Present", "Absent", "Late", "Total", "Attendance %"])
    late_as_present = bool(settings.get("late_counts_as_present", False))
    df = attendance_df.copy()
    rows = []
    for dt_val, grp in df.groupby("attendance_date_dt"):
        total = len(grp)
        pres = int((grp["status"] == "Present").sum())
        abse = int((grp["status"] == "Absent").sum())
        late = int((grp["status"] == "Late").sum())
        eff = pres + late if late_as_present else pres
        pct = round((eff / total) * 100.0, 2) if total > 0 else 0.0
        rows.append(
            {
                "Date": dt_val,
                "Present": pres,
                "Absent": abse,
                "Late": late,
                "Total": total,
                "Attendance %": pct,
            }
        )
    return pd.DataFrame(rows).sort_values("Date").reset_index(drop=True)
