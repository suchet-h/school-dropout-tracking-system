from typing import Any, Dict, List, Optional
import pandas as pd
from modules.attendance import calculate_student_metrics, filter_working_attendance


def evaluate_student_risk(
    metrics: Dict[str, Any],
    settings: Dict[str, Any],
    student_row: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    total_days = metrics["total_working_days"]
    pct = metrics["attendance_pct"]
    consec = metrics["consecutive_absences"]
    absent_days = metrics["absent_days"]
    declining = metrics["declining_trend"]
    drop_pct = metrics["monthly_drop_pct"]

    elig_thr = float(settings.get("eligibility_threshold", 75.0))
    warn_thr = float(settings.get("warning_threshold", 80.0))
    crit_thr = float(settings.get("critical_threshold", 60.0))
    warn_consec = int(settings.get("warning_consecutive_absences", 3))
    crit_consec = int(settings.get("critical_consecutive_absences", 5))
    rep_abs = int(settings.get("repeated_absence_threshold", 6))

    reasons: List[str] = []
    if total_days == 0:
        return {"computed_risk_level": "Safe", "reasons": ["No attendance records logged yet."]}

    is_critical = False
    is_at_risk = False
    is_warning = False

    if pct < crit_thr:
        is_critical = True
        reasons.append(f"Overall attendance ({pct:.1f}%) is critically below {crit_thr:.0f}%.")
    elif pct < elig_thr:
        is_at_risk = True
        reasons.append(f"Overall attendance ({pct:.1f}%) is below the {elig_thr:.0f}% VTU eligibility threshold.")
    elif pct < warn_thr:
        is_warning = True
        reasons.append(f"Overall attendance ({pct:.1f}%) is approaching the {elig_thr:.0f}% threshold.")

    if consec >= crit_consec:
        is_critical = True
        reasons.append(f"{consec} consecutive absent days recorded (threshold: {crit_consec}+).")
    elif consec >= warn_consec:
        is_at_risk = True
        reasons.append(f"{consec} consecutive absent days recorded (threshold: {warn_consec}+).")

    if declining:
        is_warning = True
        reasons.append(f"Declining attendance trend (dropped by {drop_pct:.1f}% vs previous month).")

    if absent_days >= rep_abs:
        is_warning = True
        reasons.append(f"Repeated absenteeism ({absent_days} total absent days recorded).")

    if student_row:
        ia_val = student_row.get("ia_average")
        asg_val = student_row.get("assignment_completion")
        try:
            if ia_val is not None and pd.notna(ia_val) and float(ia_val) < 40.0:
                is_warning = True
                reasons.append(f"Low Internal Assessment average ({float(ia_val):.1f}/100 < 40).")
        except Exception:
            pass
        try:
            if asg_val is not None and pd.notna(asg_val) and float(asg_val) < 60.0:
                is_warning = True
                reasons.append(f"Low assignment completion ({float(asg_val):.1f}% < 60%).")
        except Exception:
            pass

    if is_critical:
        level = "Critical"
    elif is_at_risk:
        level = "At Risk"
    elif is_warning:
        level = "Warning"
    else:
        level = "Safe"
        reasons.append(f"Attendance ({pct:.1f}%) meets VTU eligibility requirement with stable trend.")

    return {"computed_risk_level": level, "reasons": reasons}


def build_school_analytics_table(
    students_df: pd.DataFrame,
    attendance_df: pd.DataFrame,
    holidays_df: pd.DataFrame,
    risk_overrides_df: pd.DataFrame,
    settings: Dict[str, Any],
) -> pd.DataFrame:
    if students_df.empty:
        return pd.DataFrame()

    working_att = filter_working_attendance(attendance_df, holidays_df)
    override_map: Dict[str, Dict[str, Any]] = {}
    if risk_overrides_df is not None and not risk_overrides_df.empty:
        for _, row in risk_overrides_df.iterrows():
            override_map[row["student_id"]] = row.to_dict()

    records = []
    for _, stu in students_df.iterrows():
        stu_dict = stu.to_dict()
        sid = stu["id"]
        stu_att = working_att[working_att["student_id"] == sid] if not working_att.empty else pd.DataFrame()
        metrics = calculate_student_metrics(stu_att, settings, stu_dict)
        risk = evaluate_student_risk(metrics, settings, stu_dict)

        ov = override_map.get(sid, {})
        override_level = ov.get("override_risk_level")
        effective_level = override_level if override_level else risk["computed_risk_level"]

        reasons = list(risk["reasons"])
        if override_level and ov.get("override_reason"):
            reasons.append(f"Teacher Override ({override_level}): {ov['override_reason']}")

        records.append(
            {
                "student_id": sid,
                "admission_number": stu["admission_number"],
                "full_name": stu["full_name"],
                "class_id": stu["class_id"],
                "class_label": stu.get("class_label", ""),
                "branch": stu.get("branch") or stu.get("grade_name", ""),
                "semester": stu.get("semester") or "",
                "ia_average": stu.get("ia_average"),
                "assignment_completion": stu.get("assignment_completion"),
                "reported_absence_reason": stu.get("reported_absence_reason") or "",
                "email": stu.get("email", ""),
                "phone": stu.get("phone", ""),
                "guardian_name": stu.get("guardian_name", ""),
                "guardian_phone": stu.get("guardian_phone", ""),
                "enrollment_status": stu.get("enrollment_status", "Active"),
                "portal_linked": bool(stu.get("portal_linked", False)),
                "total_working_days": metrics["total_working_days"],
                "present_days": metrics["present_days"],
                "absent_days": metrics["absent_days"],
                "late_days": metrics["late_days"],
                "attendance_pct": metrics["attendance_pct"],
                "eligible": metrics["eligible"],
                "consecutive_absences": metrics["consecutive_absences"],
                "max_consecutive_absences": metrics["max_consecutive_absences"],
                "declining_trend": metrics["declining_trend"],
                "monthly_drop_pct": metrics["monthly_drop_pct"],
                "classes_needed_for_threshold": metrics["classes_needed_for_threshold"],
                "computed_risk_level": risk["computed_risk_level"],
                "override_risk_level": override_level,
                "override_reason": ov.get("override_reason"),
                "effective_risk_level": effective_level,
                "reasons": reasons,
                "reasons_text": " | ".join(reasons),
            }
        )
    return pd.DataFrame(records)
