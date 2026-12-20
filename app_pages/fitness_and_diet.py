import html
import random
from datetime import timedelta
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from data_store import (
    append_row,
    clear_sheet_cache,
    delete_row_by_id,
    load_sheet_cached,
    make_id,
    today_iso,
    update_row_by_id,
)
from ui_kit import kpi_card


WORKOUT_CATEGORIES = [
    "Strength",
    "Running",
    "Stationary Cycling",
    "Basketball",
    "Bodyweight Circuit",
    "Mobility / Recovery",
    "Other",
]

SETBACK_FLAGS = ["None", "Minor Soreness / Tweak", "Pain / Injury", "Missed / Drift"]
SETBACK_DOMAINS = ["Training", "Nutrition", "Sleep", "Schedule", "Injury / Pain", "Other"]

WORKOUT_TEMPLATES = {
    "Upper Strength (Bench & Curls)": {
        "category": "Strength",
        "duration_min": 45,
        "summary": "Classic heavy press + arms + core balance.",
        "blocks": [
            ("Bench Press", "4", "6-8", "Working weight (RPE 7-8)"),
            ("Barbell or Dumbbell Curls", "3", "10-12", "Controlled eccentric"),
            ("Push-Ups (deficit or standard)", "3", "AMRAP - 2", "Bodyweight"),
            ("Inverted Row or Pull-Ups", "3", "8-12", "Bodyweight"),
            ("Forearm Plank", "3", "45-60s", "Bodyweight"),
        ],
    },
    "Lower & Core Bodyweight Circuit": {
        "category": "Bodyweight Circuit",
        "duration_min": 25,
        "summary": "4 rounds, 60-90s rest between rounds. Zero equipment.",
        "blocks": [
            ("Reverse Lunges", "4", "10 / leg", "Bodyweight"),
            ("Air Squats (slow 3s lower)", "4", "15", "Bodyweight"),
            ("Push-Ups", "4", "12-15", "Bodyweight"),
            ("Glute Bridges", "4", "15", "Bodyweight"),
            ("Dead Bugs", "4", "10 / side", "Bodyweight"),
        ],
    },
    "Morning Zone 2 Run": {
        "category": "Running",
        "duration_min": 35,
        "summary": "Conversational pace to build aerobic base without wrecking recovery.",
        "blocks": [
            ("Brisk Walk Warm-Up", "1", "5 min", "Easy"),
            ("Easy Steady Run", "1", "25 min", "RPE 5-6 (full sentences)"),
            ("Walk Cool-Down + Calf Stretch", "1", "5 min", "Easy"),
        ],
    },
    "Morning Run Intervals": {
        "category": "Running",
        "duration_min": 30,
        "summary": "Short conditioning intervals to sharpen top-end wind for Monday runs.",
        "blocks": [
            ("Easy Jog Warm-Up", "1", "8 min", "RPE 4-5"),
            ("Fast Stride / Easy Jog", "8", "30s fast / 90s jog", "RPE 8 / RPE 3"),
            ("Walk Cool-Down", "1", "6 min", "Easy"),
        ],
    },
    "Stationary Bike — Steady Flush": {
        "category": "Stationary Cycling",
        "duration_min": 30,
        "summary": "Low-impact cardio; solid day-after option following basketball or running.",
        "blocks": [
            ("Easy Spin Warm-Up", "1", "5 min", "Light resistance"),
            ("Steady Moderate Cadence", "1", "20 min", "RPE 6 (80-90 RPM)"),
            ("Easy Spin Cool-Down", "1", "5 min", "Light resistance"),
        ],
    },
    "Stationary Bike — Power Intervals": {
        "category": "Stationary Cycling",
        "duration_min": 25,
        "summary": "Short interval block for conditioning when short on time.",
        "blocks": [
            ("Warm-Up Spin", "1", "5 min", "Light resistance"),
            ("Hard / Easy Intervals", "6", "1 min hard / 2 min easy", "RPE 8 / RPE 4"),
            ("Cool-Down Spin", "1", "2 min", "Light resistance"),
        ],
    },
    "Monday Basketball Prep & Recovery": {
        "category": "Mobility / Recovery",
        "duration_min": 15,
        "summary": "Ankle, hip, and hamstring prep before full-court play; rehydrate after.",
        "blocks": [
            ("Walking Knee-to-Chest & Quad Pull", "2", "10 / side", "Warm-up"),
            ("Ankle Circles & Calf Raises", "2", "15", "Warm-up"),
            ("90/90 Hip Switches", "2", "10 / side", "Mobility"),
            ("Post-Game Hamstring + Calves", "1", "2 min / side", "Cool-down"),
        ],
    },
    "Quick Full-Body Push / Pull": {
        "category": "Bodyweight Circuit",
        "duration_min": 20,
        "summary": "EMOM-style busy-day anchor to keep the habit intact.",
        "blocks": [
            ("Push-Ups", "5", "12-15", "Odd minutes"),
            ("Bodyweight Squats", "5", "15-20", "Even minutes"),
            ("Dumbbell or Band Curls", "3", "12", "Finisher"),
        ],
    },
}

