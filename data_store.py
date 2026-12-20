import uuid
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
from streamlit_gsheets import GSheetsConnection

SCHEMAS = {
    "Daily_Checkins": ["ID", "Date", "Weight", "Calories", "Protein_g", "Water_oz", "Sleep_hrs", "Energy_1_10", "Notes"],
    "Workouts": ["ID", "Date", "Category", "Exercise", "Sets", "Reps", "Load", "Duration_Min", "RPE", "Setback_Flag", "Notes"],
    "Setbacks_Log": ["ID", "Date", "Domain", "Issue", "Root_Cause", "Recovery_Plan", "Resolved"],
    "Faith_Journal": ["ID", "Date", "Passage", "Theologian", "Quote", "Reflection", "Memorized_Status"],
    "Library": [
        "Book_ID", "ISBN", "Title", "Author", "Category", "Pages",
        "Current_Page", "Status", "Rating_1_5", "Date_Added", "Date_Finished",
        "Cover_URL", "Location",
    ],
    "Book_Notes": ["Note_ID", "Book_ID", "Page_Ref", "Type", "Content", "Tags", "Date_Logged"],
    "Game_History": ["ID", "Date", "Game", "Difficulty", "Result", "Score_Or_Moves", "Key_Blunder", "Lesson", "PGN_Or_Meta"],
    "Field_Manual": ["ID", "Category", "Title", "Tags", "Body", "Updated_At"],
    "Logins": ["Timestamp", "Player", "App_Name", "Event"],
}

ID_COL_MAP = {
    "Library": "Book_ID",
    "Book_Notes": "Note_ID",
}


def now_local_str() -> str:
    try:
        dt = datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        dt = datetime.now()
    return dt.strftime("%Y-%m-%d %I:%M %p")


def today_iso() -> str:
    try:
        return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    except Exception:
        return datetime.now().strftime("%Y-%m-%d")


def make_id(prefix: str = "ID") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def get_conn():
    return st.connection("gsheets", type=GSheetsConnection)


@st.cache_data(ttl=60, show_spinner=False)
def load_sheet_cached(tab_name: str) -> pd.DataFrame:
    cols = SCHEMAS.get(tab_name, [])
    try:
        conn = get_conn()
        df = conn.read(worksheet=tab_name, ttl=0)
        if df is None or df.empty:
            return pd.DataFrame(columns=cols)
        df = df.dropna(how="all")
        for c in cols:
            if c not in df.columns:
                df[c] = ""
        return df[cols].copy()
    except Exception:
        return pd.DataFrame(columns=cols)


def clear_sheet_cache() -> None:
    load_sheet_cached.clear()


def append_row(tab_name: str, row_dict: dict) -> bool:
    try:
        conn = get_conn()
        df = load_sheet_cached(tab_name)
        cols = SCHEMAS[tab_name]
        clean = {c: row_dict.get(c, "") for c in cols}
        new_df = pd.concat([df, pd.DataFrame([clean])], ignore_index=True)
        conn.update(worksheet=tab_name, data=new_df)
        clear_sheet_cache()
        return True
    except Exception as e:
        st.error(f"Could not save to `{tab_name}`: {e}")
        return False


def update_row_by_id(tab_name: str, record_id: str, updates: dict) -> bool:
    id_col = ID_COL_MAP.get(tab_name, "ID")
    try:
        conn = get_conn()
        df = load_sheet_cached(tab_name)
        if df.empty or id_col not in df.columns:
            return False
        mask = df[id_col].astype(str) == str(record_id)
        if not mask.any():
            return False
        idx = df[mask].index[0]
        for k, v in updates.items():
            if k in df.columns:
                df.loc[idx, k] = v
        conn.update(worksheet=tab_name, data=df)
        clear_sheet_cache()
        return True
    except Exception as e:
        st.error(f"Could not update `{tab_name}`: {e}")
        return False


def delete_row_by_id(tab_name: str, record_id: str) -> bool:
    id_col = ID_COL_MAP.get(tab_name, "ID")
    try:
        conn = get_conn()
        df = load_sheet_cached(tab_name)
        if df.empty or id_col not in df.columns:
            return False
        mask = df[id_col].astype(str) == str(record_id)
        if not mask.any():
            return False
        cleaned = df[~mask].reset_index(drop=True)
        conn.update(worksheet=tab_name, data=cleaned)
        clear_sheet_cache()
        return True
    except Exception as e:
        st.error(f"Could not delete from `{tab_name}`: {e}")
        return False


def record_login(player: str, app_name: str = "Better Man Hub") -> None:
    try:
        conn = get_conn()
        df = load_sheet_cached("Logins")
        row = pd.DataFrame([{
            "Timestamp": now_local_str(),
            "Player": player,
            "App_Name": app_name,
            "Event": "PIN Unlock",
        }])
        conn.update(worksheet="Logins", data=pd.concat([df, row], ignore_index=True))
        clear_sheet_cache()
    except Exception:
        pass
