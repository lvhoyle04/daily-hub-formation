import html
import random
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from data_store import (
    append_row,
    clear_sheet_cache,
    load_sheet_cached,
    make_id,
    today_iso,
    update_row_by_id,
)
from ui_kit import kpi_card


DEFAULT_QUOTES = [
    (
        "Man's chief end is to glorify God, and to enjoy him for ever.",
        "Westminster Shorter Catechism, Q. 1",
    ),
    (
        "Truth is the foundation of all knowledge and the cement of all societies.",
        "Classic Maxim",
    ),
    (
        "Reading maketh a full man; conference a ready man; and writing an exact man.",
        "Francis Bacon, Of Studies",
    ),
]


def _clean_str(val) -> str:
    if val is None or pd.isna(val):
        return ""
    s = str(val).strip()
    return "" if s.lower() == "nan" else s


def _to_float(val, default: float = 0.0) -> float:
    try:
        if val is None or pd.isna(val) or str(val).strip() == "":
            return default
        return float(val)
    except (ValueError, TypeError):
        return default


def _to_int(val, default: int = 0) -> int:
    return int(round(_to_float(val, float(default))))


def _is_resolved(val) -> bool:
    return _clean_str(val).lower() in {"yes", "true", "1", "resolved", "done"}


def _pick_resurfaced_quote(faith_df: pd.DataFrame, notes_df: pd.DataFrame, library_df: pd.DataFrame) -> tuple[str, str]:
    pool: list[tuple[str, str]] = []

    if not faith_df.empty:
        for _, row in faith_df.iterrows():
            q = _clean_str(row.get("Quote", ""))
            if q:
                author = _clean_str(row.get("Theologian", ""))
                passage = _clean_str(row.get("Passage", ""))
                src_parts = [p for p in [author, passage] if p]
                pool.append((q, " — ".join(src_parts) if src_parts else "Faith Journal"))

    if not notes_df.empty:
        title_map = {}
        if not library_df.empty:
            for _, brow in library_df.iterrows():
                bid = _clean_str(brow.get("Book_ID", ""))
                if bid:
                    title_map[bid] = _clean_str(brow.get("Title", "Untitled Book"))

        for _, row in notes_df.iterrows():
            note_type = _clean_str(row.get("Type", "")).lower()
            content = _clean_str(row.get("Content", ""))
            if content and note_type in {"quote", "principle", "theology", "vocabulary", ""}:
                bid = _clean_str(row.get("Book_ID", ""))
                page_ref = _clean_str(row.get("Page_Ref", ""))
                book_title = title_map.get(bid, "Personal Library")
                src = f"{book_title}, p. {page_ref}" if page_ref else book_title
                pool.append((content, src))

    if not pool:
        pool = DEFAULT_QUOTES

    seed = st.session_state.get("cc_quote_seed", 0)
    rng = random.Random(f"{today_iso()}-{seed}")
    return rng.choice(pool)


def _render_weight_chart(checkins_df: pd.DataFrame) -> None:
    if checkins_df.empty:
        st.info("Log a couple of daily check-ins below to build your weight trend and 7-day average chart.")
        return

    df = checkins_df.copy()
    df["Date_dt"] = pd.to_datetime(df["Date"], errors="coerce")
    df["Weight_num"] = pd.to_numeric(df["Weight"], errors="coerce")
    df = df.dropna(subset=["Date_dt", "Weight_num"])
    df = df[df["Weight_num"] > 0].sort_values("Date_dt")

    if df.empty:
        st.info("Add a body weight entry (> 0) in your daily check-in to display the trend chart.")
        return

    df["Rolling_7"] = df["Weight_num"].rolling(window=7, min_periods=1).mean()

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=df["Date_dt"],
            y=df["Weight_num"],
            mode="lines+markers",
            name="Daily Weight",
            line=dict(color="#94A3B8", width=1.5),
            marker=dict(size=6, color="#E6EDF3"),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df["Date_dt"],
            y=df["Rolling_7"],
            mode="lines",
            name="7-Day Avg",
            line=dict(color="#D4AF37", width=3),
        )
    )
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(22, 27, 34, 0.72)",
        margin=dict(l=10, r=10, t=28, b=10),
        height=290,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        yaxis_title="lbs",
        xaxis_title="",
        font=dict(color="#C9D1D9"),
    )
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="rgba(148, 163, 184, 0.14)")
    st.plotly_chart(fig, use_container_width=True)