MEAL_TEMPLATES = [
    {
        "name": "Blackstone Harissa Chicken & Cucumber Rice Bowl",
        "spice": "Harissa (Spice & Tea Exchange)",
        "protein": "Chicken breast or thighs",
        "style": "High-Protein Dinner",
        "ingredients": [
            "Chicken, diced or sliced thin",
            "Harissa blend + salt + olive oil",
            "Cooked cilantro-lime rice (batch-made)",
            "Cucumber, vinegar, salt, light sesame or olive oil",
        ],
        "steps": "Sear seasoned chicken on medium-high griddle 5-7 min until browned and cooked through. Serve hot over warmed rice with crisp cucumber salad on the side.",
    },
    {
        "name": "Tandoori Griddle Chicken & Charred Peppers",
        "spice": "Tandoori Roasting (Spice & Tea Exchange)",
        "protein": "Chicken breast",
        "style": "High-Protein Dinner",
        "ingredients": [
            "Chicken tossed with Tandoori blend + salt + splash of oil",
            "Sliced bell pepper & yellow onion",
            "Plain rice or toasted pita/wrap",
        ],
        "steps": "Cook peppers and onions on one side of the griddle while searing chicken flat on the other (6-8 min total). Finish with a squeeze of lime.",
    },
    {
        "name": "Turkish Adana-Style Beef or Venison Skewer Plates",
        "spice": "Moroccan or Harissa (Spice & Tea Exchange)",
        "protein": "Lean ground beef or venison",
        "style": "High-Protein Dinner",
        "ingredients": [
            "Lean ground beef or venison, grated onion, garlic, salt",
            "Harissa or Moroccan blend",
            "Warm rice + sliced cucumber/tomato",
        ],
        "steps": "Press seasoned meat into flat strips on oiled griddle. Sear ~3 min per side until crisp at edges. Plate hot over rice with simple cucumber/tomato.",
    },
    {
        "name": "Nigerian-Style Peppered Tilapia & Rice",
        "spice": "Moroccan or Harissa + black pepper",
        "protein": "Tilapia fillets",
        "style": "Lean Cut Dinner",
        "ingredients": [
            "Tilapia fillets, patted dry",
            "Diced onion, bell pepper, garlic, oil, Harissa/pepper",
            "Steamed rice",
        ],
        "steps": "Sear tilapia ~3 min per side on well-oiled griddle and move aside. blister onions and peppers in seasoning right on the surface; spoon hot over fish and rice.",
    },
    {
        "name": "Indian Yellow Curry Venison or Chicken Skillet",
        "spice": "Indian Yellow Curry (Spice & Tea Exchange)",
        "protein": "Chicken or ground venison",
        "style": "One-Pan Hot Meal",
        "ingredients": [
            "Chicken strips or lean ground venison",
            "Indian Yellow Curry blend + salt + garlic",
            "Diced onion, bell pepper, cooked rice",
        ],
        "steps": "Brown protein and onions on the griddle, dust with curry blend and splash a little water to glaze evenly, then toss rice straight on the flat-top for 2 min.",
    },
    {
        "name": "Zahtar Smash Venison Burgers & Crisp Onions",
        "spice": "Zahtar (Spice & Tea Exchange)",
        "protein": "Venison or 90/10 beef",
        "style": "Post-Workout Meal",
        "ingredients": [
            "Venison or lean beef patties",
            "Zahtar blend + salt + black pepper",
            "Thinly sliced onion + buns or skillet potatoes",
        ],
        "steps": "Smash patties hard on smoking griddle with onions pressed underneath; season top with Zahtar and salt. Flip once crusty (~2-3 min/side).",
    },
    {
        "name": "Nordic Pyttipanna-Style Griddle Hash",
        "spice": "Salt & cracked black pepper",
        "protein": "Eggs + lean diced meat or bacon",
        "style": "High-Protein Breakfast / Lunch",
        "ingredients": [
            "Diced potatoes (par-microwaved 3-4 min to speed cook)",
            "Diced onion + leftover chicken/beef or 2 slices bacon",
            "3-4 whole eggs (plus egg whites if bumping protein)",
        ],
        "steps": "Crisp potatoes and onions on the griddle, toss in meat to brown, then fry eggs right beside it and plate everything hot together.",
    },
    {
        "name": "German Frikadellen Patties & Quick Potatoes",
        "spice": "Black pepper + salt (or pinch of Moroccan)",
        "protein": "Lean ground beef/pork/venison + 1 egg",
        "style": "Batch-Friendly Hot Meal",
        "ingredients": [
            "Ground meat, finely minced onion, 1 egg, salt, black pepper",
            "Breadcrumbs or crushed crackers (small handful)",
            "Pan-seared potato rounds or rice",
        ],
        "steps": "Form thick oval patties and griddle over medium heat 4-5 min per side until browned outside and cooked through. Keeps great for next-day hot reheats.",
    },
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


def _prepare_checkins(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=list(df.columns) + ["Date_dt", "Weight_num", "Cal_num", "Prot_num", "Water_num", "Sleep_num"])
    out = df.copy()
    out["Date_dt"] = pd.to_datetime(out["Date"], errors="coerce")
    out["Weight_num"] = pd.to_numeric(out["Weight"], errors="coerce")
    out["Cal_num"] = pd.to_numeric(out["Calories"], errors="coerce")
    out["Prot_num"] = pd.to_numeric(out["Protein_g"], errors="coerce")
    out["Water_num"] = pd.to_numeric(out["Water_oz"], errors="coerce")
    out["Sleep_num"] = pd.to_numeric(out["Sleep_hrs"], errors="coerce")
    return out.dropna(subset=["Date_dt"]).sort_values("Date_dt")


def _prepare_workouts(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=list(df.columns) + ["Date_dt", "Dur_num", "RPE_num"])
    out = df.copy()
    out["Date_dt"] = pd.to_datetime(out["Date"], errors="coerce")
    out["Dur_num"] = pd.to_numeric(out["Duration_Min"], errors="coerce").fillna(0.0)
    out["RPE_num"] = pd.to_numeric(out["RPE"], errors="coerce").fillna(0.0)
    return out.dropna(subset=["Date_dt"]).sort_values("Date_dt")


def _render_overview(checkins_df: pd.DataFrame, workouts_df: pd.DataFrame, setbacks_df: pd.DataFrame) -> None:
    c_df = _prepare_checkins(checkins_df)
    w_df = _prepare_workouts(workouts_df)

    target_l, target_r = st.columns([1.2, 3])
    with target_l:
        goal_wt = st.number_input("Target Weight (lb)", min_value=140.0, max_value=300.0, value=210.0, step=1.0, key="fd_goal_wt")
    with target_r:
        st.write("")
        st.write("")
        st.caption("Default target sits in the middle of your 200–215 lb goal window. Change it anytime.")

    weight_rows = c_df[c_df["Weight_num"] > 0].copy() if not c_df.empty else pd.DataFrame()
    latest_wt = float(weight_rows["Weight_num"].iloc[-1]) if not weight_rows.empty else 0.0
    start_wt = float(weight_rows["Weight_num"].iloc[0]) if not weight_rows.empty else latest_wt
    lost_so_far = start_wt - latest_wt if not weight_rows.empty else 0.0
    remaining = max(0.0, latest_wt - goal_wt) if latest_wt > 0 else 0.0

    cutoff_7d = pd.Timestamp(today_iso()) - timedelta(days=6)
    wk_recent = w_df[w_df["Date_dt"] >= cutoff_7d] if not w_df.empty else pd.DataFrame()
    chk_recent = c_df[c_df["Date_dt"] >= cutoff_7d] if not c_df.empty else pd.DataFrame()

    avg_cal_str = "—"
    avg_prot_str = "—"
    if not chk_recent.empty:
        valid_c = chk_recent[chk_recent["Cal_num"] > 0]["Cal_num"]
        valid_p = chk_recent[chk_recent["Prot_num"] > 0]["Prot_num"]
        if not valid_c.empty:
            avg_cal_str = f"{valid_c.mean():.0f} kcal"
        if not valid_p.empty:
            avg_prot_str = f"{valid_p.mean():.0f} g"

    open_setbacks = 0
    if not setbacks_df.empty:
        open_setbacks = int((~setbacks_df["Resolved"].apply(_is_resolved)).sum())

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        kpi_card(
            "Current Weight",
            f"{latest_wt:.1f} lb" if latest_wt > 0 else "—",
            f"{lost_so_far:+.1f} lb since start" if len(weight_rows) > 1 else "Log check-ins to track delta",
            gold=True,
        )
    with k2:
        kpi_card(
            "Remaining to Goal",
            f"{remaining:.1f} lb" if latest_wt > 0 else "—",
            f"Target: {goal_wt:.0f} lb",
            gold=False,
        )
    with k3:
        kpi_card(
            "7-Day Workouts",
            f"{len(wk_recent)}",
            f"{wk_recent['Dur_num'].sum():.0f} min logged" if not wk_recent.empty else "0 min logged",
            gold=True,
        )
    with k4:
        kpi_card(
            "7-Day Avg Intake",
            avg_prot_str,
            f"Protein • {avg_cal_str} • {open_setbacks} open setbacks",
            gold=False,
        )

    # --- Weight vs Target Chart ---
    st.markdown("#### Weight Trajectory vs. Target")
    if weight_rows.empty:
        st.info("No body weight entries yet. Save a weigh-in on Command Center to populate this chart.")
    else:
        weight_rows["Rolling_7"] = weight_rows["Weight_num"].rolling(window=7, min_periods=1).mean()
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=weight_rows["Date_dt"],
                y=weight_rows["Weight_num"],
                mode="lines+markers",
                name="Daily Weight",
                line=dict(color="#94A3B8", width=1.5),
                marker=dict(size=6, color="#E6EDF3"),
            )
        )
        fig.add_trace(
            go.Scatter(
                x=weight_rows["Date_dt"],
                y=weight_rows["Rolling_7"],
                mode="lines",
                name="7-Entry Avg",
                line=dict(color="#D4AF37", width=3),
            )
        )
        fig.add_hline(
            y=goal_wt,
            line_dash="dash",
            line_color="#4ADE80",
            annotation_text=f"Goal {goal_wt:.0f} lb",
            annotation_position="top left",
        )
        fig.update_layout(
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(22, 27, 34, 0.72)",
            margin=dict(l=10, r=10, t=28, b=10),
            height=300,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            yaxis_title="lbs",
            font=dict(color="#C9D1D9"),
        )
        fig.update_xaxes(showgrid=False)
        fig.update_yaxes(gridcolor="rgba(148, 163, 184, 0.14)")
        st.plotly_chart(fig, use_container_width=True)

        if len(weight_rows) >= 2:
            span_days = (weight_rows["Date_dt"].iloc[-1] - weight_rows["Date_dt"].iloc[0]).days
            if span_days >= 7:
                rate_per_wk = ((weight_rows["Weight_num"].iloc[-1] - weight_rows["Weight_num"].iloc[0]) / span_days) * 7.0
                if rate_per_wk < -0.05 and remaining > 0:
                    est_wks = remaining / abs(rate_per_wk)
                    st.caption(
                        f"Average pace across {span_days} days: **{rate_per_wk:.2f} lb/week** "
                        f"(rough estimate: ~{est_wks:.1f} weeks left if that pace holds)."
                    )
                else:
                    st.caption(f"Average pace across {span_days} days: **{rate_per_wk:+.2f} lb/week**.")

    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown("#### Weekly Training Minutes")
        if w_df.empty:
            st.caption("Log workouts in the next tab to see weekly volume by category.")
        else:
            wk_plot = w_df.copy()
            wk_plot["Week"] = wk_plot["Date_dt"].dt.to_period("W").apply(lambda p: p.start_time.strftime("%Y-%m-%d"))
            grp = wk_plot.groupby(["Week", "Category"], as_index=False)["Dur_num"].sum()
            fig_w = go.Figure()
            palette = ["#D4AF37", "#60A5FA", "#4ADE80", "#F87171", "#A78BFA", "#FBBF24", "#94A3B8"]
            for i, cat in enumerate(sorted(grp["Category"].astype(str).unique())):
                sub = grp[grp["Category"].astype(str) == cat]
                fig_w.add_trace(
                    go.Bar(x=sub["Week"], y=sub["Dur_num"], name=cat, marker_color=palette[i % len(palette)])
                )
            fig_w.update_layout(
                barmode="stack",
                template="plotly_dark",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(22, 27, 34, 0.72)",
                margin=dict(l=10, r=10, t=24, b=10),
                height=260,
                yaxis_title="Minutes",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                font=dict(color="#C9D1D9"),
            )
            st.plotly_chart(fig_w, use_container_width=True)

    with col_b:
        st.markdown("#### Recent Calories & Protein")
        intake = c_df[(c_df["Cal_num"] > 0) | (c_df["Prot_num"] > 0)].tail(14) if not c_df.empty else pd.DataFrame()
        if intake.empty:
            st.caption("Calories and protein entries from Daily Check-Ins will chart here.")
        else:
            fig_n = go.Figure()
            fig_n.add_trace(
                go.Bar(
                    x=intake["Date_dt"],
                    y=intake["Cal_num"],
                    name="Calories (kcal)",
                    marker_color="rgba(212, 175, 55, 0.75)",
                    yaxis="y1",
                )
            )
            fig_n.add_trace(
                go.Scatter(
                    x=intake["Date_dt"],
                    y=intake["Prot_num"],
                    name="Protein (g)",
                    mode="lines+markers",
                    line=dict(color="#60A5FA", width=2.5),
                    yaxis="y2",
                )
            )
            fig_n.update_layout(
                template="plotly_dark",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(22, 27, 34, 0.72)",
                margin=dict(l=10, r=10, t=24, b=10),
                height=260,
                yaxis=dict(title="kcal"),
                yaxis2=dict(title="g protein", overlaying="y", side="right", showgrid=False),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                font=dict(color="#C9D1D9"),
            )
            st.plotly_chart(fig_n, use_container_width=True)


