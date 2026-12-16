import os

FILES = {
"requirements.txt": r'''streamlit>=1.40.0
supabase>=2.5.0
pandas>=2.3.3
plotly>=5.22.0
openpyxl>=3.1.2
reportlab>=4.2.0
python-dotenv>=1.0.1
''',

".streamlit/config.toml": r'''[theme]
primaryColor = "#1E40AF"
backgroundColor = "#F8FAFC"
secondaryBackgroundColor = "#FFFFFF"
textColor = "#0F172A"
font = "sans serif"
''',

"modules/auth.py": r'''from typing import Dict, Optional, Tuple
import streamlit as st
from supabase import Client, create_client
from config.settings import SUPABASE_ANON_KEY, SUPABASE_URL


def normalize_login_email(raw_email: str) -> str:
    """Allow short login IDs like 'aarav', 'aarav@demo-school', or full email."""
    email = raw_email.strip().lower()
    if not email:
        return ""
    if "@" not in email:
        return f"{email}@demo-school.edu"
    local, domain = email.split("@", 1)
    if "." not in domain:
        return f"{local}@{domain}.edu"
    return email


def create_base_client() -> Client:
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise RuntimeError(
            "Missing SUPABASE_URL or SUPABASE_ANON_KEY. Configure .streamlit/secrets.toml or Streamlit Cloud Secrets."
        )
    return create_client(SUPABASE_URL, SUPABASE_ANON_KEY)


def get_authenticated_client() -> Client:
    client = create_base_client()
    access_token = st.session_state.get("access_token")
    refresh_token = st.session_state.get("refresh_token")

    if access_token:
        try:
            if refresh_token:
                session_resp = client.auth.set_session(access_token, refresh_token)
                if session_resp and session_resp.session:
                    st.session_state["access_token"] = session_resp.session.access_token
                    st.session_state["refresh_token"] = session_resp.session.refresh_token
                    client.postgrest.auth(session_resp.session.access_token)
                    return client
        except Exception:
            pass
        client.postgrest.auth(access_token)
    return client


def login_with_role(email: str, password: str, selected_role: str) -> Tuple[bool, str]:
    email = normalize_login_email(email)
    if not email or not password:
        return False, "Please enter both email/ID and password."

    try:
        client = create_base_client()
        auth_resp = client.auth.sign_in_with_password({"email": email, "password": password})
        if not auth_resp or not auth_resp.user or not auth_resp.session:
            return False, "Invalid credentials."

        user_id = auth_resp.user.id
        access_token = auth_resp.session.access_token
        refresh_token = auth_resp.session.refresh_token
        client.postgrest.auth(access_token)

        if selected_role == "teacher":
            res = (
                client.table("teachers")
                .select("*")
                .eq("auth_user_id", user_id)
                .eq("is_active", True)
                .execute()
            )
            if not res.data:
                try:
                    client.auth.sign_out()
                except Exception:
                    pass
                return (
                    False,
                    "Access denied: This account is not registered as an active Teacher. Please choose Student Portal.",
                )
            profile = res.data[0]
        elif selected_role == "student":
            res = (
                client.table("students")
                .select("*, classes(grade_name, section, academic_year)")
                .eq("auth_user_id", user_id)
                .execute()
            )
            if not res.data:
                try:
                    client.auth.sign_out()
                except Exception:
                    pass
                return (
                    False,
                    "Access denied: This account is not linked to a Student USN. Please choose Teacher Portal.",
                )
            profile = res.data[0]
            if profile.get("enrollment_status") != "Active":
                try:
                    client.auth.sign_out()
                except Exception:
                    pass
                return (
                    False,
                    f"Account access restricted: Student status is '{profile.get('enrollment_status')}'.",
                )
        else:
            return False, "Invalid login role selected."

        st.session_state["authenticated"] = True
        st.session_state["role"] = selected_role
        st.session_state["user_id"] = user_id
        st.session_state["user_email"] = email
        st.session_state["profile"] = profile
        st.session_state["access_token"] = access_token
        st.session_state["refresh_token"] = refresh_token
        return True, "Login successful."

    except Exception as exc:
        err_msg = str(exc)
        if "Invalid login credentials" in err_msg:
            return False, "Invalid ID/email or password."
        return False, f"Authentication error: {err_msg}"


def logout() -> None:
    try:
        client = get_authenticated_client()
        client.auth.sign_out()
    except Exception:
        pass
    for key in list(st.session_state.keys()):
        del st.session_state[key]


def require_role(expected_role: str) -> Optional[Dict]:
    if not st.session_state.get("authenticated"):
        return None
    if st.session_state.get("role") != expected_role:
        return None
    return st.session_state.get("profile")
''',

"modules/attendance.py": r'''import math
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
''',

"modules/risk_engine.py": r'''from typing import Any, Dict, List, Optional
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
''',

"modules/database.py": r'''from datetime import date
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
''',

"modules/excel_handler.py": r'''import io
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
''',

"modules/student_dashboard.py": r'''from typing import Any, Dict
import pandas as pd
import plotly.express as px
import streamlit as st

from config.settings import RISK_BG_COLORS, RISK_COLORS
from modules import attendance as att_mod
from modules import database as db
from modules import risk_engine as risk_mod


def render_student_portal(student_profile: Dict[str, Any]) -> None:
    cls = student_profile.get("classes") or {}
    branch = student_profile.get("branch") or cls.get("grade_name", "")
    sem = student_profile.get("semester")
    sem_label = f"Sem {sem}" if sem else cls.get("section", "")
    class_label = f"{branch} - {sem_label}".strip(" -")

    st.sidebar.markdown(
        f"""
        <div class="sidebar-user-card">
            <div style="font-size:0.75rem;text-transform:uppercase;color:#64748B;font-weight:700;">VTU Student Portal</div>
            <div style="font-size:1.05rem;font-weight:700;color:#0F172A;margin-top:2px;">{student_profile['full_name']}</div>
            <div style="font-size:0.82rem;color:#475569;">USN: {student_profile['admission_number']}</div>
            <div style="font-size:0.82rem;color:#475569;">Branch/Sem: {class_label}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    nav = st.sidebar.radio(
        "My Portal",
        ["My Attendance Overview", "Monthly & Daily History", "Teacher Follow-ups & Notices"],
    )

    if st.sidebar.button("Refresh My Attendance", use_container_width=True):
        st.rerun()

    sid = student_profile["id"]
    settings = db.get_academic_settings()
    holidays_df = db.fetch_holidays()
    raw_att_df = db.fetch_attendance(student_id=sid)
    working_att = att_mod.filter_working_attendance(raw_att_df, holidays_df)
    metrics = att_mod.calculate_student_metrics(working_att, settings, student_profile)
    risk = risk_mod.evaluate_student_risk(metrics, settings, student_profile)

    saved_risk_df = db.fetch_risk_assessments(student_id=sid)
    effective_risk = risk["computed_risk_level"]
    if not saved_risk_df.empty and saved_risk_df.iloc[0].get("override_risk_level"):
        effective_risk = saved_risk_df.iloc[0]["override_risk_level"]

    followups_df = db.fetch_followups(student_id=sid)
    notifications_df = db.fetch_notifications(student_id=sid)

    if nav == "My Attendance Overview":
        _student_overview(student_profile, class_label, settings, metrics, effective_risk, risk["reasons"], working_att, notifications_df)
    elif nav == "Monthly & Daily History":
        _student_history(settings, working_att)
    elif nav == "Teacher Follow-ups & Notices":
        _student_followups_notices(followups_df, notifications_df)


def _student_overview(
    student_profile: Dict[str, Any],
    class_label: str,
    settings: Dict[str, Any],
    metrics: Dict[str, Any],
    effective_risk: str,
    reasons: list,
    working_att: pd.DataFrame,
    notifications_df: pd.DataFrame,
) -> None:
    st.title(f"Welcome, {student_profile['full_name']}")
    st.caption(
        f"{settings['school_name']} | VTU USN: {student_profile['admission_number']} | {class_label}"
    )

    threshold = settings["eligibility_threshold"]
    pct = metrics["attendance_pct"]

    if metrics["total_working_days"] == 0:
        st.info("No working-day attendance records have been posted yet.")
    elif metrics["eligible"]:
        st.success(
            f"VTU Attendance Status: **ELIGIBLE** — Your attendance is **{pct:.1f}%**, meeting the **{threshold:.0f}%** requirement."
        )
    else:
        needed = metrics["classes_needed_for_threshold"]
        st.error(
            f"Eligibility Warning: **BELOW {threshold:.0f}% THRESHOLD** — Your current attendance is **{pct:.1f}%**. "
            f"You need **{needed} consecutive Present day(s)** to recover to {threshold:.0f}%."
        )

    if metrics["declining_trend"]:
        st.warning(
            f"Declining Attendance Notice: Your attendance dropped by **{metrics['monthly_drop_pct']:.1f}%** compared to the previous month."
        )

    if metrics["consecutive_absences"] >= settings["warning_consecutive_absences"]:
        st.warning(
            f"Consecutive Absence Alert: You have **{metrics['consecutive_absences']} consecutive absent day(s)** recorded."
        )

    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        st.markdown(
            f"""<div class="kpi-card" style="border-top:4px solid {'#16A34A' if metrics['eligible'] else '#DC2626'};">
            <div class="kpi-title">Attendance %</div>
            <div class="kpi-value">{pct:.1f}%</div>
            <div class="kpi-sub">Required: {threshold:.0f}%</div></div>""",
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            f"""<div class="kpi-card" style="border-top:4px solid #1E40AF;">
            <div class="kpi-title">Working Days</div>
            <div class="kpi-value">{metrics['total_working_days']}</div>
            <div class="kpi-sub">Recorded classes</div></div>""",
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            f"""<div class="kpi-card" style="border-top:4px solid #16A34A;">
            <div class="kpi-title">Present Days</div>
            <div class="kpi-value">{metrics['present_days']}</div>
            <div class="kpi-sub">Classes attended</div></div>""",
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            f"""<div class="kpi-card" style="border-top:4px solid #DC2626;">
            <div class="kpi-title">Absent Days</div>
            <div class="kpi-value">{metrics['absent_days']}</div>
            <div class="kpi-sub">Consecutive: {metrics['consecutive_absences']}</div></div>""",
            unsafe_allow_html=True,
        )
    with c5:
        badge_bg = RISK_BG_COLORS.get(effective_risk, "#F1F5F9")
        badge_fg = RISK_COLORS.get(effective_risk, "#0F172A")
        st.markdown(
            f"""<div class="kpi-card" style="border-top:4px solid {badge_fg};background:{badge_bg};">
            <div class="kpi-title">Risk Standing</div>
            <div class="kpi-value" style="color:{badge_fg};font-size:1.5rem;">{effective_risk}</div>
            <div class="kpi-sub">Late arrivals: {metrics['late_days']}</div></div>""",
            unsafe_allow_html=True,
        )

    ia_val = student_profile.get("ia_average")
    asg_val = student_profile.get("assignment_completion")
    if ia_val is not None or asg_val is not None:
        a1, a2 = st.columns(2)
        if ia_val is not None:
            a1.metric("Internal Assessment (IA) Average", f"{float(ia_val):.1f} / 100")
        if asg_val is not None:
            a2.metric("Assignment Completion", f"{float(asg_val):.1f}%")

    st.markdown("---")
    col_l, col_r = st.columns([2, 1])
    with col_l:
        st.subheader("Monthly Attendance Trend")
        monthly_df = att_mod.build_monthly_summary(working_att, settings)
        if monthly_df.empty:
            st.info("Cohort baseline loaded. Daily monthly breakdown will populate as new daily sessions are marked.")
        else:
            fig = px.bar(
                monthly_df,
                x="Month",
                y="Attendance %",
                text=monthly_df["Attendance %"].map(lambda v: f"{v:.1f}%"),
                template="plotly_white",
            )
            fig.add_hline(y=threshold, line_dash="dash", line_color="#DC2626", annotation_text=f"Target {threshold:.0f}%")
            fig.update_yaxes(range=[0, 105])
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=20, b=10))
            st.plotly_chart(fig, use_container_width=True)

    with col_r:
        st.subheader("Day Breakdown")
        pie_df = pd.DataFrame(
            {
                "Status": ["Present", "Absent", "Late"],
                "Days": [metrics["present_days"], metrics["absent_days"], metrics["late_days"]],
            }
        )
        fig_p = px.pie(
            pie_df,
            names="Status",
            values="Days",
            hole=0.45,
            color="Status",
            color_discrete_map={"Present": "#16A34A", "Absent": "#DC2626", "Late": "#D97706"},
            template="plotly_white",
        )
        fig_p.update_layout(height=320, margin=dict(l=10, r=10, t=20, b=10))
        st.plotly_chart(fig_p, use_container_width=True)

    st.subheader("Attendance & Eligibility Factors")
    for r in reasons:
        st.write(f"- {r}")

    if not notifications_df.empty:
        unread = notifications_df[~notifications_df["is_read"]]
        if not unread.empty:
            st.info(f"You have **{len(unread)} unread teacher notification(s)**. Open 'Teacher Follow-ups & Notices' to review.")


def _student_history(settings: Dict[str, Any], working_att: pd.DataFrame) -> None:
    st.title("Monthly & Daily Attendance History")
    if working_att.empty:
        st.info("No daily attendance entries logged yet (only semester baseline summary is active).")
        return

    st.subheader("Monthly Summary")
    monthly_df = att_mod.build_monthly_summary(working_att, settings)
    st.dataframe(monthly_df, use_container_width=True, hide_index=True)

    st.subheader("Daily Attendance Log (Read-Only)")
    df_disp = working_att.copy()
    df_disp["Month"] = pd.to_datetime(df_disp["attendance_date_dt"]).dt.strftime("%b %Y")
    months = ["All Months"] + df_disp["Month"].unique().tolist()
    sel_m = st.selectbox("Filter by Month", months)
    if sel_m != "All Months":
        df_disp = df_disp[df_disp["Month"] == sel_m]

    st.dataframe(
        df_disp.sort_values("attendance_date", ascending=False)[["attendance_date", "status", "remarks"]],
        use_container_width=True,
        hide_index=True,
    )


def _student_followups_notices(followups_df: pd.DataFrame, notifications_df: pd.DataFrame) -> None:
    st.title("Teacher Follow-ups & Notifications")

    st.subheader("Notifications from Faculty Mentors")
    if notifications_df.empty:
        st.info("No notifications at this time.")
    else:
        for _, n in notifications_df.iterrows():
            sev = n.get("severity", "Info")
            status_tag = "UNREAD" if not n.get("is_read") else "Read"
            with st.container(border=True):
                c1, c2 = st.columns([4, 1])
                with c1:
                    st.markdown(f"**[{sev}] {n['title']}** — *{status_tag}*")
                    st.write(n["message"])
                    st.caption(f"From: {n.get('sender_name', 'Faculty')} | Sent: {str(n['created_at'])[:16]}")
                with c2:
                    if not n.get("is_read"):
                        if st.button("Mark Read", key=f"read_{n['id']}"):
                            db.mark_notification_read(n["id"])
                            st.rerun()

    st.markdown("---")
    st.subheader("Scheduled Follow-up & Counselling Notices")
    if followups_df.empty:
        st.info("No follow-up meetings or notices recorded for your USN.")
    else:
        st.dataframe(
            followups_df[
                ["followup_date", "action_type", "status", "next_followup_date", "assigned_teacher_name", "remarks"]
            ],
            use_container_width=True,
            hide_index=True,
        )
''',

"modules/teacher_dashboard.py": r'''from datetime import date, timedelta
from typing import Any, Dict
import pandas as pd
import plotly.express as px
import streamlit as st

from config.settings import (
    ATTENDANCE_STATUSES,
    FOLLOWUP_ACTION_TYPES,
    FOLLOWUP_PRIORITIES,
    FOLLOWUP_STATUSES,
    RISK_COLORS,
    RISK_LEVELS,
)
from modules import attendance as att_mod
from modules import database as db
from modules import excel_handler as xl
from modules import followups as fu_mod
from modules import pdf_reports as pdf
from modules import risk_engine as risk_mod


def _render_kpi_card(title: str, value: str, subtitle: str, accent: str = "#1E40AF") -> None:
    st.markdown(
        f"""
        <div class="kpi-card" style="border-top: 4px solid {accent};">
            <div class="kpi-title">{title}</div>
            <div class="kpi-value">{value}</div>
            <div class="kpi-sub">{subtitle}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _sync_risk_table(analytics_df: pd.DataFrame, existing_risks_df: pd.DataFrame) -> None:
    if analytics_df.empty:
        return
    ov_map = {}
    if existing_risks_df is not None and not existing_risks_df.empty:
        for _, r in existing_risks_df.iterrows():
            ov_map[r["student_id"]] = r.to_dict()

    payload = []
    for _, row in analytics_df.iterrows():
        sid = row["student_id"]
        prev = ov_map.get(sid, {})
        ov_level = prev.get("override_risk_level")
        eff = ov_level if ov_level else row["computed_risk_level"]
        payload.append(
            {
                "student_id": sid,
                "attendance_pct": float(row["attendance_pct"]),
                "consecutive_absences": int(row["consecutive_absences"]),
                "computed_risk_level": row["computed_risk_level"],
                "override_risk_level": ov_level,
                "effective_risk_level": eff,
                "reasons": row["reasons"],
                "override_reason": prev.get("override_reason"),
                "overridden_by": prev.get("overridden_by"),
            }
        )
    try:
        db.upsert_risk_assessments(payload)
    except Exception:
        pass


def render_teacher_portal(teacher: Dict[str, Any]) -> None:
    st.sidebar.markdown(
        f"""
        <div class="sidebar-user-card">
            <div style="font-size:0.75rem;text-transform:uppercase;color:#64748B;font-weight:700;">Faculty Mentor Portal</div>
            <div style="font-size:1.05rem;font-weight:700;color:#0F172A;margin-top:2px;">{teacher['full_name']}</div>
            <div style="font-size:0.82rem;color:#475569;">ID: {teacher['employee_id']} | {teacher.get('department') or 'Faculty'}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    nav = st.sidebar.radio(
        "Navigation",
        [
            "Dashboard Overview",
            "Daily & Bulk Attendance",
            "Student Management (VTU USN)",
            "Dropout Risk & Alerts",
            "Follow-ups & Interventions",
            "VTU Dataset & Excel Import/Export",
            "Reports & Audit Trail",
            "Branches & Academic Settings",
        ],
    )

    if st.sidebar.button("Refresh Data", use_container_width=True):
        st.rerun()

    settings = db.get_academic_settings()
    classes_df = db.fetch_classes()
    students_df = db.fetch_students()
    holidays_df = db.fetch_holidays()
    attendance_df = db.fetch_attendance()
    risk_overrides_df = db.fetch_risk_assessments()
    followups_df = fu_mod.enrich_followups_status(db.fetch_followups())
    teachers_df = db.fetch_teachers()

    analytics_df = risk_mod.build_school_analytics_table(
        students_df, attendance_df, holidays_df, risk_overrides_df, settings
    )

    if nav == "Dashboard Overview":
        _sync_risk_table(analytics_df, risk_overrides_df)
        _page_overview(settings, classes_df, students_df, attendance_df, holidays_df, analytics_df, followups_df)
    elif nav == "Daily & Bulk Attendance":
        _page_attendance(teacher, settings, classes_df, students_df, attendance_df, holidays_df)
    elif nav == "Student Management (VTU USN)":
        _page_students(classes_df, students_df, analytics_df, followups_df)
    elif nav == "Dropout Risk & Alerts":
        _sync_risk_table(analytics_df, risk_overrides_df)
        _page_risk_alerts(teacher, settings, analytics_df)
    elif nav == "Follow-ups & Interventions":
        _page_followups(teacher, analytics_df, followups_df, teachers_df)
    elif nav == "VTU Dataset & Excel Import/Export":
        _page_excel(teacher, settings, students_df, holidays_df, analytics_df, attendance_df)
    elif nav == "Reports & Audit Trail":
        _page_reports_audit(settings, classes_df, analytics_df, attendance_df, holidays_df, followups_df)
    elif nav == "Branches & Academic Settings":
        _page_settings(teacher, settings, classes_df, holidays_df)


def _page_overview(
    settings: Dict[str, Any],
    classes_df: pd.DataFrame,
    students_df: pd.DataFrame,
    attendance_df: pd.DataFrame,
    holidays_df: pd.DataFrame,
    analytics_df: pd.DataFrame,
    followups_df: pd.DataFrame,
) -> None:
    st.title("Faculty Mentor Dashboard")
    st.caption(
        f"{settings['school_name']} | Academic Year: {settings['academic_year']} | VTU Eligibility: {settings['eligibility_threshold']:.0f}%"
    )

    if analytics_df.empty:
        st.info("No student records found yet. Add students or import your VTU CSV/Excel dataset.")
        return

    active_df = analytics_df[analytics_df["enrollment_status"] == "Active"]
    total_students = len(active_df)
    avg_att = active_df["attendance_pct"].mean() if total_students else 0.0
    meeting_cnt = int(active_df["eligible"].sum())
    below_cnt = total_students - meeting_cnt

    warn_cnt = int((active_df["effective_risk_level"] == "Warning").sum())
    risk_cnt = int((active_df["effective_risk_level"] == "At Risk").sum())
    crit_cnt = int((active_df["effective_risk_level"] == "Critical").sum())

    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        _render_kpi_card("Enrolled Students", str(total_students), "Active VTU USNs", "#1E40AF")
    with c2:
        _render_kpi_card("Avg Attendance", f"{avg_att:.1f}%", f"Target: {settings['eligibility_threshold']:.0f}%", "#0284C7")
    with c3:
        _render_kpi_card("Eligible >= 75%", str(meeting_cnt), "Meeting VTU mandate", "#16A34A")
    with c4:
        _render_kpi_card("Not Eligible", str(below_cnt), "Below 75% threshold", "#EA580C")
    with c5:
        _render_kpi_card("Risk Alerts", f"{crit_cnt} / {risk_cnt} / {warn_cnt}", "Critical / At Risk / Warn", "#DC2626")

    overdue_fu = (
        followups_df[followups_df["display_status"] == "Overdue"]
        if not followups_df.empty
        else pd.DataFrame()
    )
    pending_fu = (
        followups_df[followups_df["display_status"] == "Pending"]
        if not followups_df.empty
        else pd.DataFrame()
    )
    if crit_cnt > 0 or not overdue_fu.empty:
        st.warning(
            f"Action Required: **{crit_cnt} Critical** risk student(s), **{risk_cnt} At Risk** student(s), and **{len(overdue_fu)} overdue follow-up(s)** require mentor review."
        )

    st.markdown("---")
    working_att = att_mod.filter_working_attendance(attendance_df, holidays_df)

    col_left, col_right = st.columns([2, 1])
    with col_left:
        st.subheader("Attendance Trend (Daily / Weekly / Monthly)")
        granularity = st.radio(
            "View Granularity", ["Daily", "Weekly", "Monthly"], horizontal=True, key="dash_granularity"
        )
        daily_df = att_mod.build_daily_trend(working_att, settings)
        if daily_df.empty:
            st.info("Daily trend charts populate as daily class sessions are marked (cohort baseline active).")
        else:
            if granularity == "Daily":
                fig = px.line(daily_df, x="Date", y="Attendance %", markers=True, template="plotly_white")
            elif granularity == "Weekly":
                wk = daily_df.copy()
                wk["Week"] = pd.to_datetime(wk["Date"]).dt.to_period("W").apply(lambda p: p.start_time.date())
                wk_agg = wk.groupby("Week", as_index=False).agg({"Attendance %": "mean"})
                fig = px.line(wk_agg, x="Week", y="Attendance %", markers=True, template="plotly_white")
            else:
                mo = daily_df.copy()
                mo["Month"] = pd.to_datetime(mo["Date"]).dt.to_period("M").astype(str)
                mo_agg = mo.groupby("Month", as_index=False).agg({"Attendance %": "mean"})
                fig = px.bar(mo_agg, x="Month", y="Attendance %", template="plotly_white", text_auto=".1f")

            fig.add_hline(
                y=settings["eligibility_threshold"],
                line_dash="dash",
                line_color="#DC2626",
                annotation_text=f"Eligibility ({settings['eligibility_threshold']:.0f}%)",
            )
            fig.update_yaxes(range=[0, 105])
            fig.update_layout(height=340, margin=dict(l=10, r=10, t=25, b=10))
            st.plotly_chart(fig, use_container_width=True)

    with col_right:
        st.subheader("Dropout Risk Distribution")
        risk_counts = (
            active_df["effective_risk_level"]
            .value_counts()
            .reindex(RISK_LEVELS, fill_value=0)
            .reset_index()
        )
        risk_counts.columns = ["Risk Level", "Students"]
        fig_pie = px.pie(
            risk_counts,
            names="Risk Level",
            values="Students",
            hole=0.48,
            color="Risk Level",
            color_discrete_map=RISK_COLORS,
            template="plotly_white",
        )
        fig_pie.update_layout(height=340, margin=dict(l=10, r=10, t=25, b=10))
        st.plotly_chart(fig_pie, use_container_width=True)

    c_left, c_right = st.columns(2)
    with c_left:
        st.subheader("Branch / Semester Attendance Comparison")
        cls_agg = (
            active_df.groupby("class_label", as_index=False)
            .agg(Avg_Attendance=("attendance_pct", "mean"), Students=("student_id", "count"))
            .sort_values("Avg_Attendance", ascending=True)
        )
        fig_cls = px.bar(
            cls_agg,
            x="Avg_Attendance",
            y="class_label",
            orientation="h",
            text=cls_agg["Avg_Attendance"].map(lambda v: f"{v:.1f}%"),
            color="Avg_Attendance",
            color_continuous_scale=["#DC2626", "#D97706", "#16A34A"],
            range_color=[50, 100],
            template="plotly_white",
        )
        fig_cls.add_vline(x=settings["eligibility_threshold"], line_dash="dash", line_color="#1E40AF")
        fig_cls.update_layout(height=310, coloraxis_showscale=False, margin=dict(l=10, r=10, t=20, b=10))
        st.plotly_chart(fig_cls, use_container_width=True)

    with c_right:
        st.subheader("Student Attendance Distribution")
        fig_hist = px.histogram(
            active_df,
            x="attendance_pct",
            nbins=10,
            range_x=[0, 100],
            color="effective_risk_level",
            color_discrete_map=RISK_COLORS,
            template="plotly_white",
            labels={"attendance_pct": "Attendance %"},
        )
        fig_hist.update_layout(height=310, margin=dict(l=10, r=10, t=20, b=10))
        st.plotly_chart(fig_hist, use_container_width=True)

    st.markdown("---")
    w1, w2, w3 = st.columns(3)
    with w1:
        st.subheader("Consecutive Absences")
        consec_df = active_df[active_df["consecutive_absences"] >= settings["warning_consecutive_absences"]].sort_values(
            "consecutive_absences", ascending=False
        )
        if consec_df.empty:
            st.success("No students currently have extended consecutive absences.")
        else:
            st.dataframe(
                consec_df[["admission_number", "full_name", "class_label", "consecutive_absences"]],
                use_container_width=True,
                hide_index=True,
            )

    with w2:
        st.subheader("Declining Attendance")
        dec_df = active_df[active_df["declining_trend"]].sort_values("monthly_drop_pct", ascending=False)
        if dec_df.empty:
            st.success("No sharp monthly attendance drops detected.")
        else:
            st.dataframe(
                dec_df[["admission_number", "full_name", "attendance_pct", "monthly_drop_pct"]],
                use_container_width=True,
                hide_index=True,
            )

    with w3:
        st.subheader("Pending & Overdue Follow-ups")
        open_fu = pd.concat([overdue_fu, pending_fu], ignore_index=True) if (not overdue_fu.empty or not pending_fu.empty) else pd.DataFrame()
        if open_fu.empty:
            st.success("All follow-up actions are completed.")
        else:
            st.dataframe(
                open_fu[["student_name", "action_type", "display_status", "next_followup_date"]].head(8),
                use_container_width=True,
                hide_index=True,
            )

    st.markdown("---")
    st.subheader("Searchable & Filterable VTU Student Directory")
    f1, f2, f3 = st.columns([2, 1, 1])
    with f1:
        search_q = st.text_input("Search by Name or VTU USN", key="ov_search")
    with f2:
        class_opts = ["All Branches/Sem"] + sorted(active_df["class_label"].unique().tolist())
        sel_cls = st.selectbox("Filter by Branch & Sem", class_opts, key="ov_cls")
    with f3:
        risk_opts = ["All Risk Levels"] + RISK_LEVELS
        sel_risk = st.selectbox("Filter by Risk", risk_opts, key="ov_risk")

    filtered = active_df.copy()
    if search_q:
        q = search_q.strip().lower()
        filtered = filtered[
            filtered["full_name"].str.lower().str.contains(q, na=False)
            | filtered["admission_number"].str.lower().str.contains(q, na=False)
        ]
    if sel_cls != "All Branches/Sem":
        filtered = filtered[filtered["class_label"] == sel_cls]
    if sel_risk != "All Risk Levels":
        filtered = filtered[filtered["effective_risk_level"] == sel_risk]

    display_cols = [
        "admission_number",
        "full_name",
        "class_label",
        "total_working_days",
        "present_days",
        "absent_days",
        "attendance_pct",
        "consecutive_absences",
        "effective_risk_level",
        "reasons_text",
    ]
    st.dataframe(filtered[display_cols], use_container_width=True, hide_index=True)

    st.subheader("Recent Attendance System Activity")
    audit_df = db.fetch_attendance_audit_log(limit=12)
    if audit_df.empty:
        st.info("No recent daily attendance modifications logged yet.")
    else:
        st.dataframe(
            audit_df[["changed_at", "admission_number", "student_name", "attendance_date", "action_type", "old_status", "new_status", "changed_by_name"]],
            use_container_width=True,
            hide_index=True,
        )


def _page_attendance(
    teacher: Dict[str, Any],
    settings: Dict[str, Any],
    classes_df: pd.DataFrame,
    students_df: pd.DataFrame,
    attendance_df: pd.DataFrame,
    holidays_df: pd.DataFrame,
) -> None:
    st.title("Daily & Bulk Attendance Management")

    if classes_df.empty or students_df.empty:
        st.warning("Ensure branches/semesters and active students exist before marking attendance.")
        return

    tab_mark, tab_edit, tab_holidays = st.tabs(
        ["Mark Class Attendance", "Edit Individual Attendance", "Manage Holidays"]
    )

    holiday_dates = set()
    if not holidays_df.empty:
        holiday_dates = set(pd.to_datetime(holidays_df["holiday_date"]).dt.date.tolist())

    with tab_mark:
        c1, c2 = st.columns([2, 1])
        with c1:
            class_map = {r["class_label"]: r["id"] for _, r in classes_df.iterrows()}
            sel_class_label = st.selectbox("Select Branch & Semester", list(class_map.keys()), key="att_cls")
            sel_class_id = class_map[sel_class_label]
        with c2:
            att_date = st.date_input("Attendance Date", value=date.today(), max_value=date.today(), key="att_date")

        if att_date in holiday_dates:
            st.error(f"{att_date} is marked as an institutional holiday.")
        elif att_date.weekday() in (5, 6):
            st.info(f"{att_date} falls on a weekend.")

        class_students = students_df[
            (students_df["class_id"] == sel_class_id) & (students_df["enrollment_status"] == "Active")
        ].sort_values("admission_number")

        if class_students.empty:
            st.info("No active students found in this branch/semester.")
        else:
            existing_for_date = pd.DataFrame()
            if not attendance_df.empty:
                existing_for_date = attendance_df[
                    pd.to_datetime(attendance_df["attendance_date"]).dt.date == att_date
                ]
            existing_map = {
                r["student_id"]: {"status": r["status"], "remarks": r.get("remarks") or ""}
                for _, r in existing_for_date.iterrows()
            }

            q_col1, _ = st.columns([1, 3])
            with q_col1:
                mark_all_present = st.checkbox("Quick-fill Unmarked as Present", value=True)

            with st.form("bulk_attendance_form"):
                entries = []
                for _, stu in class_students.iterrows():
                    sid = stu["id"]
                    prev = existing_map.get(sid, {})
                    default_status = prev.get("status", "Present" if mark_all_present else "Absent")
                    default_remarks = prev.get("remarks", "")

                    col_a, col_b, col_c = st.columns([2.2, 1.5, 2])
                    with col_a:
                        st.markdown(f"**{stu['admission_number']}** — {stu['full_name']}")
                    with col_b:
                        st_choice = st.selectbox(
                            "Status",
                            ATTENDANCE_STATUSES,
                            index=ATTENDANCE_STATUSES.index(default_status),
                            key=f"att_st_{sid}_{att_date}",
                            label_visibility="collapsed",
                        )
                    with col_c:
                        rem = st.text_input(
                            "Remarks",
                            value=default_remarks,
                            placeholder="Optional remarks",
                            key=f"att_rm_{sid}_{att_date}",
                            label_visibility="collapsed",
                        )
                    entries.append(
                        {
                            "student_id": sid,
                            "attendance_date": att_date.isoformat(),
                            "status": st_choice,
                            "remarks": rem,
                        }
                    )

                submitted = st.form_submit_button("Save Class Attendance", type="primary", use_container_width=True)
                if submitted:
                    if att_date in holiday_dates:
                        st.error("Blocked: Cannot save attendance on an official holiday.")
                    else:
                        cnt = db.upsert_attendance_records(entries, teacher["id"])
                        st.success(f"Saved attendance for {cnt} student(s) on {att_date}.")
                        st.rerun()

    with tab_edit:
        st.subheader("Edit / Correct Individual Attendance Entry")
        stu_opts = {
            f"{r['admission_number']} — {r['full_name']} ({r['class_label']})": r["id"]
            for _, r in students_df.iterrows()
        }
        sel_stu_label = st.selectbox("Select Student", list(stu_opts.keys()), key="edit_att_stu")
        sel_stu_id = stu_opts[sel_stu_label]
        edit_date = st.date_input("Select Date to Edit", value=date.today(), max_value=date.today(), key="edit_att_date")

        stu_hist = (
            attendance_df[attendance_df["student_id"] == sel_stu_id].sort_values("attendance_date", ascending=False)
            if not attendance_df.empty
            else pd.DataFrame()
        )
        cur_row = (
            stu_hist[pd.to_datetime(stu_hist["attendance_date"]).dt.date == edit_date]
            if not stu_hist.empty
            else pd.DataFrame()
        )

        cur_status = cur_row.iloc[0]["status"] if not cur_row.empty else "Present"
        cur_rem = (cur_row.iloc[0].get("remarks") or "") if not cur_row.empty else ""

        with st.form("single_att_edit_form"):
            new_status = st.selectbox("Corrected Status", ATTENDANCE_STATUSES, index=ATTENDANCE_STATUSES.index(cur_status))
            new_remarks = st.text_input("Correction Reason / Remarks", value=cur_rem, placeholder="e.g., Medical leave verified")
            save_single = st.form_submit_button("Update Attendance Record", type="primary")
            if save_single:
                if edit_date in holiday_dates:
                    st.error("Cannot record attendance on a holiday.")
                elif not new_remarks.strip() and not cur_row.empty and new_status != cur_status:
                    st.error("Please enter a reason when changing an existing attendance status.")
                else:
                    db.upsert_attendance_records(
                        [
                            {
                                "student_id": sel_stu_id,
                                "attendance_date": edit_date.isoformat(),
                                "status": new_status,
                                "remarks": new_remarks,
                            }
                        ],
                        teacher["id"],
                    )
                    st.success("Attendance record updated and logged in audit trail.")
                    st.rerun()

        if not stu_hist.empty:
            st.markdown("#### Recent Daily Attendance History")
            st.dataframe(
                stu_hist[["attendance_date", "status", "remarks", "updated_at"]].head(20),
                use_container_width=True,
                hide_index=True,
            )

    with tab_holidays:
        st.subheader("Institutional Holidays & Non-Working Days")
        with st.form("add_holiday_form"):
            hc1, hc2 = st.columns(2)
            with hc1:
                h_date = st.date_input("Holiday Date", value=date.today())
            with hc2:
                h_title = st.text_input("Holiday Title", placeholder="e.g., VTU Convocation Holiday")
            h_desc = st.text_input("Description (optional)")
            if st.form_submit_button("Add Holiday"):
                if not h_title.strip():
                    st.error("Holiday title is required.")
                else:
                    try:
                        db.add_holiday(h_date, h_title, h_desc, teacher["id"])
                        st.success(f"Added holiday: {h_date} — {h_title}")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not add holiday: {exc}")

        if not holidays_df.empty:
            st.dataframe(holidays_df[["holiday_date", "title", "description"]], use_container_width=True, hide_index=True)
            del_opts = {f"{r['holiday_date']} — {r['title']}": r["id"] for _, r in holidays_df.iterrows()}
            del_sel = st.selectbox("Remove Holiday", list(del_opts.keys()), key="del_hol_sel")
            if st.button("Delete Selected Holiday"):
                db.delete_holiday(del_opts[del_sel])
                st.success("Holiday removed.")
                st.rerun()


def _page_students(
    classes_df: pd.DataFrame,
    students_df: pd.DataFrame,
    analytics_df: pd.DataFrame,
    followups_df: pd.DataFrame,
) -> None:
    st.title("VTU Student Profile Management")

    tab_dir, tab_add, tab_edit = st.tabs(["Directory & Profile View", "Add New Student (USN)", "Edit / Delete Student"])
    class_map = {r["class_label"]: r["id"] for _, r in classes_df.iterrows()} if not classes_df.empty else {}

    with tab_dir:
        if analytics_df.empty:
            st.info("No students found.")
        else:
            s_query = st.text_input("Search Student (Name / VTU USN)", key="stu_dir_search")
            view_df = analytics_df.copy()
            if s_query:
                q = s_query.strip().lower()
                view_df = view_df[
                    view_df["full_name"].str.lower().str.contains(q, na=False)
                    | view_df["admission_number"].str.lower().str.contains(q, na=False)
                ]
            st.dataframe(
                view_df[
                    [
                        "admission_number",
                        "full_name",
                        "class_label",
                        "guardian_name",
                        "guardian_phone",
                        "enrollment_status",
                        "portal_linked",
                        "attendance_pct",
                        "effective_risk_level",
                    ]
                ],
                use_container_width=True,
                hide_index=True,
            )

            st.markdown("---")
            st.subheader("Inspect Individual Student Profile")
            prof_opts = {f"{r['admission_number']} — {r['full_name']}": r["student_id"] for _, r in analytics_df.iterrows()}
            sel_prof = st.selectbox("Select Student USN", list(prof_opts.keys()), key="stu_prof_sel")
            sid = prof_opts[sel_prof]
            s_row = analytics_df[analytics_df["student_id"] == sid].iloc[0].to_dict()

            p1, p2, p3, p4 = st.columns(4)
            p1.metric("Attendance %", f"{s_row['attendance_pct']:.1f}%")
            p2.metric("Present / Working", f"{s_row['present_days']} / {s_row['total_working_days']}")
            p3.metric("Consecutive Absences", str(s_row["consecutive_absences"]))
            p4.metric("Risk Level", s_row["effective_risk_level"])

            st.write("**Risk Factors:**")
            for reason in s_row["reasons"]:
                st.write(f"- {reason}")

            stu_fu = followups_df[followups_df["student_id"] == sid] if not followups_df.empty else pd.DataFrame()
            st.write("**Follow-up History:**")
            if stu_fu.empty:
                st.caption("No follow-ups recorded for this student.")
            else:
                st.dataframe(
                    stu_fu[["followup_date", "action_type", "priority", "display_status", "remarks", "outcome"]],
                    use_container_width=True,
                    hide_index=True,
                )

    with tab_add:
        if not class_map:
            st.warning("Create a Branch & Semester first under Branches & Academic Settings.")
        else:
            with st.form("add_student_form"):
                c1, c2 = st.columns(2)
                with c1:
                    adm_no = st.text_input("VTU USN *", placeholder="e.g., 1ZZ23CS045")
                    full_name = st.text_input("Student Name *")
                    cls_label = st.selectbox("Branch & Semester *", list(class_map.keys()))
                    stu_email = st.text_input("Student Email (Portal Login)", placeholder="name@demo-school.edu")
                with c2:
                    stu_phone = st.text_input("Student Phone")
                    g_name = st.text_input("Parent / Guardian Name *")
                    g_phone = st.text_input("Parent / Guardian Phone *")
                    g_email = st.text_input("Parent / Guardian Email")

                if st.form_submit_button("Add Student", type="primary"):
                    if not adm_no.strip() or not full_name.strip() or not g_name.strip() or not g_phone.strip():
                        st.error("Please fill all required (*) fields.")
                    else:
                        try:
                            branch_val = cls_label.split(" - ")[0].strip()
                            sem_part = cls_label.split(" - ")[-1].replace("Sem", "").strip()
                            sem_val = int(sem_part) if sem_part.isdigit() else None
                            db.create_student(
                                {
                                    "admission_number": adm_no.strip().upper(),
                                    "full_name": full_name.strip(),
                                    "class_id": class_map[cls_label],
                                    "branch": branch_val,
                                    "semester": sem_val,
                                    "email": stu_email.strip().lower() or None,
                                    "phone": stu_phone.strip() or None,
                                    "guardian_name": g_name.strip(),
                                    "guardian_phone": g_phone.strip(),
                                    "guardian_email": g_email.strip().lower() or None,
                                    "enrollment_status": "Active",
                                }
                            )
                            st.success(f"Student {full_name.strip()} ({adm_no.strip().upper()}) added.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Error adding student: {exc}")

    with tab_edit:
        if students_df.empty:
            st.info("No students to edit.")
        else:
            edit_opts = {f"{r['admission_number']} — {r['full_name']}": r["id"] for _, r in students_df.iterrows()}
            sel_edit = st.selectbox("Choose Student USN to Edit or Remove", list(edit_opts.keys()), key="stu_edit_sel")
            edit_id = edit_opts[sel_edit]
            cur = students_df[students_df["id"] == edit_id].iloc[0]

            with st.form("edit_student_form"):
                ec1, ec2 = st.columns(2)
                class_labels = list(class_map.keys())
                cur_cls_idx = class_labels.index(cur["class_label"]) if cur["class_label"] in class_labels else 0
                statuses = ["Active", "Inactive", "Transferred"]

                with ec1:
                    e_name = st.text_input("Student Name *", value=cur["full_name"])
                    e_cls = st.selectbox("Branch & Semester", class_labels, index=cur_cls_idx)
                    e_email = st.text_input("Student Email", value=cur.get("email") or "")
                    e_status = st.selectbox("Enrollment Status", statuses, index=statuses.index(cur["enrollment_status"]))
                with ec2:
                    e_phone = st.text_input("Student Phone", value=cur.get("phone") or "")
                    e_gname = st.text_input("Guardian Name *", value=cur["guardian_name"])
                    e_gphone = st.text_input("Guardian Phone *", value=cur["guardian_phone"])
                    e_gemail = st.text_input("Guardian Email", value=cur.get("guardian_email") or "")

                if st.form_submit_button("Update Student Profile", type="primary"):
                    if not e_name.strip() or not e_gname.strip() or not e_gphone.strip():
                        st.error("Required fields cannot be empty.")
                    else:
                        try:
                            db.update_student(
                                edit_id,
                                {
                                    "full_name": e_name.strip(),
                                    "class_id": class_map[e_cls],
                                    "email": e_email.strip().lower() or None,
                                    "phone": e_phone.strip() or None,
                                    "guardian_name": e_gname.strip(),
                                    "guardian_phone": e_gphone.strip(),
                                    "guardian_email": e_gemail.strip().lower() or None,
                                    "enrollment_status": e_status,
                                },
                            )
                            st.success("Student profile updated.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Update failed: {exc}")

            with st.expander("Danger Zone: Delete Student Record"):
                st.warning("Deleting a student permanently removes their attendance, risk assessments, and follow-up history.")
                confirm_del = st.checkbox(f"I confirm deleting {cur['full_name']} ({cur['admission_number']})")
                if st.button("Permanently Delete Student", type="secondary", disabled=not confirm_del):
                    db.delete_student(edit_id)
                    st.success("Student record deleted.")
                    st.rerun()


def _page_risk_alerts(
    teacher: Dict[str, Any],
    settings: Dict[str, Any],
    analytics_df: pd.DataFrame,
) -> None:
    st.title("Explainable Dropout Risk Detection & Alerts")
    st.info(
        "Policy Note: Risk levels are early-warning decision aids for mentor intervention. The system never automatically declares a student a dropout."
    )

    if analytics_df.empty:
        st.info("No data available.")
        return

    active_df = analytics_df[analytics_df["enrollment_status"] == "Active"]
    filter_level = st.multiselect("Filter Risk Levels", RISK_LEVELS, default=["Critical", "At Risk", "Warning"])
    sub = active_df[active_df["effective_risk_level"].isin(filter_level)] if filter_level else active_df

    st.dataframe(
        sub.sort_values("attendance_pct")[
            [
                "admission_number",
                "full_name",
                "class_label",
                "attendance_pct",
                "consecutive_absences",
                "computed_risk_level",
                "override_risk_level",
                "effective_risk_level",
                "reasons_text",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )

    st.markdown("---")
    st.subheader("Faculty Risk Review & Manual Override")
    stu_opts = {
        f"{r['admission_number']} — {r['full_name']} (Current: {r['effective_risk_level']})": r["student_id"]
        for _, r in active_df.iterrows()
    }
    sel_label = st.selectbox("Select Student USN to Review / Override", list(stu_opts.keys()), key="ov_stu_sel")
    sid = stu_opts[sel_label]
    row = active_df[active_df["student_id"] == sid].iloc[0]

    st.write(f"**System Computed Risk:** `{row['computed_risk_level']}` | **Attendance:** `{row['attendance_pct']:.1f}%`")
    for r in row["reasons"]:
        st.write(f"- {r}")

    with st.form("risk_override_form"):
        ov_options = ["Use System Computed Risk (Clear Override)"] + RISK_LEVELS
        cur_ov = row["override_risk_level"]
        default_idx = ov_options.index(cur_ov) if cur_ov in ov_options else 0
        chosen_ov = st.selectbox("Override Classification", ov_options, index=default_idx)
        ov_reason = st.text_area(
            "Recorded Reason for Override / Review Note *",
            value=row["override_reason"] or "",
            placeholder="e.g., Medical condonation submitted to HOD; family in regular contact.",
        )
        send_alert = st.checkbox("Also send an attendance warning notification to this student's portal")

        if st.form_submit_button("Save Risk Assessment", type="primary"):
            new_ov = None if chosen_ov.startswith("Use System") else chosen_ov
            if new_ov and not ov_reason.strip():
                st.error("A recorded reason is mandatory when overriding a risk classification.")
            else:
                db.save_risk_override(
                    student_id=sid,
                    override_level=new_ov,
                    override_reason=ov_reason,
                    teacher_id=teacher["id"],
                    computed_level=row["computed_risk_level"],
                    attendance_pct=float(row["attendance_pct"]),
                    consecutive_absences=int(row["consecutive_absences"]),
                    reasons=list(row["reasons"]),
                )
                if send_alert:
                    sev = "Critical" if (new_ov or row["computed_risk_level"]) == "Critical" else "Warning"
                    db.create_notification(
                        student_id=sid,
                        title="Attendance Advisory from Mentor",
                        message=f"Your attendance is currently {row['attendance_pct']:.1f}%. Please meet {teacher['full_name']} for support.",
                        severity=sev,
                        teacher_id=teacher["id"],
                    )
                st.success("Risk assessment saved.")
                st.rerun()


def _page_followups(
    teacher: Dict[str, Any],
    analytics_df: pd.DataFrame,
    followups_df: pd.DataFrame,
    teachers_df: pd.DataFrame,
) -> None:
    st.title("Follow-up & Parent Intervention Management")

    tab_queue, tab_add, tab_update = st.tabs(
        ["Prioritized Follow-up Queue", "Log New Intervention", "Update / Complete Follow-up"]
    )

    with tab_queue:
        if followups_df.empty:
            st.info("No follow-ups recorded yet.")
        else:
            status_filter = st.multiselect(
                "Filter Status", ["Overdue", "Pending", "Completed", "Cancelled"], default=["Overdue", "Pending"]
            )
            q_df = followups_df[followups_df["display_status"].isin(status_filter)] if status_filter else followups_df
            q_df = q_df.sort_values(["priority_rank", "followup_date"], ascending=[True, False])
            st.dataframe(
                q_df[
                    [
                        "priority",
                        "display_status",
                        "admission_number",
                        "student_name",
                        "action_type",
                        "followup_date",
                        "next_followup_date",
                        "assigned_teacher_name",
                        "remarks",
                        "outcome",
                    ]
                ],
                use_container_width=True,
                hide_index=True,
            )

    with tab_add:
        if analytics_df.empty:
            st.info("Add students first.")
        else:
            prio_order = {"Critical": 1, "At Risk": 2, "Warning": 3, "Safe": 4}
            sorted_stu = analytics_df.copy()
            sorted_stu["r_rank"] = sorted_stu["effective_risk_level"].map(prio_order).fillna(5)
            sorted_stu = sorted_stu.sort_values(["r_rank", "attendance_pct"])

            stu_opts = {
                f"[{r['effective_risk_level']}] {r['admission_number']} — {r['full_name']} ({r['attendance_pct']:.1f}%)": r["student_id"]
                for _, r in sorted_stu.iterrows()
            }
            tch_opts = {f"{r['full_name']} ({r['employee_id']})": r["id"] for _, r in teachers_df.iterrows()}

            with st.form("create_followup_form"):
                fc1, fc2 = st.columns(2)
                with fc1:
                    sel_stu = st.selectbox("Student (Prioritized by Risk) *", list(stu_opts.keys()))
                    action_type = st.selectbox("Intervention Type *", FOLLOWUP_ACTION_TYPES)
                    priority = st.selectbox("Priority *", FOLLOWUP_PRIORITIES, index=1)
                with fc2:
                    sel_tch = st.selectbox("Assigned Mentor *", list(tch_opts.keys()))
                    fu_date = st.date_input("Follow-up Date", value=date.today())
                    next_date = st.date_input("Next Scheduled Follow-up", value=date.today() + timedelta(days=5))

                remarks = st.text_area("Communication / Counselling Remarks *")
                notify_student = st.checkbox("Display notice in Student Portal & send notification", value=True)

                if st.form_submit_button("Save Follow-up Record", type="primary"):
                    if not remarks.strip():
                        st.error("Remarks are required.")
                    else:
                        sid = stu_opts[sel_stu]
                        db.create_followup(
                            {
                                "student_id": sid,
                                "assigned_teacher_id": tch_opts[sel_tch],
                                "action_type": action_type,
                                "followup_date": fu_date.isoformat(),
                                "next_followup_date": next_date.isoformat(),
                                "priority": priority,
                                "status": "Pending",
                                "remarks": remarks.strip(),
                                "student_visible": notify_student,
                            }
                        )
                        if notify_student:
                            db.create_notification(
                                student_id=sid,
                                title=f"Follow-up Scheduled: {action_type}",
                                message=f"Next review scheduled for {next_date}. Mentor note: {remarks.strip()}",
                                severity="Warning" if priority in ("Critical", "High") else "Info",
                                teacher_id=teacher["id"],
                            )
                        st.success("Follow-up action logged.")
                        st.rerun()

    with tab_update:
        if followups_df.empty:
            st.info("No follow-ups to update.")
        else:
            fu_opts = {
                f"{r['followup_date']} | {r['student_name']} | {r['action_type']} ({r['display_status']})": r["id"]
                for _, r in followups_df.iterrows()
            }
            sel_fu = st.selectbox("Select Follow-up Record", list(fu_opts.keys()), key="fu_upd_sel")
            fu_id = fu_opts[sel_fu]
            cur_fu = followups_df[followups_df["id"] == fu_id].iloc[0]

            with st.form("update_followup_form"):
                new_status = st.selectbox("Status", FOLLOWUP_STATUSES, index=FOLLOWUP_STATUSES.index(cur_fu["status"]))
                outcome = st.text_area("Outcome / Resolution Notes", value=cur_fu.get("outcome") or "")
                new_next = st.date_input(
                    "Reschedule Next Follow-up Date",
                    value=pd.to_datetime(cur_fu["next_followup_date"]).date()
                    if cur_fu.get("next_followup_date")
                    else date.today() + timedelta(days=7),
                )
                if st.form_submit_button("Update Follow-up", type="primary"):
                    db.update_followup(
                        fu_id,
                        {
                            "status": new_status,
                            "outcome": outcome.strip() or None,
                            "next_followup_date": new_next.isoformat(),
                        },
                    )
                    st.success("Follow-up updated.")
                    st.rerun()


def _page_excel(
    teacher: Dict[str, Any],
    settings: Dict[str, Any],
    students_df: pd.DataFrame,
    holidays_df: pd.DataFrame,
    analytics_df: pd.DataFrame,
    attendance_df: pd.DataFrame,
) -> None:
    st.title("VTU Dataset Cleaner, Excel Import & Data Export")

    tab_vtu, tab_daily, tab_export = st.tabs(
        ["VTU Cohort Dataset Cleaner & Importer", "Daily Attendance Excel Import", "Export Reports"]
    )

    with tab_vtu:
        st.subheader("Upload Your VTU / Student Dataset (.csv or .xlsx)")
        st.caption(
            "Automatically cleans dirty placeholders ('?', '-', 'Not Available', '%'), removes duplicate USNs, imputes missing Working/Present/Absent counts, classifies risk, and lets you import into Supabase."
        )
        vtu_file = st.file_uploader("Upload VTU Cohort CSV or Excel", type=["csv", "xlsx"], key="vtu_cohort_up")
        if vtu_file is not None:
            try:
                clean_df, audit = xl.clean_and_analyze_vtu_dataset(vtu_file, settings)
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Clean Unique USNs", str(audit["clean_rows"]))
                m2.metric("Duplicates Removed", str(audit["duplicates_removed"]))
                m3.metric("Dirty Tokens Fixed", str(audit["dirty_tokens_cleaned"]))
                m4.metric("Missing Fields Imputed", str(audit["fields_imputed"]))

                c_a, c_b = st.columns(2)
                with c_a:
                    br_risk = clean_df.groupby(["Branch", "Risk_Level"], as_index=False).size()
                    fig_b = px.bar(
                        br_risk,
                        x="Branch",
                        y="size",
                        color="Risk_Level",
                        color_discrete_map=RISK_COLORS,
                        barmode="group",
                        title="Branch-wise Dropout Risk Breakdown",
                        template="plotly_white",
                    )
                    st.plotly_chart(fig_b, use_container_width=True)
                with c_b:
                    fig_s = px.pie(
                        clean_df,
                        names="Risk_Level",
                        color="Risk_Level",
                        color_discrete_map=RISK_COLORS,
                        hole=0.45,
                        title="Cohort Risk Distribution",
                        template="plotly_white",
                    )
                    st.plotly_chart(fig_s, use_container_width=True)

                st.dataframe(clean_df.head(50), use_container_width=True, hide_index=True)

                d1, d2 = st.columns(2)
                with d1:
                    st.download_button(
                        "Download Cleaned & Labeled Dataset (.xlsx)",
                        data=xl.export_dataframe_to_excel(clean_df, "Cleaned_VTU_Data"),
                        file_name=f"cleaned_vtu_cohort_{date.today()}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        use_container_width=True,
                    )
                with d2:
                    st.download_button(
                        "Download Cleaned & Labeled Dataset (.csv)",
                        data=clean_df.to_csv(index=False).encode("utf-8"),
                        file_name=f"cleaned_vtu_cohort_{date.today()}.csv",
                        mime="text/csv",
                        use_container_width=True,
                    )

                st.markdown("---")
                st.subheader("Sync Selected Cohort Batch to Cloud Database")
                branches = ["All Branches"] + sorted(clean_df["Branch"].unique().tolist())
                sel_br = st.selectbox("Filter Branch to Import", branches, key="imp_br")
                batch_limit = st.slider("Number of USNs to Sync into Supabase", min_value=10, max_value=min(500, len(clean_df)), value=min(50, len(clean_df)))

                imp_df = clean_df if sel_br == "All Branches" else clean_df[clean_df["Branch"] == sel_br]
                imp_df = imp_df.head(batch_limit)

                if st.button(f"Import {len(imp_df)} VTU Student(s) into Database", type="primary"):
                    class_pairs = [
                        (str(r["Branch"]), f"Sem {int(r['Semester'])}", str(r["Academic_Year"]))
                        for _, r in imp_df.iterrows()
                    ]
                    cls_map = db.ensure_vtu_classes(class_pairs)
                    records = []
                    for _, r in imp_df.iterrows():
                        usn = str(r["USN"])
                        sem_int = int(r["Semester"])
                        cid = cls_map[(str(r["Branch"]), f"Sem {sem_int}")]
                        records.append(
                            {
                                "admission_number": usn,
                                "full_name": f"Student {usn[-3:]}",
                                "class_id": cid,
                                "branch": str(r["Branch"]),
                                "semester": sem_int,
                                "academic_year": str(r["Academic_Year"]),
                                "guardian_name": f"Guardian ({usn})",
                                "guardian_phone": "+91-9000000000",
                                "enrollment_status": "Active",
                                "vtu_total_days": int(r["Total_Working_Days"]),
                                "vtu_present_days": int(r["Present_Days"]),
                                "vtu_absent_days": int(r["Absent_Days"]),
                                "vtu_consec_absences": int(r["Consecutive_Absence_Days"]),
                                "vtu_prev_month_pct": None if pd.isna(r["Previous_Month_Attendance_Percentage"]) else float(r["Previous_Month_Attendance_Percentage"]),
                                "ia_average": None if pd.isna(r["Internal_Assessment_Average"]) else float(r["Internal_Assessment_Average"]),
                                "assignment_completion": None if pd.isna(r["Assignment_Completion_Percentage"]) else float(r["Assignment_Completion_Percentage"]),
                                "reported_absence_reason": str(r["Reported_Absence_Reason"]),
                            }
                        )
                    saved_cnt = db.bulk_upsert_vtu_students(records)
                    st.success(f"Synced {saved_cnt} VTU student records into Supabase!")
                    st.rerun()
            except Exception as exc:
                st.error(f"Could not process dataset: {exc}")

    with tab_daily:
        st.subheader("Import Daily Attendance Sheet (.xlsx)")
        st.download_button(
            "Download Daily Attendance Template",
            data=xl.generate_attendance_template(),
            file_name="vtu_daily_attendance_template.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        uploaded = st.file_uploader("Upload Filled Daily Attendance Excel", type=["xlsx"], key="daily_xl_up")
        if uploaded is not None:
            valid_rows, err_df = xl.validate_attendance_excel(uploaded, students_df, holidays_df)
            if not err_df.empty:
                st.error(f"Validation detected {len(err_df)} error(s):")
                st.dataframe(err_df, use_container_width=True, hide_index=True)

            if valid_rows:
                st.success(f"{len(valid_rows)} valid row(s) ready to import.")
                st.dataframe(pd.DataFrame(valid_rows).head(15), use_container_width=True, hide_index=True)
                if err_df.empty and st.button("Commit Daily Attendance Import", type="primary"):
                    count = db.upsert_attendance_records(valid_rows, teacher["id"])
                    st.success(f"Successfully imported {count} daily attendance records.")
                    st.rerun()

    with tab_export:
        st.subheader("Export Cloud Database Reports")
        if analytics_df.empty:
            st.info("No data available to export.")
        else:
            export_cols = [
                "admission_number",
                "full_name",
                "class_label",
                "guardian_name",
                "guardian_phone",
                "total_working_days",
                "present_days",
                "absent_days",
                "late_days",
                "attendance_pct",
                "consecutive_absences",
                "effective_risk_level",
                "reasons_text",
            ]
            exp_df = analytics_df[export_cols]
            st.download_button(
                "Download VTU Risk Summary (Excel .xlsx)",
                data=xl.export_dataframe_to_excel(exp_df, "Risk_Summary"),
                file_name=f"vtu_risk_summary_{date.today()}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
            st.download_button(
                "Download VTU Risk Summary (CSV)",
                data=exp_df.to_csv(index=False).encode("utf-8"),
                file_name=f"vtu_risk_summary_{date.today()}.csv",
                mime="text/csv",
                use_container_width=True,
            )


def _page_reports_audit(
    settings: Dict[str, Any],
    classes_df: pd.DataFrame,
    analytics_df: pd.DataFrame,
    attendance_df: pd.DataFrame,
    holidays_df: pd.DataFrame,
    followups_df: pd.DataFrame,
) -> None:
    st.title("PDF Reports & Attendance Audit History")

    if analytics_df.empty:
        st.info("No student records available for report generation.")
        return

    working_att = att_mod.filter_working_attendance(attendance_df, holidays_df)

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Individual Student PDF Report")
        stu_opts = {
            f"{r['admission_number']} — {r['full_name']} ({r['class_label']})": r["student_id"]
            for _, r in analytics_df.iterrows()
        }
        sel_stu = st.selectbox("Select Student USN", list(stu_opts.keys()), key="pdf_stu_sel")
        sid = stu_opts[sel_stu]
        s_row = analytics_df[analytics_df["student_id"] == sid].iloc[0].to_dict()
        stu_att = working_att[working_att["student_id"] == sid] if not working_att.empty else pd.DataFrame()
        monthly_df = att_mod.build_monthly_summary(stu_att, settings)
        stu_fu = followups_df[followups_df["student_id"] == sid] if not followups_df.empty else pd.DataFrame()

        pdf_bytes = pdf.generate_student_pdf_report(s_row, monthly_df, stu_fu, settings)
        st.download_button(
            "Download Individual Student PDF",
            data=pdf_bytes,
            file_name=f"vtu_report_{s_row['admission_number']}.pdf",
            mime="application/pdf",
            type="primary",
            use_container_width=True,
        )

    with c2:
        st.subheader("Branch / Semester Summary PDF")
        cls_opts = ["All Branches/Sem"] + (classes_df["class_label"].tolist() if not classes_df.empty else [])
        sel_cls = st.selectbox("Select Scope", cls_opts, key="pdf_cls_sel")
        sub_df = analytics_df if sel_cls == "All Branches/Sem" else analytics_df[analytics_df["class_label"] == sel_cls]

        cls_pdf = pdf.generate_class_pdf_report(sel_cls, sub_df, settings)
        st.download_button(
            "Download Branch Summary PDF",
            data=cls_pdf,
            file_name=f"branch_summary_{sel_cls.replace(' ', '_')}.pdf",
            mime="application/pdf",
            type="primary",
            use_container_width=True,
        )

    st.markdown("---")
    st.subheader("Full Attendance Change Audit Trail")
    audit_df = db.fetch_attendance_audit_log(limit=100)
    if audit_df.empty:
        st.info("No daily audit entries recorded yet.")
    else:
        st.dataframe(
            audit_df[
                [
                    "changed_at",
                    "admission_number",
                    "student_name",
                    "attendance_date",
                    "action_type",
                    "old_status",
                    "new_status",
                    "changed_by_name",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )


def _page_settings(
    teacher: Dict[str, Any],
    settings: Dict[str, Any],
    classes_df: pd.DataFrame,
    holidays_df: pd.DataFrame,
) -> None:
    st.title("Branches, Semesters & Threshold Configuration")

    tab_thresh, tab_cls = st.tabs(["Risk & Eligibility Thresholds", "Manage Branches & Semesters"])

    with tab_thresh:
        with st.form("academic_settings_form"):
            sc1, sc2 = st.columns(2)
            with sc1:
                school_name = st.text_input("Institution Name", value=settings["school_name"])
                acad_year = st.text_input("Academic Year", value=settings["academic_year"])
                elig_thr = st.number_input("VTU Eligibility Threshold (%)", min_value=50.0, max_value=95.0, value=float(settings["eligibility_threshold"]), step=1.0)
                warn_thr = st.number_input("Warning Threshold (%)", min_value=50.0, max_value=98.0, value=float(settings["warning_threshold"]), step=1.0)
                crit_thr = st.number_input("Critical Threshold (%)", min_value=20.0, max_value=80.0, value=float(settings["critical_threshold"]), step=1.0)
            with sc2:
                warn_con = st.number_input("At-Risk Consecutive Absences", min_value=1, max_value=15, value=int(settings["warning_consecutive_absences"]))
                crit_con = st.number_input("Critical Consecutive Absences", min_value=2, max_value=30, value=int(settings["critical_consecutive_absences"]))
                rep_abs = st.number_input("Repeated Absence Alert Count", min_value=2, max_value=40, value=int(settings["repeated_absence_threshold"]))
                drop_thr = st.number_input("Monthly Decline Alert Drop (%)", min_value=3.0, max_value=40.0, value=float(settings["declining_drop_threshold"]), step=1.0)
                late_pres = st.checkbox("Count 'Late' as 'Present' in Attendance %", value=bool(settings["late_counts_as_present"]))

            if st.form_submit_button("Save Settings", type="primary"):
                if "id" in settings:
                    db.update_academic_settings(
                        settings["id"],
                        {
                            "school_name": school_name.strip(),
                            "academic_year": acad_year.strip(),
                            "eligibility_threshold": elig_thr,
                            "warning_threshold": warn_thr,
                            "critical_threshold": crit_thr,
                            "warning_consecutive_absences": int(warn_con),
                            "critical_consecutive_absences": int(crit_con),
                            "repeated_absence_threshold": int(rep_abs),
                            "declining_drop_threshold": drop_thr,
                            "late_counts_as_present": late_pres,
                        },
                    )
                    st.success("Academic settings saved.")
                    st.rerun()

    with tab_cls:
        with st.form("add_class_form"):
            cc1, cc2, cc3 = st.columns(3)
            with cc1:
                g_name = st.text_input("Branch *", placeholder="e.g., AIML")
            with cc2:
                sec = st.text_input("Semester *", placeholder="e.g., Sem 4")
            with cc3:
                room = st.text_input("Room / Block", placeholder="e.g., Block B - 204")
            if st.form_submit_button("Add Branch & Semester", type="primary"):
                if not g_name.strip() or not sec.strip():
                    st.error("Branch and Semester are required.")
                else:
                    try:
                        db.create_class(g_name.upper(), sec, settings["academic_year"], room)
                        st.success(f"Added {g_name.upper()} - {sec}")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Could not create class: {exc}")

        if not classes_df.empty:
            st.dataframe(classes_df[["grade_name", "section", "academic_year", "room_number"]], use_container_width=True, hide_index=True)
''',

"app.py": r'''import streamlit as st

from config.settings import SUPABASE_ANON_KEY, SUPABASE_URL
from modules.auth import login_with_role, logout, require_role
from modules.student_dashboard import render_student_portal
from modules.teacher_dashboard import render_teacher_portal

st.set_page_config(
    page_title="EduGuard VTU | Student Attendance & Dropout Prevention",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 1.4rem;
            padding-bottom: 2.5rem;
            max-width: 1220px;
        }
        .vtu-hero {
            background: linear-gradient(125deg, #0F172A 0%, #1E3A8A 55%, #2563EB 100%);
            color: #FFFFFF;
            padding: 2.2rem 2.4rem;
            border-radius: 18px;
            margin-bottom: 1.5rem;
            box-shadow: 0 14px 30px rgba(15, 23, 42, 0.16);
        }
        .vtu-badges {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin-bottom: 0.9rem;
        }
        .vtu-badge {
            background: rgba(255, 255, 255, 0.14);
            border: 1px solid rgba(255, 255, 255, 0.24);
            color: #F8FAFC;
            font-size: 0.76rem;
            font-weight: 700;
            padding: 4px 11px;
            border-radius: 999px;
            letter-spacing: 0.03em;
        }
        .vtu-hero-title {
            font-size: 2.05rem;
            font-weight: 800;
            line-height: 1.2;
            margin: 0;
        }
        .vtu-hero-sub {
            font-size: 1.02rem;
            color: #E2E8F0;
            margin-top: 0.5rem;
            max-width: 780px;
        }
        .feature-pill {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            padding: 0.95rem 1rem;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
            height: 100%;
        }
        .feature-pill-title {
            font-size: 0.92rem;
            font-weight: 700;
            color: #0F172A;
            margin-bottom: 0.25rem;
        }
        .feature-pill-desc {
            font-size: 0.8rem;
            color: #475569;
            line-height: 1.35;
        }
        .kpi-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            padding: 1rem 1.1rem;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
            margin-bottom: 0.75rem;
        }
        .kpi-title {
            font-size: 0.78rem;
            font-weight: 700;
            text-transform: uppercase;
            color: #64748B;
            letter-spacing: 0.04em;
        }
        .kpi-value {
            font-size: 1.85rem;
            font-weight: 800;
            color: #0F172A;
            margin: 0.25rem 0;
        }
        .kpi-sub {
            font-size: 0.8rem;
            color: #475569;
        }
        .sidebar-user-card {
            background: #F1F5F9;
            border-left: 4px solid #1E40AF;
            padding: 0.85rem 0.9rem;
            border-radius: 8px;
            margin-bottom: 1rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_home_header() -> None:
    st.markdown(
        """
        <div class="vtu-hero">
            <div class="vtu-badges">
                <span class="vtu-badge">VTU 75% ATTENDANCE MANDATE</span>
                <span class="vtu-badge">ROW-LEVEL SECURITY (RLS)</span>
                <span class="vtu-badge">EXPLAINABLE EARLY WARNING</span>
            </div>
            <div class="vtu-hero-title">🎓 EduGuard — Student Attendance & Dropout Prevention Portal</div>
            <div class="vtu-hero-sub">
                Real-time attendance monitoring, USN cohort analytics, explainable dropout-risk alerts, and parent follow-up tracking for faculty mentors and students.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_role_selector() -> None:
    st.markdown("### Select Your Portal to Sign In")
    st.caption("Choose whether you are signing in as a **Faculty Mentor / Teacher** or as a **VTU Student**.")

    col_t, col_s = st.columns(2, gap="large")

    with col_t:
        with st.container(border=True):
            st.markdown("#### 👩‍🏫 Teacher / Faculty Mentor Portal")
            st.write(
                "Manage VTU USNs, mark daily class attendance, clean & import cohort CSV/Excel datasets, inspect dropout-risk alerts, schedule parent follow-ups, and generate PDF reports."
            )
            st.markdown(
                "- Bulk daily attendance & audit trail\n"
                "- Rule-based Risk Engine (`Safe` to `Critical`)\n"
                "- Parent follow-ups & downloadable PDFs"
            )
            if st.button("Continue as Teacher →", type="primary", use_container_width=True, key="choose_teacher"):
                st.session_state["selected_portal"] = "teacher"
                st.rerun()

    with col_s:
        with st.container(border=True):
            st.markdown("#### 🎓 Student Self-Service Portal")
            st.write(
                "Monitor your personal VTU attendance percentage, check 75% exam eligibility, calculate recovery classes needed, and view mentor follow-up notices in read-only mode."
            )
            st.markdown(
                "- Real-time personal attendance & IA metrics\n"
                "- 75% eligibility & recovery class calculator\n"
                "- Strictly isolated read-only USN access"
            )
            if st.button("Continue as Student →", type="primary", use_container_width=True, key="choose_student"):
                st.session_state["selected_portal"] = "student"
                st.rerun()


def _render_selected_login(role_choice: str) -> None:
    is_teacher = role_choice == "teacher"
    title = "👩‍🏫 Teacher / Faculty Mentor Login" if is_teacher else "🎓 VTU Student Portal Login"
    placeholder = "teacher@demo-school" if is_teacher else "aarav@demo-school"
    demo_hint = (
        "**Demo Faculty:** `teacher@demo-school` | Password: `admin123`"
        if is_teacher
        else "**Demo Students:** `aarav@demo-school` (Eligible 93.8%) or `diya@demo-school` (Critical 57.6%) | Password: `admin123`"
    )

    _, center_col, _ = st.columns([1, 1.5, 1])
    with center_col:
        if st.button("← Switch Role (Teacher / Student)", key="switch_role_btn"):
            st.session_state["selected_portal"] = None
            st.rerun()

        with st.container(border=True):
            st.subheader(title)
            st.caption("Enter your institutional login ID (short IDs like `aarav@demo-school` or `aarav` are supported).")
            with st.form(f"{role_choice}_login_form"):
                email_in = st.text_input("Login ID / Email", placeholder=placeholder)
                pass_in = st.text_input("Password", type="password", placeholder="Enter password")
                submitted = st.form_submit_button(
                    f"Sign In to {'Teacher' if is_teacher else 'Student'} Portal",
                    type="primary",
                    use_container_width=True,
                )
                if submitted:
                    ok, msg = login_with_role(email_in, pass_in, role_choice)
                    if ok:
                        st.rerun()
                    else:
                        st.error(msg)

            st.info(demo_hint)


def _render_login_page() -> None:
    _render_home_header()

    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        st.error(
            "Supabase credentials are missing. Set SUPABASE_URL and SUPABASE_ANON_KEY in .streamlit/secrets.toml or Streamlit Cloud Secrets."
        )
        st.stop()

    f1, f2, f3, f4 = st.columns(4)
    pillars = [
        ("📊 Live VTU Analytics", "Track working days, attendance %, and branch comparisons dynamically."),
        ("🚨 Explainable Risk", "Transparent rules detect consecutive absences, IA drops, and 75% risk."),
        ("📞 Mentor Follow-ups", "Log parent calls, counselling sessions, and overdue intervention queues."),
        ("🔒 Database RLS", "Supabase Auth + PostgreSQL Row Level Security isolate every student USN."),
    ]
    for col, (t, d) in zip((f1, f2, f3, f4), pillars):
        with col:
            st.markdown(
                f'<div class="feature-pill"><div class="feature-pill-title">{t}</div><div class="feature-pill-desc">{d}</div></div>',
                unsafe_allow_html=True,
            )

    st.markdown("<div style='height: 1rem;'></div>", unsafe_allow_html=True)

    selected = st.session_state.get("selected_portal")
    if selected in ("teacher", "student"):
        _render_selected_login(selected)
    else:
        _render_role_selector()


def main() -> None:
    _inject_custom_css()

    if not st.session_state.get("authenticated"):
        _render_login_page()
        return

    role = st.session_state.get("role")
    profile = require_role(role) if role in ("teacher", "student") else None

    if not profile:
        logout()
        st.rerun()
        return

    with st.sidebar:
        st.markdown("### 🎓 EduGuard VTU")
        if st.button("Sign Out", type="secondary", use_container_width=True):
            logout()
            st.rerun()
        st.markdown("---")

    if role == "teacher":
        render_teacher_portal(profile)
    elif role == "student":
        render_student_portal(profile)


if __name__ == "__main__":
    main()
''',
}

for path, content in FILES.items():
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"Updated {path}")

print("\nAll VTU upgrade files written successfully!")