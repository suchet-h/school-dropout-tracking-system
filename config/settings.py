import os
import streamlit as st
from dotenv import load_dotenv

load_dotenv()


def get_secret(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.getenv(key, default)


SUPABASE_URL = get_secret("SUPABASE_URL")
SUPABASE_ANON_KEY = get_secret("SUPABASE_ANON_KEY")
MAKER_EMAIL = get_secret("MAKER_EMAIL").strip().lower()

APP_TITLE = "EduGuard — School Dropout Tracking & Follow-up System"
APP_SUBTITLE = "Early Warning, Attendance Analytics & Student Intervention Platform"

DEFAULT_SETTINGS = {
    "school_name": "Greenfield Senior Secondary School",
    "academic_year": "2025-2026",
    "eligibility_threshold": 75.0,
    "warning_threshold": 80.0,
    "critical_threshold": 60.0,
    "warning_consecutive_absences": 3,
    "critical_consecutive_absences": 5,
    "repeated_absence_threshold": 6,
    "declining_drop_threshold": 10.0,
    "late_counts_as_present": False,
}

ATTENDANCE_STATUSES = ["Present", "Absent", "Late"]
RISK_LEVELS = ["Safe", "Warning", "At Risk", "Critical"]

RISK_COLORS = {
    "Safe": "#16A34A",
    "Warning": "#D97706",
    "At Risk": "#EA580C",
    "Critical": "#DC2626",
}

RISK_BG_COLORS = {
    "Safe": "#DCFCE7",
    "Warning": "#FEF3C7",
    "At Risk": "#FFEDD5",
    "Critical": "#FEE2E2",
}

FOLLOWUP_ACTION_TYPES = [
    "Phone Call to Parent",
    "Parent-Teacher Meeting",
    "Student Counselling Session",
    "Home Visit",
    "Written Warning Notice",
]

FOLLOWUP_STATUSES = ["Pending", "Completed", "Cancelled"]
FOLLOWUP_PRIORITIES = ["Critical", "High", "Medium", "Low"]