def _render_log_and_history(workouts_df: pd.DataFrame) -> None:
    st.markdown("#### Log Workout")
    with st.form("fd_log_workout_form", clear_on_submit=True):
        r1c1, r1c2, r1c3 = st.columns([1.1, 1.3, 1.8])
        with r1c1:
            w_date = st.date_input("Date", value=pd.to_datetime(today_iso()).date(), key="fd_w_date")
        with r1c2:
            w_cat = st.selectbox("Category", WORKOUT_CATEGORIES, key="fd_w_cat")
        with r1c3:
            w_ex = st.text_input("Exercise / Session Name", placeholder="e.g., Bench Press, Morning 5K, Mon Basketball", key="fd_w_ex")

        r2c1, r2c2, r2c3, r2c4, r2c5 = st.columns(5)
        with r2c1:
            w_sets = st.text_input("Sets", placeholder="4", key="fd_w_sets")
        with r2c2:
            w_reps = st.text_input("Reps / Dist", placeholder="8 or 3 mi", key="fd_w_reps")
        with r2c3:
            w_load = st.text_input("Load / Pace", placeholder="185 lb or 9:15/mi", key="fd_w_load")
        with r2c4:
            w_dur = st.number_input("Duration (min)", min_value=0, max_value=360, value=30, step=5, key="fd_w_dur")
        with r2c5:
            w_rpe = st.slider("RPE (1–10)", 1, 10, 7, key="fd_w_rpe")

        r3c1, r3c2 = st.columns([1.3, 2.7])
        with r3c1:
            w_flag = st.selectbox("Setback Flag", SETBACK_FLAGS, key="fd_w_flag")
        with r3c2:
            w_notes = st.text_input("Notes", placeholder="Energy, form cues, PRs, tweaks...", key="fd_w_notes")

        mirror_setback = st.checkbox(
            "Also log flagged session to `Setbacks_Log` (when flag is not None)",
            value=True,
            key="fd_w_mirror",
        )

        if st.form_submit_button("Save Workout", type="primary", use_container_width=True):
            if not w_ex.strip():
                st.warning("Enter an exercise or session name before saving.")
            else:
                wid = make_id("WRK")
                payload = {
                    "ID": wid,
                    "Date": w_date.isoformat(),
                    "Category": w_cat,
                    "Exercise": w_ex.strip(),
                    "Sets": w_sets.strip(),
                    "Reps": w_reps.strip(),
                    "Load": w_load.strip(),
                    "Duration_Min": int(w_dur),
                    "RPE": int(w_rpe),
                    "Setback_Flag": w_flag,
                    "Notes": w_notes.strip(),
                }
                ok = append_row("Workouts", payload)
                if ok and w_flag != "None" and mirror_setback:
                    append_row(
                        "Setbacks_Log",
                        {
                            "ID": make_id("STB"),
                            "Date": w_date.isoformat(),
                            "Domain": "Injury / Pain" if "Pain" in w_flag else "Training",
                            "Issue": f"{w_ex.strip()} ({w_flag})",
                            "Root_Cause": w_notes.strip(),
                            "Recovery_Plan": "Monitor next session and adjust load if needed.",
                            "Resolved": "No",
                        },
                    )
                if ok:
                    st.toast(f"Saved {w_ex.strip()} ({wid})")
                    st.rerun()

    st.divider()
    st.markdown("#### Workout History")
    if workouts_df.empty:
        st.info("No workouts logged yet.")
        return

    f1, f2 = st.columns([1.4, 2.6])
    cats = ["All"] + sorted({v for v in workouts_df["Category"].apply(_clean_str) if v})
    with f1:
        sel_cat = st.selectbox("Filter Category", cats, key="fd_hist_cat")
    with f2:
        q = st.text_input("Search Exercise / Notes", key="fd_hist_q")

    view = workouts_df.copy()
    view["_dt"] = pd.to_datetime(view["Date"], errors="coerce")
    if sel_cat != "All":
        view = view[view["Category"].apply(_clean_str) == sel_cat]
    if q.strip():
        ql = q.strip().lower()
        view = view[view.apply(lambda r: ql in " ".join(r.astype(str)).lower(), axis=1)]

    view = view.sort_values("_dt", ascending=False).drop(columns=["_dt"])
    st.caption(f"Showing {len(view)} of {len(workouts_df)} sessions")
    st.dataframe(view, use_container_width=True, hide_index=True)

    with st.expander("Remove a mistaken workout entry"):
        opts = {}
        for _, row in view.iterrows():
            rid = _clean_str(row.get("ID", ""))
            if rid:
                lbl = f"{rid} — {_clean_str(row.get('Date', ''))} | {_clean_str(row.get('Exercise', ''))}"
                opts[lbl] = rid
        if opts:
            del_lbl = st.selectbox("Entry to remove", list(opts.keys()), key="fd_w_del_sel")
            conf = st.checkbox(f"Confirm delete `{opts[del_lbl]}`", key="fd_w_del_chk")
            if st.button("Delete Workout", disabled=not conf, key="fd_w_del_btn"):
                if delete_row_by_id("Workouts", opts[del_lbl]):
                    st.toast(f"Deleted {opts[del_lbl]}")
                    st.rerun()


