from datetime import date, timedelta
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
            <div style="font-size:0.68rem;text-transform:uppercase;color:#93C5FD;font-weight:700;letter-spacing:0.06em;">Faculty Mentor</div>
            <div style="font-size:1.02rem;font-weight:700;color:#FFFFFF;margin-top:3px;">{teacher['full_name']}</div>
            <div style="font-size:0.78rem;color:#CBD5E1;margin-top:2px;">ID: <b>{teacher['employee_id']}</b></div>
            <div style="font-size:0.76rem;color:#94A3B8;">{teacher.get('department') or 'Faculty'}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    nav = st.sidebar.radio(
        "ERP Modules",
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

    if st.sidebar.button("Refresh Live Data", use_container_width=True):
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
    st.markdown(
        f"""
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">Faculty Mentor Command Center</div>
                <div class="dash-topbar-sub">{settings['school_name']}</div>
            </div>
            <div class="dash-pill-row">
                <span class="dash-pill">AY {settings['academic_year']}</span>
                <span class="dash-pill dash-pill-green">VTU Mandate: {settings['eligibility_threshold']:.0f}%</span>
                <span class="dash-pill">{date.today().strftime('%d %b %Y')}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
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
        _render_kpi_card("Enrolled USNs", str(total_students), "Active cohort", "#1D4ED8")
    with c2:
        _render_kpi_card("Avg Attendance", f"{avg_att:.1f}%", f"Target: {settings['eligibility_threshold']:.0f}%", "#0284C7")
    with c3:
        _render_kpi_card("Eligible >= 75%", str(meeting_cnt), "Exam eligible", "#16A34A")
    with c4:
        _render_kpi_card("Not Eligible", str(below_cnt), "Below 75% threshold", "#EA580C")
    with c5:
        _render_kpi_card("Risk Alerts", f"{crit_cnt} / {risk_cnt} / {warn_cnt}", "Crit / Risk / Warn", "#DC2626")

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

    working_att = att_mod.filter_working_attendance(attendance_df, holidays_df)

    col_left, col_right = st.columns([1.85, 1])
    with col_left:
        with st.container(border=True):
            st.subheader("Attendance Trend (Daily / Weekly / Monthly)")
            granularity = st.radio(
                "Granularity", ["Daily", "Weekly", "Monthly"], horizontal=True, key="dash_granularity", label_visibility="collapsed"
            )
            daily_df = att_mod.build_daily_trend(working_att, settings)
            if daily_df.empty:
                st.info("Daily trend charts populate as daily class sessions are marked (cohort baseline active).")
            else:
                if granularity == "Daily":
                    fig = px.line(daily_df, x="Date", y="Attendance %", markers=True, template="plotly_white", color_discrete_sequence=["#2563EB"])
                elif granularity == "Weekly":
                    wk = daily_df.copy()
                    wk["Week"] = pd.to_datetime(wk["Date"]).dt.to_period("W").apply(lambda p: p.start_time.date())
                    wk_agg = wk.groupby("Week", as_index=False).agg({"Attendance %": "mean"})
                    fig = px.line(wk_agg, x="Week", y="Attendance %", markers=True, template="plotly_white", color_discrete_sequence=["#2563EB"])
                else:
                    mo = daily_df.copy()
                    mo["Month"] = pd.to_datetime(mo["Date"]).dt.to_period("M").astype(str)
                    mo_agg = mo.groupby("Month", as_index=False).agg({"Attendance %": "mean"})
                    fig = px.bar(mo_agg, x="Month", y="Attendance %", template="plotly_white", text_auto=".1f", color_discrete_sequence=["#2563EB"])

                fig.add_hline(
                    y=settings["eligibility_threshold"],
                    line_dash="dash",
                    line_color="#DC2626",
                    annotation_text=f"Eligibility ({settings['eligibility_threshold']:.0f}%)",
                )
                fig.update_yaxes(range=[0, 105])
                fig.update_layout(height=310, margin=dict(l=10, r=10, t=20, b=10))
                st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

    with col_right:
        with st.container(border=True):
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
                hole=0.52,
                color="Risk Level",
                color_discrete_map=RISK_COLORS,
                template="plotly_white",
            )
            fig_pie.update_layout(height=345, margin=dict(l=10, r=10, t=20, b=10))
            st.plotly_chart(fig_pie, use_container_width=True, config={"displayModeBar": False})

    c_left, c_right = st.columns(2)
    with c_left:
        with st.container(border=True):
            st.subheader("Branch / Semester Comparison")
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
            fig_cls.update_layout(height=300, coloraxis_showscale=False, margin=dict(l=10, r=10, t=15, b=10))
            st.plotly_chart(fig_cls, use_container_width=True, config={"displayModeBar": False})

    with c_right:
        with st.container(border=True):
            st.subheader("Attendance Distribution")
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
            fig_hist.update_layout(height=300, margin=dict(l=10, r=10, t=15, b=10))
            st.plotly_chart(fig_hist, use_container_width=True, config={"displayModeBar": False})

    w1, w2, w3 = st.columns(3)
    with w1:
        with st.container(border=True):
            st.subheader("Consecutive Absences")
            consec_df = active_df[active_df["consecutive_absences"] >= settings["warning_consecutive_absences"]].sort_values(
                "consecutive_absences", ascending=False
            )
            if consec_df.empty:
                st.success("No extended consecutive absences.")
            else:
                st.dataframe(
                    consec_df[["admission_number", "full_name", "consecutive_absences"]],
                    use_container_width=True,
                    hide_index=True,
                )

    with w2:
        with st.container(border=True):
            st.subheader("Declining Attendance")
            dec_df = active_df[active_df["declining_trend"]].sort_values("monthly_drop_pct", ascending=False)
            if dec_df.empty:
                st.success("No sharp monthly drops detected.")
            else:
                st.dataframe(
                    dec_df[["admission_number", "full_name", "attendance_pct", "monthly_drop_pct"]],
                    use_container_width=True,
                    hide_index=True,
                )

    with w3:
        with st.container(border=True):
            st.subheader("Follow-up Queue")
            open_fu = pd.concat([overdue_fu, pending_fu], ignore_index=True) if (not overdue_fu.empty or not pending_fu.empty) else pd.DataFrame()
            if open_fu.empty:
                st.success("All follow-up actions completed.")
            else:
                st.dataframe(
                    open_fu[["student_name", "display_status", "next_followup_date"]].head(8),
                    use_container_width=True,
                    hide_index=True,
                )

    with st.container(border=True):
        st.subheader("VTU Student Directory & Risk Matrix")
        f1, f2, f3 = st.columns([2, 1, 1])
        with f1:
            search_q = st.text_input("Search by Name or VTU USN", key="ov_search", placeholder="e.g., 1ZZ23CV001 or Aarav")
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
        st.dataframe(
            filtered[display_cols],
            use_container_width=True,
            hide_index=True,
            column_config={
                "admission_number": "VTU USN",
                "full_name": "Student Name",
                "class_label": "Branch / Sem",
                "total_working_days": "Work Days",
                "present_days": "Present",
                "absent_days": "Absent",
                "attendance_pct": st.column_config.ProgressColumn("Attendance %", format="%.1f%%", min_value=0, max_value=100),
                "consecutive_absences": "Streak",
                "effective_risk_level": "Risk Level",
                "reasons_text": "Risk Explanation",
            },
        )

    with st.container(border=True):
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
    st.markdown(
        """
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">Daily &amp; Bulk Attendance Management</div>
                <div class="dash-topbar-sub">Mark class attendance, edit entries with validation, and manage holidays</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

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
        with st.container(border=True):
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
        with st.container(border=True):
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
        with st.container(border=True):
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
    st.markdown(
        """
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">VTU Student Profile Management</div>
                <div class="dash-topbar-sub">Add, search, update, and inspect individual student USN profiles</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_dir, tab_add, tab_edit = st.tabs(["Directory & Profile View", "Add New Student (USN)", "Edit / Delete Student"])
    class_map = {r["class_label"]: r["id"] for _, r in classes_df.iterrows()} if not classes_df.empty else {}

    with tab_dir:
        if analytics_df.empty:
            st.info("No students found.")
        else:
            with st.container(border=True):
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
                    column_config={
                        "admission_number": "VTU USN",
                        "full_name": "Student Name",
                        "class_label": "Branch / Sem",
                        "attendance_pct": st.column_config.ProgressColumn("Attendance %", format="%.1f%%", min_value=0, max_value=100),
                    },
                )

            with st.container(border=True):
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
            with st.container(border=True):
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
            with st.container(border=True):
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
    st.markdown(
        """
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">Explainable Dropout Risk Detection</div>
                <div class="dash-topbar-sub">Rule-based early warnings with transparent reasoning and mentor overrides</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.info(
        "Policy Note: Risk levels are early-warning decision aids for mentor intervention. The system never automatically declares a student a dropout."
    )

    if analytics_df.empty:
        st.info("No data available.")
        return

    active_df = analytics_df[analytics_df["enrollment_status"] == "Active"]
    with st.container(border=True):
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
            column_config={
                "attendance_pct": st.column_config.ProgressColumn("Attendance %", format="%.1f%%", min_value=0, max_value=100),
            },
        )

    with st.container(border=True):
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
    st.markdown(
        """
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">Follow-up &amp; Parent Intervention CRM</div>
                <div class="dash-topbar-sub">Track guardian calls, counselling sessions, and overdue follow-ups</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_queue, tab_add, tab_update = st.tabs(
        ["Prioritized Follow-up Queue", "Log New Intervention", "Update / Complete Follow-up"]
    )

    with tab_queue:
        with st.container(border=True):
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
        with st.container(border=True):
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
        with st.container(border=True):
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
    st.markdown(
        """
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">VTU Dataset Cleaner, Excel Import &amp; Exports</div>
                <div class="dash-topbar-sub">Clean messy cohort CSV/Excel files, analyze branch risk, and sync to cloud</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_vtu, tab_daily, tab_export = st.tabs(
        ["VTU Cohort Dataset Cleaner & Importer", "Daily Attendance Excel Import", "Export Reports"]
    )

    with tab_vtu:
        with st.container(border=True):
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
                        st.plotly_chart(fig_b, use_container_width=True, config={"displayModeBar": False})
                    with c_b:
                        fig_s = px.pie(
                            clean_df,
                            names="Risk_Level",
                            color="Risk_Level",
                            color_discrete_map=RISK_COLORS,
                            hole=0.5,
                            title="Cohort Risk Distribution",
                            template="plotly_white",
                        )
                        st.plotly_chart(fig_s, use_container_width=True, config={"displayModeBar": False})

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
        with st.container(border=True):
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
        with st.container(border=True):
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
    st.markdown(
        """
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">PDF Reports &amp; Attendance Audit History</div>
                <div class="dash-topbar-sub">Printable student &amp; branch reports plus immutable attendance logs</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if analytics_df.empty:
        st.info("No student records available for report generation.")
        return

    working_att = att_mod.filter_working_attendance(attendance_df, holidays_df)

    c1, c2 = st.columns(2)
    with c1:
        with st.container(border=True):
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
        with st.container(border=True):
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

    with st.container(border=True):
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
    st.markdown(
        """
        <div class="dash-topbar">
            <div>
                <div class="dash-topbar-title">Branches, Semesters &amp; Threshold Settings</div>
                <div class="dash-topbar-sub">Configure VTU eligibility limits, alert rules, and academic sections</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_thresh, tab_cls = st.tabs(["Risk & Eligibility Thresholds", "Manage Branches & Semesters"])

    with tab_thresh:
        with st.container(border=True):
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
        with st.container(border=True):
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
