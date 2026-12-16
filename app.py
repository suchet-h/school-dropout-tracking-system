import streamlit as st

from config.settings import SUPABASE_ANON_KEY, SUPABASE_URL
from modules.auth import login_with_role, logout, require_role
from modules.student_dashboard import render_student_portal
from modules.teacher_dashboard import render_teacher_portal

st.set_page_config(
    page_title="EduGuard ERP | VTU Student Retention & Attendance Portal",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)


def inject_erp_css(is_authenticated: bool) -> None:
    sidebar_css = (
        """
        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0B132B 0%, #111C44 100%) !important;
            border-right: 1px solid rgba(255, 255, 255, 0.08);
        }
        section[data-testid="stSidebar"] * {
            color: #E2E8F0;
        }
        section[data-testid="stSidebar"] .stRadio > label {
            color: #94A3B8 !important;
            font-size: 0.72rem !important;
            font-weight: 700 !important;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            margin-top: 0.5rem;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label {
            padding: 0.52rem 0.75rem;
            border-radius: 10px;
            margin-bottom: 2px;
            transition: background 0.15s ease;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label:hover {
            background: rgba(255, 255, 255, 0.08);
        }
        section[data-testid="stSidebar"] button {
            background: rgba(255, 255, 255, 0.09) !important;
            color: #FFFFFF !important;
            border: 1px solid rgba(255, 255, 255, 0.18) !important;
            border-radius: 10px !important;
        }
        section[data-testid="stSidebar"] button:hover {
            background: rgba(255, 255, 255, 0.16) !important;
        }
        """
        if is_authenticated
        else """
        section[data-testid="stSidebar"] { display: none; }
        """
    )

    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

        html, body, [class*="css"], .stApp {{
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
            background-color: #F3F6FC !important;
            color: #0F172A;
        }}

        #MainMenu, footer, [data-testid="stAppDeployButton"] {{
            visibility: hidden !important;
            height: 0 !important;
        }}

        header[data-testid="stHeader"] {{
            background: transparent !important;
        }}

        .block-container {{
            padding-top: {'1.2rem' if is_authenticated else '1.8rem'};
            padding-bottom: 2.5rem;
            max-width: 1280px;
        }}

        {sidebar_css}

        /* Split-screen ERP Login Brand Panel */
        .erp-brand-panel {{
            background: linear-gradient(135deg, #0B132B 0%, #1D3557 52%, #1E40AF 100%);
            border-radius: 22px;
            padding: 2.6rem 2.5rem;
            color: #FFFFFF;
            box-shadow: 0 22px 45px rgba(15, 23, 42, 0.18);
            position: relative;
            overflow: hidden;
        }}
        .erp-brand-row {{
            display: flex;
            align-items: center;
            gap: 14px;
            margin-bottom: 1.6rem;
        }}
        .erp-crest {{
            width: 52px;
            height: 52px;
            border-radius: 14px;
            background: rgba(255, 255, 255, 0.14);
            border: 1px solid rgba(255, 255, 255, 0.25);
            display: flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
        }}
        .erp-org {{
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: #93C5FD;
        }}
        .erp-title {{
            font-size: 1.35rem;
            font-weight: 800;
            color: #FFFFFF;
            margin-top: 2px;
        }}
        .erp-headline {{
            font-size: 2.05rem;
            font-weight: 800;
            line-height: 1.22;
            margin-bottom: 0.75rem;
            letter-spacing: -0.02em;
        }}
        .erp-desc {{
            font-size: 0.96rem;
            color: #CBD5E1;
            line-height: 1.55;
            margin-bottom: 1.65rem;
        }}
        .erp-grid {{
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 12px;
        }}
        .erp-mini-card {{
            background: rgba(255, 255, 255, 0.09);
            border: 1px solid rgba(255, 255, 255, 0.15);
            border-radius: 14px;
            padding: 0.95rem 1rem;
        }}
        .erp-mini-title {{
            font-size: 0.85rem;
            font-weight: 700;
            color: #FFFFFF;
            margin-bottom: 3px;
        }}
        .erp-mini-text {{
            font-size: 0.76rem;
            color: #CBD5E1;
            line-height: 1.35;
        }}
        .erp-footer-strip {{
            margin-top: 1.5rem;
            padding-top: 1rem;
            border-top: 1px solid rgba(255, 255, 255, 0.14);
            display: flex;
            flex-wrap: wrap;
            gap: 16px;
            font-size: 0.78rem;
            color: #BFDBFE;
            font-weight: 600;
        }}

        /* Dashboard Top Executive Header */
        .dash-topbar {{
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 16px;
            padding: 1.15rem 1.5rem;
            margin-bottom: 1.15rem;
            box-shadow: 0 4px 14px rgba(15, 23, 42, 0.04);
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 12px;
        }}
        .dash-topbar-title {{
            font-size: 1.45rem;
            font-weight: 800;
            color: #0F172A;
            margin: 0;
            letter-spacing: -0.015em;
        }}
        .dash-topbar-sub {{
            font-size: 0.84rem;
            color: #64748B;
            margin-top: 2px;
        }}
        .dash-pill-row {{
            display: flex;
            gap: 8px;
            flex-wrap: wrap;
        }}
        .dash-pill {{
            background: #EFF6FF;
            color: #1D4ED8;
            border: 1px solid #BFDBFE;
            font-size: 0.76rem;
            font-weight: 700;
            padding: 5px 12px;
            border-radius: 999px;
        }}
        .dash-pill-green {{
            background: #ECFDF5;
            color: #047857;
            border: 1px solid #A7F3D0;
        }}

        /* Elevated KPI Cards */
        .kpi-card {{
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 15px;
            padding: 1.05rem 1.15rem;
            box-shadow: 0 4px 12px rgba(15, 23, 42, 0.04);
            margin-bottom: 0.75rem;
            transition: transform 0.15s ease, box-shadow 0.15s ease;
        }}
        .kpi-card:hover {{
            transform: translateY(-2px);
            box-shadow: 0 8px 20px rgba(15, 23, 42, 0.07);
        }}
        .kpi-title {{
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            color: #64748B;
            letter-spacing: 0.06em;
        }}
        .kpi-value {{
            font-size: 1.9rem;
            font-weight: 800;
            color: #0F172A;
            margin: 0.25rem 0;
            letter-spacing: -0.02em;
        }}
        .kpi-sub {{
            font-size: 0.78rem;
            color: #475569;
            font-weight: 500;
        }}

        .sidebar-user-card {{
            background: rgba(255, 255, 255, 0.08);
            border: 1px solid rgba(255, 255, 255, 0.14);
            border-left: 4px solid #3B82F6;
            padding: 0.9rem 0.95rem;
            border-radius: 12px;
            margin-bottom: 0.9rem;
        }}

        /* Crisp rounded buttons & containers */
        div[data-testid="stVerticalBlockBorderWrapper"] {{
            background: #FFFFFF;
            border-radius: 18px !important;
            border: 1px solid #E2E8F0 !important;
            box-shadow: 0 10px 30px rgba(15, 23, 42, 0.06);
            padding: 0.35rem;
        }}
        .stButton > button, .stFormSubmitButton > button {{
            border-radius: 10px !important;
            font-weight: 600 !important;
            padding-top: 0.55rem !important;
            padding-bottom: 0.55rem !important;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_erp_login() -> None:
    if "login_role" not in st.session_state:
        st.session_state["login_role"] = "teacher"

    col_left, col_right = st.columns([1.35, 1.0], gap="large")

    with col_left:
        st.markdown(
            """
            <div class="erp-brand-panel">
                <div class="erp-brand-row">
                    <div class="erp-crest">
                        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">
                            <path d="M22 10v6M2 10l10-5 10 5-10 5z"/>
                            <path d="M6 12v5c3 3 9 3 12 0v-5"/>
                        </svg>
                    </div>
                    <div>
                        <div class="erp-org">VTU Academic Mentoring &amp; Attendance ERP</div>
                        <div class="erp-title">EduGuard Campus Portal</div>
                    </div>
                </div>
                <div class="erp-headline">Early Dropout Prevention &amp; Attendance Intelligence</div>
                <div class="erp-desc">
                    Unified institutional portal built for VTU engineering departments to monitor daily attendance, enforce the 75% exam eligibility mandate, detect early dropout risks, and coordinate timely parent interventions.
                </div>
                <div class="erp-grid">
                    <div class="erp-mini-card">
                        <div class="erp-mini-title">📊 Faculty Command Center</div>
                        <div class="erp-mini-text">Live USN attendance marking, branch comparisons, IA signals, and PDF/Excel reporting.</div>
                    </div>
                    <div class="erp-mini-card">
                        <div class="erp-mini-title">🚨 Explainable Risk Engine</div>
                        <div class="erp-mini-text">Transparent Safe, Warning, At Risk &amp; Critical classifications with mentor overrides.</div>
                    </div>
                    <div class="erp-mini-card">
                        <div class="erp-mini-title">🎓 Student Self-Service</div>
                        <div class="erp-mini-text">Real-time 75% eligibility status, recovery class calculator, and mentor notices.</div>
                    </div>
                    <div class="erp-mini-card">
                        <div class="erp-mini-title">🔒 Supabase RLS Security</div>
                        <div class="erp-mini-text">Row-Level Security ensures every student only accesses their own USN records.</div>
                    </div>
                </div>
                <div class="erp-footer-strip">
                    <span>✓ VTU USN Ready</span>
                    <span>✓ Bulk CSV/Excel Cleaner</span>
                    <span>✓ Real-Time Teacher-Student Sync</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_right:
        with st.container(border=True):
            st.markdown("#### Sign In to Your Account")
            st.caption("Select your faction (`Teacher / Staff` or `Student`) and enter your portal credentials.")

            if not SUPABASE_URL or not SUPABASE_ANON_KEY:
                st.error("Missing SUPABASE_URL or SUPABASE_ANON_KEY in Streamlit Secrets.")
                st.stop()

            cur_role = st.session_state["login_role"]
            b_col1, b_col2 = st.columns(2)
            with b_col1:
                if st.button(
                    "👩‍🏫 Teacher / Staff",
                    type="primary" if cur_role == "teacher" else "secondary",
                    use_container_width=True,
                    key="btn_role_teacher",
                ):
                    st.session_state["login_role"] = "teacher"
                    st.rerun()
            with b_col2:
                if st.button(
                    "🎓 Student",
                    type="primary" if cur_role == "student" else "secondary",
                    use_container_width=True,
                    key="btn_role_student",
                ):
                    st.session_state["login_role"] = "student"
                    st.rerun()

            is_teacher = st.session_state["login_role"] == "teacher"
            role_label = "Faculty Mentor / Teacher" if is_teacher else "VTU Student"
            placeholder = "teacher@demo-school" if is_teacher else "aarav@demo-school"

            st.markdown(
                f"<div style='font-size:0.82rem;color:#1E40AF;font-weight:700;margin:0.5rem 0 0.25rem 0;'>Active Portal: {role_label}</div>",
                unsafe_allow_html=True,
            )

            with st.form("erp_login_form", clear_on_submit=False):
                email_in = st.text_input("Institutional ID / Email", placeholder=placeholder)
                pass_in = st.text_input("Password", type="password", placeholder="Enter password")
                submit_btn = st.form_submit_button(
                    f"Sign In as {'Teacher' if is_teacher else 'Student'}",
                    type="primary",
                    use_container_width=True,
                )
                if submit_btn:
                    ok, msg = login_with_role(email_in, pass_in, st.session_state["login_role"])
                    if ok:
                        st.rerun()
                    else:
                        st.error(msg)

            with st.expander("Demo Credentials (VTU Synthetic Accounts)"):
                st.markdown(
                    """
                    - **Teacher / Staff:** `teacher@demo-school` | Pass: `admin123`
                    - **Student (Eligible 93.8%):** `aarav@demo-school` | Pass: `admin123`
                    - **Student (Critical 57.6%):** `diya@demo-school` | Pass: `admin123`
                    """
                )


def main() -> None:
    is_auth = bool(st.session_state.get("authenticated"))
    inject_erp_css(is_auth)

    if not is_auth:
        _render_erp_login()
        return

    role = st.session_state.get("role")
    profile = require_role(role) if role in ("teacher", "student") else None

    if not profile:
        logout()
        st.rerun()
        return

    with st.sidebar:
        st.markdown(
            """
            <div style="display:flex;align-items:center;gap:10px;padding:0.35rem 0 0.75rem 0;">
                <div style="background:#2563EB;width:34px;height:34px;border-radius:9px;display:flex;align-items:center;justify-content:center;font-weight:800;color:#FFF;">E</div>
                <div>
                    <div style="font-size:1.05rem;font-weight:800;color:#FFFFFF;line-height:1.1;">EduGuard ERP</div>
                    <div style="font-size:0.7rem;color:#93C5FD;font-weight:600;">VTU Retention Suite</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("Sign Out", use_container_width=True, key="erp_signout"):
            logout()
            st.rerun()
        st.markdown("<hr style='border-color:rgba(255,255,255,0.12);margin:0.75rem 0;'>", unsafe_allow_html=True)

    if role == "teacher":
        render_teacher_portal(profile)
    elif role == "student":
        render_student_portal(profile)


if __name__ == "__main__":
    main()