def _render_nutrition_and_meals(checkins_df: pd.DataFrame) -> None:
    st.markdown("#### Daily Calorie & Protein Estimator")
    st.caption("Uses the Mifflin-St Jeor equation as an estimated starting point—adjust based on your actual 2–3 week weight trend.")

    latest_wt = 250.0
    if not checkins_df.empty:
        w = pd.to_numeric(checkins_df["Weight"], errors="coerce").dropna()
        w = w[w > 0]
        if not w.empty:
            latest_wt = float(w.iloc[-1])

    e1, e2, e3, e4 = st.columns(4)
    with e1:
        wt_lb = st.number_input("Weight (lb)", min_value=120.0, max_value=450.0, value=latest_wt, step=1.0, key="fd_calc_wt")
    with e2:
        ht_in = st.number_input("Height (in)", min_value=55, max_value=90, value=78, step=1, key="fd_calc_ht")
    with e3:
        age = st.number_input("Age", min_value=16, max_value=90, value=22, step=1, key="fd_calc_age")
    with e4:
        act_label = st.selectbox(
            "Activity Level",
            [
                "Light (1.375 — 1–3 workouts/wk)",
                "Moderate (1.55 — 3–5 workouts/wk)",
                "Active (1.725 — heavy sports/cardio)",
            ],
            index=1,
            key="fd_calc_act",
        )

    act_mult = 1.375 if act_label.startswith("Light") else (1.55 if act_label.startswith("Moderate") else 1.725)
    deficit = st.slider("Daily Deficit (kcal)", min_value=250, max_value=1000, value=500, step=50, key="fd_calc_def")

    wt_kg = wt_lb * 0.45359237
    ht_cm = ht_in * 2.54
    bmr = (10.0 * wt_kg) + (6.25 * ht_cm) - (5.0 * age) + 5.0
    tdee = bmr * act_mult
    target_kcal = max(1600.0, tdee - deficit)
    est_loss_wk = (deficit * 7.0) / 3500.0
    # Protein heuristic anchored near goal weight (0.8-1.0 g per lb of ~210 lb goal)
    prot_low, prot_high = 170, 210

    m1, m2, m3, m4 = st.columns(4)
    with m1:
        kpi_card("Est. BMR", f"{bmr:.0f} kcal", "At rest", gold=False)
    with m2:
        kpi_card("Est. Maintenance", f"{tdee:.0f} kcal", f"Factor {act_mult}", gold=False)
    with m3:
        kpi_card("Daily Cut Target", f"{target_kcal:.0f} kcal", f"~{est_loss_wk:.1f} lb/wk theoretical", gold=True)
    with m4:
        kpi_card("Protein Range", f"{prot_low}–{prot_high} g", "Preserves lean mass on a cut", gold=True)

    st.divider()
    hl, hr = st.columns([3.5, 1.2])
    with hl:
        st.markdown("#### Blackstone Griddle Meal Idea")
        st.caption("Hot cooked meals built around reusable pantry staples and your Spice & Tea Exchange blends.")
    with hr:
        if st.button("Spin Meal Idea", key="fd_meal_spin", use_container_width=True):
            st.session_state["fd_meal_seed"] = st.session_state.get("fd_meal_seed", 0) + 1

    seed = st.session_state.get("fd_meal_seed", 0)
    rng = random.Random(f"meal-{today_iso()}-{seed}")
    picked = rng.choice(MEAL_TEMPLATES)

    ings_html = "".join(f"<li>{html.escape(i)}</li>" for i in picked["ingredients"])
    st.markdown(
        f'<div class="card">'
        f'<div class="card-label">{html.escape(picked["style"])} • {html.escape(picked["protein"])}</div>'
        f'<div style="font-size:1.25rem;font-weight:700;color:#F3E5AB;margin:4px 0 8px 0;">{html.escape(picked["name"])}</div>'
        f'<div style="font-size:0.88rem;color:#D4AF37;margin-bottom:8px;">Seasoning: {html.escape(picked["spice"])}</div>'
        f'<ul style="margin:0 0 8px 18px;color:#E6EDF3;font-size:0.92rem;">{ings_html}</ul>'
        f'<div style="color:#C9D1D9;font-size:0.9rem;"><b>Method:</b> {html.escape(picked["steps"])}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    with st.expander("Browse all 8 rotation meals"):
        rows = [
            {"Meal": m["name"], "Spice Blend": m["spice"], "Protein": m["protein"], "Type": m["style"]}
            for m in MEAL_TEMPLATES
        ]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def _render_workout_generator() -> None:
    st.markdown("#### Session Generator")
    st.caption("Pick a focus or spin a random session, then log it to `Workouts` in one click.")

    g1, g2 = st.columns([2.2, 1])
    names = list(WORKOUT_TEMPLATES.keys())
    with g1:
        chosen = st.selectbox("Session Template", names, key="fd_gen_pick")
    with g2:
        st.write("")
        st.write("")
        if st.button("Randomize", key="fd_gen_rand", use_container_width=True):
            st.session_state["fd_gen_seed"] = st.session_state.get("fd_gen_seed", 0) + 1
            rng = random.Random(st.session_state["fd_gen_seed"])
            st.session_state["fd_gen_override"] = rng.choice(names)
            st.rerun()

    if "fd_gen_override" in st.session_state:
        chosen = st.session_state.pop("fd_gen_override")

    tpl = WORKOUT_TEMPLATES[chosen]
    st.markdown(
        f'<div class="card">'
        f'<div class="card-label">{html.escape(tpl["category"])} • ~{tpl["duration_min"]} min</div>'
        f'<div style="font-size:1.25rem;font-weight:700;color:#F3E5AB;margin:4px 0;">{html.escape(chosen)}</div>'
        f'<div style="color:#C9D1D9;font-size:0.9rem;">{html.escape(tpl["summary"])}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    block_df = pd.DataFrame(tpl["blocks"], columns=["Movement / Block", "Sets / Rounds", "Reps / Duration", "Cue / Load"])
    st.dataframe(block_df, use_container_width=True, hide_index=True)

    c1, c2 = st.columns([1.2, 2.8])
    with c1:
        gen_rpe = st.slider("Actual RPE", 1, 10, 7, key="fd_gen_rpe")
    with c2:
        gen_notes = st.text_input("Completion Notes", placeholder="How it felt, weights used, splits...", key="fd_gen_notes")

    if st.button("Log This Session as Completed", type="primary", use_container_width=True, key="fd_gen_save"):
        payload = {
            "ID": make_id("WRK"),
            "Date": today_iso(),
            "Category": tpl["category"],
            "Exercise": chosen,
            "Sets": str(len(tpl["blocks"])),
            "Reps": "Template",
            "Load": "See notes",
            "Duration_Min": int(tpl["duration_min"]),
            "RPE": int(gen_rpe),
            "Setback_Flag": "None",
            "Notes": gen_notes.strip(),
        }
        if append_row("Workouts", payload):
            st.toast(f"Logged {chosen}")
            st.rerun()


def _render_setbacks_tab(setbacks_df: pd.DataFrame) -> None:
    st.markdown("#### Log a Setback")
    with st.form("fd_setback_form", clear_on_submit=True):
        s1, s2 = st.columns([1, 1.4])
        with s1:
            sb_date = st.date_input("Date", value=pd.to_datetime(today_iso()).date(), key="fd_sb_date")
        with s2:
            sb_domain = st.selectbox("Domain", SETBACK_DOMAINS, key="fd_sb_dom")
        sb_issue = st.text_input("Issue", placeholder="e.g., Right knee tightness after Monday basketball", key="fd_sb_iss")
        sb_root = st.text_input("Root Cause (if known)", placeholder="Skipped warmup, poor sleep, high volume...", key="fd_sb_root")
        sb_plan = st.text_area("Recovery Plan", placeholder="Swap running for stationary bike 48h, stretch hips/calves daily...", key="fd_sb_plan")

        if st.form_submit_button("Add Setback", type="primary", use_container_width=True):
            if not sb_issue.strip():
                st.warning("Describe the issue before saving.")
            else:
                payload = {
                    "ID": make_id("STB"),
                    "Date": sb_date.isoformat(),
                    "Domain": sb_domain,
                    "Issue": sb_issue.strip(),
                    "Root_Cause": sb_root.strip(),
                    "Recovery_Plan": sb_plan.strip(),
                    "Resolved": "No",
                }
                if append_row("Setbacks_Log", payload):
                    st.toast("Setback logged.")
                    st.rerun()

    st.divider()
    st.markdown("#### Active & Past Setbacks")
    if setbacks_df.empty:
        st.success("No setbacks logged.")
        return

    filt = st.radio("View", ["Open Only", "Resolved Only", "All"], horizontal=True, key="fd_sb_filt")
    view = setbacks_df.copy()
    view["_resolved"] = view["Resolved"].apply(_is_resolved)
    if filt == "Open Only":
        view = view[~view["_resolved"]]
    elif filt == "Resolved Only":
        view = view[view["_resolved"]]

    if view.empty:
        st.info(f"No setbacks under '{filt}'.")
        return

    for _, row in view.iloc[::-1].iterrows():
        sid = _clean_str(row.get("ID", ""))
        resolved = bool(row["_resolved"])
        badge = "RESOLVED" if resolved else "OPEN"
        color = "#4ADE80" if resolved else "#FBBF24"
        st.markdown(
            f'<div class="card-slate">'
            f'<div style="font-size:0.74rem;letter-spacing:0.08em;color:{color};font-weight:700;">'
            f'{badge} • {html.escape(_clean_str(row.get("Domain", "")))} • {html.escape(_clean_str(row.get("Date", "")))}</div>'
            f'<div style="font-size:1.05rem;font-weight:700;color:#F8FAFC;margin:4px 0;">{html.escape(_clean_str(row.get("Issue", "")))}</div>'
            f'<div style="font-size:0.86rem;color:#9BA7B4;"><b>Cause:</b> {html.escape(_clean_str(row.get("Root_Cause", "")) or "—")}</div>'
            f'<div style="font-size:0.86rem;color:#C9D1D9;"><b>Plan:</b> {html.escape(_clean_str(row.get("Recovery_Plan", "")) or "—")}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )
        b1, b2, _ = st.columns([1.1, 1, 3])
        with b1:
            if not resolved:
                if st.button("Mark Resolved", key=f"fd_sb_res_{sid}", use_container_width=True):
                    if update_row_by_id("Setbacks_Log", sid, {"Resolved": "Yes"}):
                        st.toast(f"Resolved {sid}")
                        st.rerun()
            else:
                if st.button("Reopen", key=f"fd_sb_re_{sid}", use_container_width=True):
                    if update_row_by_id("Setbacks_Log", sid, {"Resolved": "No"}):
                        st.toast(f"Reopened {sid}")
                        st.rerun()
        with b2:
            if st.button("Delete", key=f"fd_sb_del_{sid}", use_container_width=True):
                if delete_row_by_id("Setbacks_Log", sid):
                    st.toast(f"Deleted {sid}")
                    st.rerun()


def render_fitness_and_diet() -> None:
    h_l, h_r = st.columns([4, 1])
    with h_l:
        st.subheader("Fitness, Diet & Setbacks")
        st.caption("Cut tracking, workouts, Blackstone griddle meal rotation, generators, and recovery log.")
    with h_r:
        if st.button("Refresh", key="fd_refresh_btn", use_container_width=True):
            clear_sheet_cache()
            st.rerun()

    checkins_df = load_sheet_cached("Daily_Checkins")
    workouts_df = load_sheet_cached("Workouts")
    setbacks_df = load_sheet_cached("Setbacks_Log")

    t_over, t_log, t_nut, t_gen, t_sb = st.tabs([
        "Overview",
        "Log & History",
        "Nutrition & Meals",
        "Workout Generator",
        "Setbacks Log",
    ])

    with t_over:
        _render_overview(checkins_df, workouts_df, setbacks_df)
    with t_log:
        _render_log_and_history(workouts_df)
    with t_nut:
        _render_nutrition_and_meals(checkins_df)
    with t_gen:
        _render_workout_generator()
    with t_sb:
        _render_setbacks_tab(setbacks_df)
