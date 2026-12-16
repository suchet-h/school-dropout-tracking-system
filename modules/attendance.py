import math
from datetime import date
from typing import Any, Dict, Set, Tuple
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


def calculate_student_metrics(student_att_df: pd.DataFrame, settings: Dict[str, Any]) -> Dict[str, Any]:
    threshold = float(settings.get("eligibility_threshold", 75.0))
    late_as_present = bool(settings.get("late_counts_as_present", False))
    drop_threshold = float(settings.get("declining_drop_threshold", 10.0))

    if student_att_df.empty:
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

    total_days = len(student_att_df)
    present_days = int((student_att_df["status"] == "Present").sum())
    absent_days = int((student_att_df["status"] == "Absent").sum())
    late_days = int((student_att_df["status"] == "Late").sum())

    effective_present = present_days + late_days if late_as_present else present_days
    attendance_pct = round((effective_present / total_days) * 100.0, 2) if total_days > 0 else 0.0
    current_streak, max_streak = compute_consecutive_absences(student_att_df)

    df_tmp = student_att_df.copy()
    df_tmp["year_month"] = pd.to_datetime(df_tmp["attendance_date_dt"]).dt.to_period("M")
    df_tmp["is_att_present"] = df_tmp["status"].isin(["Present", "Late"] if late_as_present else ["Present"])
    monthly = (
        df_tmp.groupby("year_month", as_index=False)
        .agg(total=("status", "count"), pres=("is_att_present", "sum"))
        .sort_values("year_month")
    )

    declining_trend = False
    monthly_drop_pct = 0.0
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
