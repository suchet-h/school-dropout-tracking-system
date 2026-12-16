from typing import Dict, Optional, Tuple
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
