from typing import Any, Dict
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