def render_command_center() -> None:
    top_l, top_r = st.columns([4, 1])
    with top_l:
        st.subheader("Daily Command Center")
        st.caption(f"Today: {today_iso()}  •  Cached read (auto-refreshes every 60s or on save)")
    with top_r:
        if st.button("Refresh Data", key="cc_refresh_btn", use_container_width=True):
            clear_sheet_cache()
            st.rerun()

    checkins_df = load_sheet_cached("Daily_Checkins")
    workouts_df = load_sheet_cached("Workouts")
    setbacks_df = load_sheet_cached("Setbacks_Log")
    faith_df = load_sheet_cached("Faith_Journal")
    library_df = load_sheet_cached("Library")
    notes_df = load_sheet_cached("Book_Notes")
    games_df = load_sheet_cached("Game_History")

    # ==========================================
    # ROW 1: KPI OVERVIEW
    # ==========================================
    latest_weight_str = "—"
    weight_sub = "No weigh-ins yet"
    last_weight_val = 0.0

    if not checkins_df.empty:
        wdf = checkins_df.copy()
        wdf["Date_dt"] = pd.to_datetime(wdf["Date"], errors="coerce")
        wdf["Weight_num"] = pd.to_numeric(wdf["Weight"], errors="coerce")
        wdf = wdf.dropna(subset=["Weight_num"])
        wdf = wdf[wdf["Weight_num"] > 0].sort_values("Date_dt")
        if not wdf.empty:
            last_weight_val = float(wdf["Weight_num"].iloc[-1])
            latest_weight_str = f"{last_weight_val:.1f} lb"
            rolling = wdf["Weight_num"].tail(7).mean()
            weight_sub = f"7-entry avg: {rolling:.1f} lb"

    total_books = len(library_df)
    reading_now = 0
    finished_books = 0
    if not library_df.empty:
        statuses = library_df["Status"].astype(str).str.strip().str.lower()
        reading_now = int((statuses == "reading").sum())
        finished_books = int((statuses == "finished").sum())

    faith_count = len(faith_df)
    memorized_count = 0
    if not faith_df.empty:
        mem_vals = faith_df["Memorized_Status"].astype(str).str.strip().str.lower()
        memorized_count = int(mem_vals.isin({"memorized", "mastered", "complete", "yes"}).sum())

    workouts_count = len(workouts_df)
    open_setbacks_df = pd.DataFrame(columns=setbacks_df.columns)
    if not setbacks_df.empty:
        open_mask = ~setbacks_df["Resolved"].apply(_is_resolved)
        open_setbacks_df = setbacks_df[open_mask].copy()

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        kpi_card("Body Weight", latest_weight_str, weight_sub, gold=True)
    with k2:
        kpi_card("Library", f"{total_books} books", f"{reading_now} reading • {finished_books} finished", gold=False)
    with k3:
        kpi_card("Faith Journal", f"{faith_count} entries", f"{memorized_count} memorized • {len(notes_df)} book notes", gold=True)
    with k4:
        kpi_card("Training & Alerts", f"{workouts_count} workouts", f"{len(open_setbacks_df)} open setbacks", gold=False)

    st.markdown("")

    # ==========================================
    # ROW 2: TREND CHART + RESURFACED NOTE
    # ==========================================
    col_l, col_r = st.columns([1.35, 1])

    with col_l:
        st.markdown("#### Weight Trajectory")
        _render_weight_chart(checkins_df)

    with col_r:
        q_head_l, q_head_r = st.columns([3, 1.2])
        with q_head_l:
            st.markdown("#### Resurfaced Thought")
        with q_head_r:
            if st.button("Another", key="cc_next_quote", use_container_width=True):
                st.session_state.cc_quote_seed = st.session_state.get("cc_quote_seed", 0) + 1
                st.rerun()

        quote_text, quote_src = _pick_resurfaced_quote(faith_df, notes_df, library_df)
        safe_q = html.escape(quote_text).replace("\n", "<br>")
        safe_src = html.escape(quote_src)
        st.markdown(
            f'<div class="quote-box">“{safe_q}”'
            f'<div style="font-style:normal;color:#D4AF37;font-size:0.82rem;margin-top:8px;">— {safe_src}</div></div>',
            unsafe_allow_html=True,
        )

        st.markdown("#### Open Setbacks")
        if open_setbacks_df.empty:
            st.success("No unresolved setbacks logged.")
        else:
            for _, srow in open_setbacks_df.head(4).iterrows():
                sid = _clean_str(srow.get("ID", ""))
                domain = _clean_str(srow.get("Domain", "General"))
                issue = _clean_str(srow.get("Issue", ""))
                plan = _clean_str(srow.get("Recovery_Plan", ""))
                sc1, sc2 = st.columns([4, 1.1])
                with sc1:
                    st.markdown(f"**{domain}:** {issue}")
                    if plan:
                        st.caption(f"Plan: {plan}")
                with sc2:
                    if st.button("Resolve", key=f"cc_res_{sid}", use_container_width=True):
                        if update_row_by_id("Setbacks_Log", sid, {"Resolved": "Yes"}):
                            st.toast(f"Resolved {sid}")
                            st.rerun()

    st.divider()

    # ==========================================
    # ROW 3: QUICK DAILY CHECK-IN
    # ==========================================
    st.markdown("#### Daily Check-In")
    d_col, hint_col = st.columns([1.2, 3])
    with d_col:
        sel_date = st.date_input("Entry Date", value=pd.to_datetime(today_iso()).date(), key="cc_checkin_date")
    sel_date_str = sel_date.isoformat()

    existing_row = None
    existing_id = ""
    if not checkins_df.empty:
        matches = checkins_df[checkins_df["Date"].astype(str).str.strip() == sel_date_str]
        if not matches.empty:
            existing_row = matches.iloc[-1]
            existing_id = _clean_str(existing_row.get("ID", ""))

    with hint_col:
        st.write("")
        st.write("")
        if existing_id:
            st.caption(f"Existing check-in found (`{existing_id}`). Saving will update that entry.")
        else:
            st.caption(f"No check-in logged for {sel_date_str} yet. Saving will create a new row.")

    form_key_tag = f"{sel_date_str}_{existing_id or 'new'}"
    default_weight = _to_float(existing_row.get("Weight"), last_weight_val) if existing_row is not None else last_weight_val
    default_cals = _to_int(existing_row.get("Calories"), 0) if existing_row is not None else 0
    default_prot = _to_int(existing_row.get("Protein_g"), 0) if existing_row is not None else 0
    default_water = _to_int(existing_row.get("Water_oz"), 0) if existing_row is not None else 0
    default_sleep = _to_float(existing_row.get("Sleep_hrs"), 7.0) if existing_row is not None else 7.0
    default_energy = max(1, min(10, _to_int(existing_row.get("Energy_1_10"), 7))) if existing_row is not None else 7
    default_notes = _clean_str(existing_row.get("Notes", "")) if existing_row is not None else ""

    with st.form(f"cc_checkin_form_{form_key_tag}"):
        f1, f2, f3, f4 = st.columns(4)
        with f1:
            weight_in = st.number_input("Weight (lb)", min_value=0.0, max_value=600.0, value=float(default_weight), step=0.1, key=f"cc_w_{form_key_tag}")
        with f2:
            cals_in = st.number_input("Calories", min_value=0, max_value=10000, value=int(default_cals), step=50, key=f"cc_c_{form_key_tag}")
        with f3:
            prot_in = st.number_input("Protein (g)", min_value=0, max_value=500, value=int(default_prot), step=5, key=f"cc_p_{form_key_tag}")
        with f4:
            water_in = st.number_input("Water (oz)", min_value=0, max_value=400, value=int(default_water), step=8, key=f"cc_wa_{form_key_tag}")

        f5, f6 = st.columns([1, 2])
        with f5:
            sleep_in = st.number_input("Sleep (hrs)", min_value=0.0, max_value=24.0, value=float(default_sleep), step=0.25, key=f"cc_s_{form_key_tag}")
        with f6:
            energy_in = st.slider("Energy / Clarity (1–10)", 1, 10, int(default_energy), key=f"cc_e_{form_key_tag}")

        notes_in = st.text_input("Daily Notes (wins, drift, reminders)", value=default_notes, key=f"cc_n_{form_key_tag}")

        btn_label = "Update Check-In" if existing_id else "Save Check-In"
        submitted = st.form_submit_button(btn_label, type="primary", use_container_width=True)

        if submitted:
            payload = {
                "Date": sel_date_str,
                "Weight": round(float(weight_in), 1),
                "Calories": int(cals_in),
                "Protein_g": int(prot_in),
                "Water_oz": int(water_in),
                "Sleep_hrs": round(float(sleep_in), 2),
                "Energy_1_10": int(energy_in),
                "Notes": notes_in.strip(),
            }
            if existing_id:
                if update_row_by_id("Daily_Checkins", existing_id, payload):
                    st.toast("Daily check-in updated.")
                    st.rerun()
            else:
                payload["ID"] = make_id("CHK")
                if append_row("Daily_Checkins", payload):
                    st.toast("Daily check-in saved.")
                    st.rerun()

    st.divider()

    # ==========================================
    # ROW 4: RECENT GAMES + CONNECTED APPS
    # ==========================================
    bot_l, bot_r = st.columns([1.3, 1])

    with bot_l:
        st.markdown("#### Recent Strategy Sessions")
        if games_df.empty:
            st.caption("No game sessions recorded in `Game_History` yet.")
        else:
            disp_games = games_df.copy()
            disp_games["_dt"] = pd.to_datetime(disp_games["Date"], errors="coerce")
            disp_games = disp_games.sort_values("_dt", ascending=False).drop(columns=["_dt"]).head(6)
            st.dataframe(
                disp_games[["Date", "Game", "Difficulty", "Result", "Score_Or_Moves", "Lesson"]],
                use_container_width=True,
                hide_index=True,
            )

    with bot_r:
        st.markdown("#### Connected Apps")
        apps_cfg = st.secrets.get("apps", {})
        poker_url = _clean_str(apps_cfg.get("poker_url", ""))
        arcade_url = _clean_str(apps_cfg.get("arcade_url", ""))
        repo_url = _clean_str(apps_cfg.get("repo_url", ""))

        if poker_url:
            st.link_button("Open Poker League App", poker_url, use_container_width=True)
        else:
            st.button("Poker League App (add URL in secrets)", disabled=True, use_container_width=True)

        if arcade_url:
            st.link_button("Open Strategy Games Arcade", arcade_url, use_container_width=True)
        else:
            st.button("Strategy Games Arcade (coming in Phase 4–5)", disabled=True, use_container_width=True)

        if repo_url:
            st.link_button("Open GitHub Repository", repo_url, use_container_width=True)

        if not (poker_url or arcade_url or repo_url):
            with st.expander("How to wire up app links"):
                st.code(
                    '[apps]\npoker_url = "https://your-poker-app.streamlit.app"\n'
                    'arcade_url = "https://your-arcade-app.streamlit.app"\n'
                    'repo_url = "https://github.com/lvhoyle04/daily-hub-formation"',
                    language="toml",
                )
