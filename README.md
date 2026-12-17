# 🎓 EduGuard ERP — VTU Student Attendance & Early Dropout Prevention System

[![Live Website](https://img.shields.io/badge/Live%20Website-Open%20EduGuard%20ERP-1E40AF?style=for-the-badge&logo=streamlit&logoColor=white)](https://student-dropout-tracker.streamlit.app)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Supabase](https://img.shields.io/badge/Supabase-PostgreSQL%20%2B%20RLS-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)](https://supabase.com/)

🌐 **Live Deployed Website:** **[https://student-dropout-tracker.streamlit.app](https://student-dropout-tracker.streamlit.app)**

---

## 📌 Project Objective

**EduGuard ERP** is a cloud-based **Student Attendance Monitoring, Explainable Dropout Risk Detection, and Follow-up Management System** built for VTU engineering departments. It enables faculty mentors to record and analyze daily attendance, identify students falling below the **75% VTU attendance mandate**, manage parent/guardian interventions, and provide students with a strictly isolated self-service portal to monitor their eligibility and recovery plan.

---

## 🛠️ Complete Step-by-Step Build & Implementation Process

### Step 1: System Architecture & Modular Design
Instead of placing all logic in one file, the project was architected into clean, separated Python modules inside **VS Code**:
- **Entry & Routing (`app.py`):** Handles global ERP styling, Light/Dark mode state, fluid CSS animations, split-screen login, and role-based portal routing.
- **Configuration (`config/settings.py`):** Securely loads `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `MAKER_EMAIL` from Streamlit Secrets / environment variables, and defines risk thresholds and status palettes.
- **Core Modules (`modules/`):** Dedicated modules for authentication, database CRUD, attendance calculations, explainable risk detection, follow-up tracking, dataset cleaning/Excel handling, PDF reporting, and Teacher/Student portals.

### Step 2: Python Environment & Dependencies Setup
1. Created the project workspace (`school-dropout-tracking-system`) and an isolated Python virtual environment (`python -m venv venv`).
2. Defined all dependencies in `requirements.txt`:
   - `streamlit` — Interactive web application & dashboards
   - `supabase` — Cloud PostgreSQL & Auth client
   - `pandas` & `numpy` — Attendance calculations & dataset cleaning
   - `plotly` — Interactive trend & risk visualizations
   - `openpyxl` — Excel template & report export
   - `reportlab` — Printable PDF report generation
   - `python-dotenv` — Local environment variable management

### Step 3: Cloud Relational Database Design (Supabase PostgreSQL)
Provisioned a cloud PostgreSQL database on **Supabase** with **10 normalized relational tables** linked via primary and foreign keys:
- `academic_settings` — Configurable VTU eligibility (75%), warning/critical levels, and consecutive absence rules.
- `classes` — VTU Branches (`CSE`, `ISE`, `ECE`, `EEE`, `CV`, `ME`) and Semesters (`Sem 1`–`Sem 8`).
- `teachers` — Faculty mentor profiles linked via `auth_user_id` to Supabase Auth.
- `students` — Student profiles indexed by unique **VTU USN** (`admission_number`), linked via `auth_user_id`, storing guardian contacts, branch, semester, IA average, assignment completion, and attendance metrics.
- `holidays` — Official non-working days excluded from attendance marking and calculations.
- `attendance` — Daily status (`Present`, `Absent`, `Late`) with a `UNIQUE(student_id, attendance_date)` constraint to prevent duplicate entries.
- `attendance_audit_log` — Immutable audit history automatically populated by a **PostgreSQL Trigger** (`log_attendance_changes`) on every insert/update, recording `old_status`, `new_status`, `changed_by`, and timestamp.
- `risk_assessments` — Computed risk level, explainable reasons (JSONB), and manual teacher overrides with recorded justification.
- `followups` — Parent phone calls, meetings, counselling sessions, priority levels, status (`Pending`, `Completed`, `Overdue`), and next follow-up dates.
- `notifications` — Direct advisories pushed from faculty mentors to individual student portals.

### Step 4: Two-Role Authentication & Row Level Security (RLS)
1. Enabled **Supabase Authentication (GoTrue)** for bcrypt password hashing and JWT session tokens.
2. Enforced **PostgreSQL Row Level Security (RLS)** across all 10 tables using `SECURITY DEFINER` SQL helper functions (`is_teacher()`, `current_teacher_id()`, `current_student_id()`):
   - **Teacher Portal:** Authenticated teachers can view and manage student profiles, mark/correct attendance, log follow-ups, and export reports.
   - **Student Portal:** Authenticated students can **only `SELECT` rows matching their own `student_id`** and have **zero `INSERT`, `UPDATE`, or `DELETE` permissions** on attendance or academic records.
   - **Cross-Role Protection:** Both application checks (`modules/auth.py`) and database-level JWT RLS policies block cross-portal login attempts.
   - **Maker-Only Admin Access:** Branch creation and global threshold configuration (`Maker Admin Settings`) are hidden from regular teachers and unlocked strictly when the logged-in email matches `MAKER_EMAIL` in Streamlit Secrets.

### Step 5: Attendance Engine & Explainable Dropout Risk Detection
1. **Accurate Attendance Calculation (`modules/attendance.py`):**
   - Formula: `Attendance Percentage = (Present Days / Total Working Days) × 100`
   - Excludes configured holidays and prevents duplicate student+date records.
   - Tracks current and maximum consecutive absence streaks and detects declining monthly trends.
   - Calculates the exact number of **consecutive Present days needed** for any student below 75% to regain VTU eligibility.
2. **Explainable Rule-Based Risk Engine (`modules/risk_engine.py`):**
   - Classifies every student into **`Safe`**, **`Warning`**, **`At Risk`**, or **`Critical`** using overall attendance %, consecutive absences, monthly decline, repeated absenteeism, Internal Assessment average (`< 40`), and assignment completion (`< 60%`).
   - Displays exact human-readable reasons for every classification and supports **Teacher Risk Overrides** with mandatory recorded reasons.
   - Never automatically labels a student as a "dropout"—designed strictly as an early-warning decision aid for mentor intervention.

### Step 6: VTU Dataset Cleaner, Excel Automation & PDF Reports
1. **Automated VTU Dataset Cleaner (`modules/excel_handler.py`):**
   - Processes messy real-world VTU CSV/Excel datasets containing dirty tokens (`?`, `-`, `Not Available`), `%` strings, missing counts, and duplicate USNs.
   - Cleans and deduplicates USNs, imputes missing `Total_Working_Days` / `Present_Days` / `Absent_Days` / `Attendance_Percentage` mathematically, generates risk & follow-up labels, plots branch-wise risk charts, and supports batch syncing into Supabase.
2. **Daily Excel Import Validation:** Validates uploaded daily `.xlsx` sheets against existing USNs, date formats, holidays, and duplicate entries before committing.
3. **PDF Report Generation (`modules/pdf_reports.py`):** Uses **ReportLab** to generate printable Individual USN Attendance & Intervention Reports and Landscape Branch/Semester Summary PDFs.

### Step 7: Commercial ERP UI/UX & Real-Time Synchronization
- Built a split-screen University ERP login interface (`Teacher / Staff` vs. `Student`) with `Plus Jakarta Sans` typography, deep-navy sidebar navigation, Light/Dark mode toggle, fluid CSS animations, and inline attendance progress bars.
- Because both portals query the same live Supabase PostgreSQL database, any attendance mark or follow-up logged by a teacher immediately updates the student's dashboard.

### Step 8: GitHub Version Control & Secret Protection
1. Configured `.gitignore` to exclude `.streamlit/secrets.toml`, `.env`, `venv/`, and temporary exports so credentials and local environments are never pushed.
2. Initialized Git in VS Code and pushed the modular codebase to the `main` branch of `school-dropout-tracking-system` on GitHub.

### Step 9: Free Cloud Deployment & Verification Testing
1. Connected the GitHub repository to **Streamlit Community Cloud** (`app.py` entry point).
2. Configured `SUPABASE_URL` and `SUPABASE_ANON_KEY` securely inside Streamlit Cloud **Secrets** and deployed publicly at **`https://student-dropout-tracker.streamlit.app`**.
3. Verified end-to-end functionality online:
   - Role isolation (Students blocked from Teacher portal & other USNs)
   - Real-time Teacher-to-Student attendance sync & percentage recalculation
   - Immutable audit trail logging on edits
   - Explainable risk classification & manual overrides
   - Messy VTU CSV/Excel cleaning, batch import, and PDF report downloads

---

## 🌐 Hosting & Free-Tier Specifications

| Component | Service | Free Tier Limits | Sleep / Pause Policy |
| :--- | :--- | :--- | :--- |
| **Frontend Hosting** | Streamlit Community Cloud | Free for public repos (~1–2.7 GB RAM) | Sleeps after ~12 hours of no traffic; auto-wakes when visited |
| **Database & Auth** | Supabase Free Plan | 500 MB PostgreSQL, 50,000 MAU, 5 GB egress | Pauses after 7 days of zero activity; 1-click resume in dashboard |
| **Source Hosting** | GitHub Free | Unlimited public repositories | Always active, never sleeps |

---

## 📂 Repository Structure

```text
school-dropout-tracking-system/
├── .gitignore                     # Excludes local environments, secrets & exports
├── app.py                        # ERP Split-Screen Login, Theme Switcher & Portal Router
├── requirements.txt              # Python package dependencies
├── README.md                     # Complete documentation & build steps
├── config/
│   ├── __init__.py
│   └── settings.py               # Thresholds, risk colors & secrets loader
├── modules/
│   ├── __init__.py
│   ├── auth.py                   # Supabase Auth, short-ID normalization & role enforcement
│   ├── database.py               # RLS-scoped PostgreSQL CRUD & batch VTU upsert
│   ├── attendance.py             # Attendance %, streaks, monthly trends & recovery calculator
│   ├── risk_engine.py            # Explainable rule-based dropout risk engine
│   ├── followups.py              # Intervention priority & overdue status calculator
│   ├── excel_handler.py          # VTU dataset cleaner & Excel import/export
│   ├── pdf_reports.py            # ReportLab individual & branch PDF generator
│   ├── teacher_dashboard.py      # Faculty Mentor Command Center UI
│   └── student_dashboard.py      # Read-only Student Self-Service Portal UI
├── data/
│   └── sample_attendance_import.csv
├── scripts/
│   └── create_demo_users.py
├── sql/
│   ├── 01_schema.sql
│   ├── 02_rls_policies.sql
│   └── 03_seed_data.sql
└── .streamlit/
    ├── config.toml               # Base theme configuration
    └── secrets.toml.example      # Secrets template
```

---
