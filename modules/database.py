from datetime import date
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd
from config.settings import DEFAULT_SETTINGS
from modules.auth import get_authenticated_client


def get_academic_settings() -> Dict[str, Any]:
    client = get_authenticated_client()
    res = client.table("academic_settings").select("*").limit(1).execute()
    if res.data:
        row = res.data[0]
        return {
            "id": row["id"],
            "school_name": row.get("school_name", DEFAULT_SETTINGS["school_name"]),
            "academic_year": row.get("academic_year", DEFAULT_SETTINGS["academic_year"]),
            "eligibility_threshold": float(row.get("eligibility_threshold", 75.0)),
            "warning_threshold": float(row.get("warning_threshold", 80.0)),
            "critical_threshold": float(row.get("critical_threshold", 60.0)),
            "warning_consecutive_absences": int(row.get("warning_consecutive_absences", 3)),
            "critical_consecutive_absences": int(row.get("critical_consecutive_absences", 5)),
            "repeated_absence_threshold": int(row.get("repeated_absence_threshold", 6)),
            "declining_drop_threshold": float(row.get("declining_drop_threshold", 10.0)),
            "late_counts_as_present": bool(row.get("late_counts_as_present", False)),
        }
    return dict(DEFAULT_SETTINGS)


def update_academic_settings(settings_id: str, payload: Dict[str, Any]) -> None:
    client = get_authenticated_client()
    client.table("academic_settings").update(payload).eq("id", settings_id).execute()


def fetch_classes() -> pd.DataFrame:
    client = get_authenticated_client()
    res = client.table("classes").select("*").order("grade_name").order("section").execute()
    df = pd.DataFrame(res.data or [])
    if not df.empty:
        df["class_label"] = df["grade_name"] + " - " + df["section"]
    return df


def create_class(grade_name: str, section: str, academic_year: str, room_number: str) -> None:
    client = get_authenticated_client()
    client.table("classes").insert(
        {
            "grade_name": grade_name.strip(),
            "section": section.strip(),
            "academic_year": academic_year.strip(),
            "room_number": room_number.strip() or None,
        }
    ).execute()


def ensure_vtu_classes(pairs: List[Tuple[str, str, str]]) -> Dict[Tuple[str, str], str]:
    client = get_authenticated_client()
    existing_df = fetch_classes()
    class_map: Dict[Tuple[str, str], str] = {}
    if not existing_df.empty:
        for _, r in existing_df.iterrows():
            class_map[(str(r["grade_name"]), str(r["section"]))] = r["id"]

    to_insert = []
    seen = set()
    for branch, sem_label, acad_yr in pairs:
        key = (branch, sem_label)
        if key not in class_map and key not in seen:
            seen.add(key)
            to_insert.append(
                {
                    "grade_name": branch,
                    "section": sem_label,
                    "academic_year": acad_yr or "2025-26",
                }
            )
    if to_insert:
        client.table("classes").upsert(to_insert, on_conflict="grade_name,section,academic_year").execute()
        refreshed = fetch_classes()
        for _, r in refreshed.iterrows():
            class_map[(str(r["grade_name"]), str(r["section"]))] = r["id"]
    return class_map


def fetch_holidays() -> pd.DataFrame:
    client = get_authenticated_client()
    res = client.table("holidays").select("*").order("holiday_date", desc=True).execute()
    return pd.DataFrame(res.data or [])


def add_holiday(holiday_date: date, title: str, description: str, teacher_id: str) -> None:
    client = get_authenticated_client()
    client.table("holidays").insert(
        {
            "holiday_date": holiday_date.isoformat(),
            "title": title.strip(),
            "description": description.strip() or None,
            "created_by": teacher_id,
        }
    ).execute()


def delete_holiday(holiday_id: str) -> None:
    client = get_authenticated_client()
    client.table("holidays").delete().eq("id", holiday_id).execute()


def fetch_teachers() -> pd.DataFrame:
    client = get_authenticated_client()
    res = client.table("teachers").select("*").eq("is_active", True).order("full_name").execute()
    return pd.DataFrame(res.data or [])


def fetch_students(class_id: Optional[str] = None, active_only: bool = False) -> pd.DataFrame:
    client = get_authenticated_client()
    query = client.table("students").select("*, classes(id, grade_name, section, academic_year)")
    if class_id:
        query = query.eq("class_id", class_id)
    if active_only:
        query = query.eq("enrollment_status", "Active")
    res = query.order("admission_number").execute()

    rows = []
    for r in res.data or []:
        cls = r.pop("classes", None) or {}
        r["grade_name"] = cls.get("grade_name", "")
        r["section"] = cls.get("section", "")
        r["class_label"] = f"{r['grade_name']} - {r['section']}" if r["grade_name"] else "Unassigned"
        r["portal_linked"] = bool(r.get("auth_user_id"))
        rows.append(r)
    return pd.DataFrame(rows)


def create_student(payload: Dict[str, Any]) -> None:
    client = get_authenticated_client()
    client.table("students").insert(payload).execute()


def bulk_upsert_vtu_students(records: List[Dict[str, Any]]) -> int:
    if not records:
        return 0
    client = get_authenticated_client()
    batch_size = 100
    total = 0
    for i in range(0, len(records), batch_size):
        batch = records[i : i + batch_size]
        client.table("students").upsert(batch, on_conflict="admission_number").execute()
        total += len(batch)
    return total


def update_student(student_id: str, payload: Dict[str, Any]) -> None:
    client = get_authenticated_client()
    client.table("students").update(payload).eq("id", student_id).execute()


