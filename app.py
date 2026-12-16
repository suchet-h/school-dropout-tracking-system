import streamlit as st

from config.settings import APP_SUBTITLE, APP_TITLE, SUPABASE_ANON_KEY, SUPABASE_URL
from modules.auth import login_with_role, logout, require_role
from modules.student_dashboard import render_student_portal
from modules.teacher_dashboard import render_teacher_portal

st.set_page_config(
    page_title="EduGuard | School Dropout Tracking System",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2rem;
        }
        .hero-header {
            background: linear-gradient(135deg, #1E3A8A 0%, #2563EB 100%);
            color: white;
            padding: 1.8rem 2rem;
            border-radius: 14px;
            margin-bottom: 1.5rem;
            box-shadow: 0 8px 20px rgba(30, 58, 138, 0.15);
        }
        .hero-title {
            font-size: 1.75rem;
            font-weight: 800;
            margin: 0;
        }
        .hero-sub {
            font-size: 0.98rem;
            opacity: 0.92;
            margin-top: 0.35rem;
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
        .portal-card {
            background: #FFFFFF;
            border: 1px solid #CBD5E1;
            border-radius: 12px;
            padding: 1.25rem;
            box-shadow: 0 4px 12px rgba(15, 23, 42, 0.05);
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_login_page() -> None:
    st.markdown(
        f"""
        <div class="hero-header">
            <div class="hero-title">🎓 {APP_TITLE}</div>
            <div class="hero-sub">{APP_SUBTITLE}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        st.error(
            "Supabase credentials are missing. Set SUPABASE_URL and SUPABASE_ANON_KEY in .streamlit/secrets.toml or Streamlit Cloud Secrets."
        )
        st.stop()

    col_teacher, col_student = st.columns(2, gap="large")

    with col_teacher:
        st.markdown('<div class="portal-card">', unsafe_allow_html=True)
        st.subheader("👩‍🏫 Login as Teacher")
        st.caption(
            "For faculty, class mentors, and administrators to mark attendance, inspect dropout-risk alerts, log parent follow-ups, and export reports."
        )
        with st.form("teacher_login_form"):
            t_email = st.text_input("Teacher Email", placeholder="teacher.sharma@demo-school.edu")
            t_pass = st.text_input("Password", type="password")
            t_submit = st.form_submit_button("Sign In to Teacher Portal", type="primary", use_container_width=True)
            if t_submit:
                ok, msg = login_with_role(t_email, t_pass, "teacher")
                if ok:
                    st.rerun()
                else:
                    st.error(msg)
        st.markdown("</div>", unsafe_allow_html=True)

    with col_student:
        st.markdown('<div class="portal-card">', unsafe_allow_html=True)
        st.subheader("🎒 Login as Student")
        st.caption(
            "For students to monitor personal attendance percentage, 75% eligibility status, monthly history, and teacher follow-up notices."
        )
        with st.form("student_login_form"):
            s_email = st.text_input("Student Email", placeholder="aarav.patel@demo-school.edu")
            s_pass = st.text_input("Password", type="password")
            s_submit = st.form_submit_button("Sign In to Student Portal", type="primary", use_container_width=True)
            if s_submit:
                ok, msg = login_with_role(s_email, s_pass, "student")
                if ok:
                    st.rerun()
                else:
                    st.error(msg)
        st.markdown("</div>", unsafe_allow_html=True)

    with st.expander("Demo Credentials & Role Security Information"):
        st.markdown(
            """
            **Synthetic Demo Accounts:**
            - **Teacher Demo:** `teacher.sharma@demo-school.edu` / `TeacherDemo@2025`
            - **Student Demo (Safe ~90%):** `aarav.patel@demo-school.edu` / `StudentDemo@2025`
            - **Student Demo (Critical <60%):** `diya.nair@demo-school.edu` / `StudentDemo@2025`

            *Security Enforcement:* Passwords are verified by Supabase Auth, and PostgreSQL Row Level Security (RLS) restricts students to read-only access on their own records only.
            """
        )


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
        st.markdown("### 🎓 EduGuard")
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
