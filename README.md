# EduGuard — School Dropout Tracking & Follow-up System

A full-stack, role-separated early-warning attendance and student intervention web application built with **Python, Streamlit, Supabase PostgreSQL, Supabase Auth, Plotly, Pandas, OpenPyXL, and ReportLab**.

## Features
- **Two-Role Authentication:** Separate Teacher Portal and Student Portal backed by Supabase Auth and PostgreSQL Row Level Security (RLS).
- **Teacher Portal:** School-wide KPIs, daily/weekly/monthly trends, bulk & individual attendance marking with audit logging, Excel import/export, explainable rule-based dropout risk detection (`Safe`, `Warning`, `At Risk`, `Critical`), manual risk overrides, parent follow-up tracking, and PDF report generation.
- **Student Portal:** Strictly read-only personal dashboard showing attendance percentage, working/present/absent/late days, 75% eligibility check, recovery class calculator, monthly history, and teacher follow-up notifications.
