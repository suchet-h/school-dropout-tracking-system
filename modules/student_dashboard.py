from datetime import date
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
            <div style="font-size:0.68rem;text-transform:uppercase;color:#93C5FD;font-weight:700;letter-spacing:0.06em;">Student Account</div>
            <div style="font-size:1.02rem;font-weight:700;color:#FFFFFF;margin-top:3px;">{student_profile['full_name']}</div>
            <div style="font-size:0.78rem;color:#CBD5E1;margin-top:2px;">USN: <b>{student_profile['admission_number']}</b></div>
            <div style="font-size:0.76rem;color:#94A3B8;">{class_label}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    nav = st.sidebar.radio(
        "Student Menu",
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
    threshold = settings["eligibility_threshold"]
    pct = metrics["attendance_pct"]
    elig_pill = "ELIGIBLE (>= 75%)" if metrics["eligible"] else "BELOW 75% MANDATE"
    pill_extra = "dash-pill-green" if metrics["eligible"] else ""

    st.markdown(
        f"""
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">Welcome back, {student_profile['full_name']}</div>
                <div class="dash-topbar-sub">{settings['school_name']} &bull; USN: <b>{student_profile['admission_number']}</b> &bull; {class_label}</div>
            </div>
            <div class="dash-pill-row">
                <span class="dash-pill {pill_extra}">{elig_pill}</span>
                <span class="dash-pill">{date.today().strftime('%d %b %Y')}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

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

    col_l, col_r = st.columns([2, 1])
    with col_l:
        with st.container(border=True):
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
                    color_discrete_sequence=["#2563EB"],
                )
                fig.add_hline(y=threshold, line_dash="dash", line_color="#DC2626", annotation_text=f"Target {threshold:.0f}%")
                fig.update_yaxes(range=[0, 105])
                fig.update_layout(height=300, margin=dict(l=10, r=10, t=20, b=10))
                st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

    with col_r:
        with st.container(border=True):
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
                hole=0.52,
                color="Status",
                color_discrete_map={"Present": "#16A34A", "Absent": "#DC2626", "Late": "#D97706"},
                template="plotly_white",
            )
            fig_p.update_layout(height=300, margin=dict(l=10, r=10, t=20, b=10))
            st.plotly_chart(fig_p, use_container_width=True, config={"displayModeBar": False})

    with st.container(border=True):
        st.subheader("Attendance & Eligibility Assessment Factors")
        for r in reasons:
            st.write(f"- {r}")

    if not notifications_df.empty:
        unread = notifications_df[~notifications_df["is_read"]]
        if not unread.empty:
            st.info(f"You have **{len(unread)} unread mentor notification(s)**. Open 'Teacher Follow-ups & Notices' to review.")


def _student_history(settings: Dict[str, Any], working_att: pd.DataFrame) -> None:
    st.markdown(
        """
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">Monthly &amp; Daily Attendance History</div>
                <div class="dash-topbar-sub">Read-only verified attendance ledger</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if working_att.empty:
        st.info("No daily attendance entries logged yet (only semester baseline summary is active).")
        return

    with st.container(border=True):
        st.subheader("Monthly Summary")
        monthly_df = att_mod.build_monthly_summary(working_att, settings)
        st.dataframe(
            monthly_df,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Attendance %": st.column_config.ProgressColumn("Attendance %", format="%.1f%%", min_value=0, max_value=100),
            },
        )

    with st.container(border=True):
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
    st.markdown(
        """
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">Mentor Follow-ups &amp; Notices</div>
                <div class="dash-topbar-sub">Direct advisories and scheduled counselling actions from faculty</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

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

    st.subheader("Scheduled Follow-up & Counselling Notices")
    if followups_df.empty:
        st.info("No follow-up meetings or notices recorded for your USN.")
    else:
        with st.container(border=True):
            st.dataframe(
                followups_df[
                    ["followup_date", "action_type", "status", "next_followup_date", "assigned_teacher_name", "remarks"]
                ],
                use_container_width=True,
                hide_index=True,
            )
