import streamlit as st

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