def delete_student(student_id: str) -> None:
    client = get_authenticated_client()
    client.table("students").delete().eq("id", student_id).execute()


def fetch_attendance(
    student_id: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> pd.DataFrame:
    client = get_authenticated_client()
    query = client.table("attendance").select("*")
    if student_id:
        query = query.eq("student_id", student_id)
    if start_date:
        query = query.gte("attendance_date", start_date.isoformat())
    if end_date:
        query = query.lte("attendance_date", end_date.isoformat())

    all_rows: List[Dict[str, Any]] = []
    page_size = 1000
    offset = 0
    while True:
        res = query.order("attendance_date", desc=True).range(offset, offset + page_size - 1).execute()
        batch = res.data or []
        all_rows.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size

    return pd.DataFrame(all_rows)


def upsert_attendance_records(records: List[Dict[str, Any]], teacher_id: str) -> int:
    if not records:
        return 0
    client = get_authenticated_client()
    payload = [
        {
            "student_id": rec["student_id"],
            "attendance_date": rec["attendance_date"],
            "status": rec["status"],
            "remarks": (rec.get("remarks") or "").strip() or None,
            "marked_by": teacher_id,
            "updated_by": teacher_id,
        }
        for rec in records
    ]
    client.table("attendance").upsert(payload, on_conflict="student_id,attendance_date").execute()
    return len(payload)


def fetch_attendance_audit_log(limit: int = 50) -> pd.DataFrame:
    client = get_authenticated_client()
    res = (
        client.table("attendance_audit_log")
        .select("*, students(admission_number, full_name), teachers:changed_by(full_name)")
        .order("changed_at", desc=True)
        .limit(limit)
        .execute()
    )
    rows = []
    for r in res.data or []:
        stu = r.pop("students", None) or {}
        tch = r.pop("teachers", None) or {}
        r["admission_number"] = stu.get("admission_number", "")
        r["student_name"] = stu.get("full_name", "")
        r["changed_by_name"] = tch.get("full_name", "System")
        rows.append(r)
    return pd.DataFrame(rows)


def fetch_risk_assessments(student_id: Optional[str] = None) -> pd.DataFrame:
    client = get_authenticated_client()
    query = client.table("risk_assessments").select("*")
    if student_id:
        query = query.eq("student_id", student_id)
    res = query.execute()
    return pd.DataFrame(res.data or [])


def upsert_risk_assessments(records: List[Dict[str, Any]]) -> None:
    if not records:
        return
    client = get_authenticated_client()
    client.table("risk_assessments").upsert(records, on_conflict="student_id").execute()


def save_risk_override(
    student_id: str,
    override_level: Optional[str],
    override_reason: str,
    teacher_id: str,
    computed_level: str,
    attendance_pct: float,
    consecutive_absences: int,
    reasons: List[str],
) -> None:
    client = get_authenticated_client()
    effective = override_level if override_level else computed_level
    payload = {
        "student_id": student_id,
        "attendance_pct": round(attendance_pct, 2),
        "consecutive_absences": consecutive_absences,
        "computed_risk_level": computed_level,
        "override_risk_level": override_level,
        "effective_risk_level": effective,
        "reasons": reasons,
        "override_reason": override_reason.strip() if override_level else None,
        "overridden_by": teacher_id if override_level else None,
    }
    client.table("risk_assessments").upsert(payload, on_conflict="student_id").execute()


def fetch_followups(student_id: Optional[str] = None) -> pd.DataFrame:
    client = get_authenticated_client()
    query = client.table("followups").select(
        "*, students(admission_number, full_name, class_id), teachers:assigned_teacher_id(full_name)"
    )
    if student_id:
        query = query.eq("student_id", student_id)
    res = query.order("followup_date", desc=True).order("created_at", desc=True).execute()

    rows = []
    for r in res.data or []:
        stu = r.pop("students", None) or {}
        tch = r.pop("teachers", None) or {}
        r["admission_number"] = stu.get("admission_number", "")
        r["student_name"] = stu.get("full_name", "")
        r["assigned_teacher_name"] = tch.get("full_name", "Unassigned")
        rows.append(r)
    return pd.DataFrame(rows)


def create_followup(payload: Dict[str, Any]) -> None:
    client = get_authenticated_client()
    client.table("followups").insert(payload).execute()


def update_followup(followup_id: str, payload: Dict[str, Any]) -> None:
    client = get_authenticated_client()
    client.table("followups").update(payload).eq("id", followup_id).execute()


def fetch_notifications(student_id: Optional[str] = None) -> pd.DataFrame:
    client = get_authenticated_client()
    query = client.table("notifications").select("*, teachers:created_by(full_name)")
    if student_id:
        query = query.eq("student_id", student_id)
    res = query.order("created_at", desc=True).execute()
    rows = []
    for r in res.data or []:
        tch = r.pop("teachers", None) or {}
        r["sender_name"] = tch.get("full_name", "School Mentor")
        rows.append(r)
    return pd.DataFrame(rows)


def create_notification(student_id: str, title: str, message: str, severity: str, teacher_id: str) -> None:
    client = get_authenticated_client()
    client.table("notifications").insert(
        {
            "student_id": student_id,
            "title": title.strip(),
            "message": message.strip(),
            "severity": severity,
            "created_by": teacher_id,
        }
    ).execute()


def mark_notification_read(notification_id: str) -> None:
    client = get_authenticated_client()
    client.table("notifications").update({"is_read": True}).eq("id", notification_id).execute()
