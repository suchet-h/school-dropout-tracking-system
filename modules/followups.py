from datetime import date
import pandas as pd


def enrich_followups_status(followups_df: pd.DataFrame) -> pd.DataFrame:
    if followups_df.empty:
        return followups_df.copy()
    df = followups_df.copy()
    today = date.today()

    def _compute_display_status(row: pd.Series) -> str:
        if row.get("status") == "Pending" and row.get("next_followup_date"):
            try:
                nxt = pd.to_datetime(row["next_followup_date"]).date()
                if nxt < today:
                    return "Overdue"
            except Exception:
                pass
        return str(row.get("status", "Pending"))

    priority_rank = {"Critical": 1, "High": 2, "Medium": 3, "Low": 4}
    df["display_status"] = df.apply(_compute_display_status, axis=1)
    df["priority_rank"] = df["priority"].map(priority_rank).fillna(5)
    return df
