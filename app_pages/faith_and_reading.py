import html
import random
import re
import pandas as pd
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


MEMORIZED_STATUSES = ["Not Started", "In Progress", "Reviewing", "Memorized"]

SOURCE_PRESETS = [
    "(Custom / enter below)",
    "Scripture",
    "Westminster Shorter Catechism",
    "Westminster Larger Catechism",
    "Westminster Confession of Faith",
    "Apostles' Creed",
    "Nicene Creed",
    "Augustine of Hippo",
    "John Calvin",
    "John Owen",
    "Jonathan Edwards",
    "B.B. Warfield",
    "J. Gresham Machen",
    "Herman Bavinck",
]

DAILY_STUDY_PROMPTS = [
    {
        "passage": "Psalm 1",
        "standard": "Westminster Shorter Catechism, Q. 1 (Chief End of Man)",
        "focus": "Purpose & Delight",
        "question": "What competes for your steady attention this week, and what one habit helps anchor your day in gratitude and focus?",
    },
    {
        "passage": "Psalm 19:7–14",
        "standard": "Westminster Shorter Catechism, Q. 2 (Rule of Faith and Life)",
        "focus": "Guidance & Integrity",
        "question": "Where are you tempted to trust impulse or trend over steady conviction right now?",
    },
    {
        "passage": "Proverbs 3:1–12",
        "standard": "Westminster Shorter Catechism, Q. 3 (What Scriptures Teach)",
        "focus": "Wisdom & Correction",
        "question": "Identify one recent setback or correction and note what it is teaching you about trust and humility.",
    },
    {
        "passage": "Romans 8:1–17",
        "standard": "Westminster Shorter Catechism, Q. 33 & Q. 34 (Justification & Adoption)",
        "focus": "Assurance & Identity",
        "question": "How does standing in grace free you from anxiety over performance and comparison today?",
    },
    {
        "passage": "Romans 8:28–39",
        "standard": "Westminster Shorter Catechism, Q. 7 & Q. 11 (Decrees & Providence)",
        "focus": "Providence & Endurance",
        "question": "List one uncertainty you cannot control this month and write a brief prayer entrusting it plainly.",
    },
    {
        "passage": "Romans 12:1–8",
        "standard": "Westminster Shorter Catechism, Q. 35 (Sanctification)",
        "focus": "Daily Stewardship",
        "question": "What specific way can you use your energy, skills, or time to serve someone else today?",
    },
    {
        "passage": "Ephesians 2:1–10",
        "standard": "Westminster Shorter Catechism, Q. 86 (Faith)",
        "focus": "Grace & Good Works",
        "question": "In what area do you need to rest in finished work before taking your next practical step?",
    },
    {
        "passage": "Philippians 2:1–11",
        "standard": "Westminster Shorter Catechism, Q. 21 (The Redeemer)",
        "focus": "Humility",
        "question": "Where is one place in your home, work, or friendships where choosing humility over winning would change the tone?",
    },
    {
        "passage": "Colossians 3:1–17",
        "standard": "Westminster Shorter Catechism, Q. 39 (Obedience)",
        "focus": "Putting Off / Putting On",
        "question": "Name one habit to lay aside today and one concrete habit to put in its place.",
    },
    {
        "passage": "Hebrews 12:1–13",
        "standard": "Westminster Shorter Catechism, Q. 36 (Benefits in This Life)",
        "focus": "Discipline & Perseverance",
        "question": "What long-horizon effort feels slow right now, and how do you stay steady through it?",
    },
    {
        "passage": "Psalm 46",
        "standard": "Westminster Shorter Catechism, Q. 4 (What God Is)",
        "focus": "Stillness & Confidence",
        "question": "Write down the loudest source of noise in your week and practice ten minutes of quiet reading before screens.",
    },
    {
        "passage": "James 1:2–12",
        "standard": "Westminster Shorter Catechism, Q. 87 & Q. 98 (Repentance & Prayer)",
        "focus": "Wisdom Under Trial",
        "question": "What specific decision or conversation ahead needs patient wisdom rather than a quick reaction?",
    },
    {
        "passage": "Psalm 119:1–16",
        "standard": "Apostles' & Nicene Creeds (Core Confession)",
        "focus": "Memorization & Meditation",
        "question": "Pick one short passage or phrase to review three times today and summarize it in a single sentence.",
    },
    {
        "passage": "Matthew 6:5–15",
        "standard": "Westminster Shorter Catechism, Q. 100 (Lord's Prayer Preface)",
        "focus": "Prayer",
        "question": "Outline a short, direct prayer covering praise, confession, gratitude, and two people you want to pray for.",
    },
]


def _clean_str(val) -> str:
    if val is None or pd.isna(val):
        return ""
    s = str(val).strip()
    return "" if s.lower() == "nan" else s


def _to_int(val, default: int = 0) -> int:
    try:
        if val is None or pd.isna(val) or str(val).strip() == "":
            return default
        return int(round(float(val)))
    except (ValueError, TypeError):
        return default


def _is_memorized(val) -> bool:
    return _clean_str(val).lower() in {"memorized", "mastered", "complete", "yes"}


def _first_letter_hint(text: str) -> str:
    return re.sub(
        r"([A-Za-z])([A-Za-z']*)",
        lambda m: m.group(1) + ("_" * len(m.group(2))),
        text,
    )


def _cloze_mask(text: str, hide_pct: int, seed_key: str) -> str:
    if hide_pct <= 0:
        return text
    if hide_pct >= 100:
        return re.sub(r"[A-Za-z']+", lambda m: "_" * len(m.group(0)), text)
    rng = random.Random(seed_key)

    def _repl(match):
        word = match.group(0)
        if len(word) <= 1:
            return word
        return "_" * len(word) if rng.random() < (hide_pct / 100.0) else word

    return re.sub(r"[A-Za-z']+", _repl, text)


def _render_safe_pre_text(text: str) -> str:
    # Escape HTML and encode underscores so Markdown never turns blanks into italics
    return html.escape(text).replace("_", "&#95;").replace("\n", "<br>")


def _pick_daily_prompt() -> dict:
    seed = st.session_state.get("fr_prompt_seed", 0)
    rng = random.Random(f"prompt-{today_iso()}-{seed}")
    return rng.choice(DAILY_STUDY_PROMPTS)


def _render_overview(faith_df: pd.DataFrame, library_df: pd.DataFrame, notes_df: pd.DataFrame) -> None:
    total_entries = len(faith_df)
    mem_count = 0
    review_count = 0
    in_prog_count = 0

    if not faith_df.empty:
        statuses = faith_df["Memorized_Status"].apply(_clean_str).str.lower()
        mem_count = int(statuses.isin({"memorized", "mastered", "complete", "yes"}).sum())
        review_count = int((statuses == "reviewing").sum())
        in_prog_count = int((statuses == "in progress").sum())

    reading_now = 0
    if not library_df.empty:
        reading_now = int((library_df["Status"].apply(_clean_str).str.lower() == "reading").sum())

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        kpi_card("Journal Entries", str(total_entries), "Saved in Faith_Journal", gold=True)
    with k2:
        kpi_card("Memorized", str(mem_count), f"{review_count} reviewing", gold=False)
    with k3:
        kpi_card("In Progress", str(in_prog_count), "Active memory queue", gold=True)
    with k4:
        kpi_card("Reading Now", f"{reading_now} books", f"{len(notes_df)} total book notes", gold=False)

    st.markdown("")
    p_l, p_r = st.columns([4, 1.1])
    with p_l:
        st.markdown("#### Daily Study & Reflection Prompt")
    with p_r:
        if st.button("Another Prompt", key="fr_next_prompt", use_container_width=True):
            st.session_state["fr_prompt_seed"] = st.session_state.get("fr_prompt_seed", 0) + 1
            st.rerun()

    prompt = _pick_daily_prompt()
    st.markdown(
        f'<div class="card">'
        f'<div class="card-label">{html.escape(prompt["focus"])}</div>'
        f'<div style="font-size:1.22rem;font-weight:700;color:#F3E5AB;margin:4px 0 6px 0;">'
        f'{html.escape(prompt["passage"])}</div>'
        f'<div style="font-size:0.88rem;color:#D4AF37;margin-bottom:8px;">'
        f'Standard / Topic: {html.escape(prompt["standard"])}</div>'
        f'<div style="font-size:0.95rem;color:#E6EDF3;line-height:1.5;">'
        f'{html.escape(prompt["question"])}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    if st.button("Prefill 'Log Study Entry' With This Reference", key="fr_prefill_prompt"):
        st.session_state["fr_prefill_passage"] = prompt["passage"]
        st.session_state["fr_prefill_theologian"] = prompt["standard"]
        st.toast("Prefilled! Switch to the 'Log Study Entry' tab to write your notes.")

    st.divider()
    st.markdown("#### Recent Journal Entries")
    if faith_df.empty:
        st.info("No entries yet. Use **Log Study Entry** to save your first passage, quote, or reflection.")
        return

    recent = faith_df.copy()
    recent["_dt"] = pd.to_datetime(recent["Date"], errors="coerce")
    recent = recent.sort_values("_dt", ascending=False).head(5)

    for _, row in recent.iterrows():
        passage = _clean_str(row.get("Passage", "")) or "Untitled Study Note"
        theol = _clean_str(row.get("Theologian", ""))
        dt_str = _clean_str(row.get("Date", ""))
        status = _clean_str(row.get("Memorized_Status", "")) or "Not Started"
        refl = _clean_str(row.get("Reflection", ""))
        short_refl = refl if len(refl) <= 180 else refl[:180] + "…"
        meta_parts = [p for p in [dt_str, theol, status] if p]
        meta_line = " • ".join(meta_parts)

        st.markdown(
            f'<div class="card-slate">'
            f'<div class="card-label">{html.escape(meta_line)}</div>'
            f'<div style="font-size:1.05rem;font-weight:700;color:#F8FAFC;margin:2px 0 4px 0;">{html.escape(passage)}</div>'
            f'<div style="font-size:0.9rem;color:#C9D1D9;">{html.escape(short_refl) if short_refl else "—"}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )


def _render_log_form() -> None:
    st.markdown("#### Log Study Entry")
    st.caption("Save a Scripture reference, catechism topic, quote from your own reading, or reflection into `Faith_Journal`.")

    default_passage = st.session_state.get("fr_prefill_passage", "")
    default_theol = st.session_state.get("fr_prefill_theologian", "")

    preset_pick = st.selectbox("Quick Source Preset (optional)", SOURCE_PRESETS, key="fr_src_preset")
    suggested_theol = default_theol
    if preset_pick != SOURCE_PRESETS[0] and not default_theol:
        suggested_theol = preset_pick
    elif preset_pick != SOURCE_PRESETS[0] and preset_pick != default_theol:
        suggested_theol = preset_pick

    form_tag = f"{hash((default_passage, suggested_theol)) & 0xFFFF}"
    with st.form(f"fr_log_form_{form_tag}"):
        c1, c2, c3 = st.columns([1.1, 1.8, 1.2])
        with c1:
            e_date = st.date_input("Date", value=pd.to_datetime(today_iso()).date(), key=f"fr_date_{form_tag}")
        with c2:
            e_passage = st.text_input(
                "Passage / Topic / Question",
                value=default_passage,
                placeholder="e.g., Romans 8:1–4 or WSC Q. 1",
                key=f"fr_pass_{form_tag}",
            )
        with c3:
            e_status = st.selectbox("Memorization Status", MEMORIZED_STATUSES, key=f"fr_stat_{form_tag}")

        e_theol = st.text_input(
            "Theologian / Source",
            value=suggested_theol,
            placeholder="e.g., Scripture, John Calvin — Institutes, Augustine",
            key=f"fr_theol_{form_tag}",
        )
        e_quote = st.text_area(
            "Quote / Passage Text (used by Memorization Drill & Command Center)",
            height=110,
            placeholder="Paste or type the verse/excerpt you want to remember...",
            key=f"fr_quote_{form_tag}",
        )
        e_refl = st.text_area(
            "Reflection / Application",
            height=120,
            placeholder="Key insight, takeaway, prayer, or practical step...",
            key=f"fr_refl_{form_tag}",
        )

        if st.form_submit_button("Save Entry", type="primary", use_container_width=True):
            if not (e_passage.strip() or e_quote.strip() or e_refl.strip()):
                st.warning("Fill in at least a passage, quote, or reflection before saving.")
            else:
                eid = make_id("FTH")
                payload = {
                    "ID": eid,
                    "Date": e_date.isoformat(),
                    "Passage": e_passage.strip(),
                    "Theologian": e_theol.strip(),
                    "Quote": e_quote.strip(),
                    "Reflection": e_refl.strip(),
                    "Memorized_Status": e_status,
                }
                if append_row("Faith_Journal", payload):
                    st.session_state.pop("fr_prefill_passage", None)
                    st.session_state.pop("fr_prefill_theologian", None)
                    st.toast(f"Saved {eid} to Faith_Journal")
                    st.rerun()


def _render_archive(faith_df: pd.DataFrame) -> None:
    st.markdown("#### Journal Archive")
    if faith_df.empty:
        st.info("No entries logged in `Faith_Journal` yet.")
        return

    f1, f2, f3 = st.columns([1.8, 1.3, 1.2])
    with f1:
        q = st.text_input("Search passage, author, quote, or reflection", key="fr_arch_q")
    with f2:
        all_sources = ["All"] + sorted({v for v in faith_df["Theologian"].apply(_clean_str) if v})
        sel_src = st.selectbox("Source / Theologian", all_sources, key="fr_arch_src")
    with f3:
        all_stats = ["All"] + sorted(set(MEMORIZED_STATUSES) | {v for v in faith_df["Memorized_Status"].apply(_clean_str) if v})
        sel_stat = st.selectbox("Status", all_stats, key="fr_arch_stat")

    view = faith_df.copy()
    view["_dt"] = pd.to_datetime(view["Date"], errors="coerce")
    if sel_src != "All":
        view = view[view["Theologian"].apply(_clean_str) == sel_src]
    if sel_stat != "All":
        view = view[view["Memorized_Status"].apply(_clean_str) == sel_stat]
    if q.strip():
        ql = q.strip().lower()
        view = view[view.apply(lambda r: ql in " ".join(r.astype(str)).lower(), axis=1)]

    view = view.sort_values("_dt", ascending=False).drop(columns=["_dt"])
    top_c1, top_c2 = st.columns([3, 1])
    with top_c1:
        st.caption(f"Showing {len(view)} of {len(faith_df)} entries")
    with top_c2:
        table_mode = st.toggle("Table View", value=False, key="fr_arch_tbl")

    if view.empty:
        st.info("No entries match your filters.")
        return

    if table_mode:
        st.dataframe(view, use_container_width=True, hide_index=True)
    else:
        for _, row in view.iterrows():
            eid = _clean_str(row.get("ID", ""))
            dt_str = _clean_str(row.get("Date", ""))
            passage = _clean_str(row.get("Passage", "")) or "Untitled"
            theol = _clean_str(row.get("Theologian", ""))
            status = _clean_str(row.get("Memorized_Status", "")) or "Not Started"
            quote = _clean_str(row.get("Quote", ""))
            refl = _clean_str(row.get("Reflection", ""))

            badge_color = "#4ADE80" if _is_memorized(status) else ("#FBBF24" if status.lower() in {"reviewing", "in progress"} else "#9BA7B4")
            quote_html = (
                f'<div class="quote-box" style="margin:8px 0;">{_render_safe_pre_text(quote)}</div>'
                if quote else ""
            )
            refl_html = (
                f'<div style="font-size:0.92rem;color:#C9D1D9;margin-top:6px;"><b>Reflection:</b> {_render_safe_pre_text(refl)}</div>'
                if refl else ""
            )
            meta_right = f" • {html.escape(theol)}" if theol else ""
            st.markdown(
                f'<div class="card-slate">'
                f'<div style="font-size:0.74rem;letter-spacing:0.08em;color:{badge_color};font-weight:700;">'
                f'{html.escape(status.upper())} • {html.escape(dt_str)}{meta_right} • {html.escape(eid)}</div>'
                f'<div style="font-size:1.1rem;font-weight:700;color:#F3E5AB;margin:4px 0;">{html.escape(passage)}</div>'
                f'{quote_html}{refl_html}'
                f'</div>',
                unsafe_allow_html=True,
            )

    with st.expander("Edit or Delete an Entry"):
        opts = {}
        for _, row in view.iterrows():
            rid = _clean_str(row.get("ID", ""))
            if rid:
                lbl = f"{rid} — {_clean_str(row.get('Passage', '')) or _clean_str(row.get('Theologian', '')) or _clean_str(row.get('Date', ''))}"
                opts[lbl] = row
        if opts:
            pick_lbl = st.selectbox("Select Entry", list(opts.keys()), key="fr_edit_sel")
            sel = opts[pick_lbl]
            sel_id = _clean_str(sel.get("ID", ""))
            cur_stat = _clean_str(sel.get("Memorized_Status", "")) or "Not Started"
            stat_list = MEMORIZED_STATUSES if cur_stat in MEMORIZED_STATUSES else [cur_stat] + MEMORIZED_STATUSES

            with st.form(f"fr_edit_form_{sel_id}"):
                ed_p = st.text_input("Passage / Topic", value=_clean_str(sel.get("Passage", "")), key=f"fr_ep_{sel_id}")
                ed_t = st.text_input("Theologian / Source", value=_clean_str(sel.get("Theologian", "")), key=f"fr_et_{sel_id}")
                ed_s = st.selectbox("Memorization Status", stat_list, index=stat_list.index(cur_stat), key=f"fr_es_{sel_id}")
                ed_q = st.text_area("Quote / Text", value=_clean_str(sel.get("Quote", "")), height=100, key=f"fr_eq_{sel_id}")
                ed_r = st.text_area("Reflection", value=_clean_str(sel.get("Reflection", "")), height=100, key=f"fr_er_{sel_id}")
                if st.form_submit_button("Save Changes", type="primary", use_container_width=True):
                    if update_row_by_id(
                        "Faith_Journal",
                        sel_id,
                        {
                            "Passage": ed_p.strip(),
                            "Theologian": ed_t.strip(),
                            "Memorized_Status": ed_s,
                            "Quote": ed_q.strip(),
                            "Reflection": ed_r.strip(),
                        },
                    ):
                        st.toast(f"Updated {sel_id}")
                        st.rerun()

            conf_del = st.checkbox(f"Confirm permanent delete of `{sel_id}`", key=f"fr_del_chk_{sel_id}")
            if st.button("Delete Entry", disabled=not conf_del, key=f"fr_del_btn_{sel_id}"):
                if delete_row_by_id("Faith_Journal", sel_id):
                    st.toast(f"Deleted {sel_id}")
                    st.rerun()


def _render_memorization_drill(faith_df: pd.DataFrame) -> None:
    st.markdown("#### Memorization Drill")
    st.caption("Practices entries in `Faith_Journal` that contain text in the **Quote** field.")

    if faith_df.empty:
        st.info("Log entries with text in the **Quote** field first, then practice them here.")
        return

    with_text = faith_df[faith_df["Quote"].apply(_clean_str) != ""].copy()
    if with_text.empty:
        st.info("None of your journal entries contain Quote text yet. Add text to an entry to unlock flashcard drills.")
        return

    scope = st.radio(
        "Deck Filter",
        ["Active Queue (In Progress / Reviewing)", "Memorized Only", "All With Text"],
        horizontal=True,
        key="fr_drill_scope",
    )

    if scope.startswith("Active"):
        pool = with_text[with_text["Memorized_Status"].apply(_clean_str).str.lower().isin({"in progress", "reviewing"})]
    elif scope.startswith("Memorized"):
        pool = with_text[with_text["Memorized_Status"].apply(_is_memorized)]
    else:
        pool = with_text

    if pool.empty:
        st.warning("No entries match that deck filter. Switch to **All With Text** or update an entry's status.")
        return

    records = pool.reset_index(drop=True)
    if "fr_drill_idx" not in st.session_state:
        st.session_state["fr_drill_idx"] = 0
    if "fr_drill_reveal" not in st.session_state:
        st.session_state["fr_drill_reveal"] = False
    if "fr_drill_seed" not in st.session_state:
        st.session_state["fr_drill_seed"] = 1

    idx = st.session_state["fr_drill_idx"] % len(records)
    cur = records.iloc[idx]
    cur_id = _clean_str(cur.get("ID", ""))
    cur_pass = _clean_str(cur.get("Passage", "")) or "Saved Excerpt"
    cur_theol = _clean_str(cur.get("Theologian", ""))
    cur_stat = _clean_str(cur.get("Memorized_Status", "")) or "Not Started"
    cur_text = _clean_str(cur.get("Quote", ""))

    nav1, nav2, nav3 = st.columns([1, 2.2, 1])
    with nav1:
        if st.button("← Previous", key="fr_d_prev", use_container_width=True):
            st.session_state["fr_drill_idx"] = (idx - 1) % len(records)
            st.session_state["fr_drill_reveal"] = False
            st.rerun()
    with nav2:
        st.markdown(f"<div style='text-align:center;color:#9BA7B4;padding-top:8px;'>Card <b>{idx + 1}</b> of <b>{len(records)}</b> • Status: <b>{html.escape(cur_stat)}</b></div>", unsafe_allow_html=True)
    with nav3:
        if st.button("Next →", key="fr_d_next", use_container_width=True):
            st.session_state["fr_drill_idx"] = (idx + 1) % len(records)
            st.session_state["fr_drill_reveal"] = False
            st.rerun()

    m1, m2 = st.columns([1.8, 1.5])
    with m1:
        mode = st.radio("Cue Mode", ["First-Letter Hint", "Fill-in-the-Blank", "Reference Only"], horizontal=True, key="fr_d_mode")
    with m2:
        hide_pct = st.slider("Blank % (Fill-in mode)", 20, 90, 50, step=10, key="fr_d_pct") if mode == "Fill-in-the-Blank" else 50

    if st.session_state["fr_drill_reveal"]:
        shown = cur_text
        label = "FULL TEXT"
    elif mode == "First-Letter Hint":
        shown = _first_letter_hint(cur_text)
        label = "FIRST-LETTER HINT"
    elif mode == "Fill-in-the-Blank":
        shown = _cloze_mask(cur_text, hide_pct, f"{cur_id}-{st.session_state['fr_drill_seed']}-{hide_pct}")
        label = f"FILL-IN-THE-BLANK ({hide_pct}%)"
    else:
        shown = "(Recite from memory, then click Reveal)"
        label = "REFERENCE ONLY"

    src_line = f" — {html.escape(cur_theol)}" if cur_theol else ""
    st.markdown(
        f'<div class="card">'
        f'<div class="card-label">{html.escape(label)}</div>'
        f'<div style="font-size:1.18rem;font-weight:700;color:#F3E5AB;margin:4px 0 10px 0;">'
        f'{html.escape(cur_pass)}{src_line}</div>'
        f'<div style="font-family:monospace;font-size:0.98rem;line-height:1.65;color:#E6EDF3;'
        f'background:rgba(13,17,23,0.7);padding:12px 14px;border-radius:8px;">'
        f'{_render_safe_pre_text(shown)}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    a1, a2, a3, a4 = st.columns(4)
    with a1:
        rev_label = "Hide Text" if st.session_state["fr_drill_reveal"] else "Reveal Full Text"
        if st.button(rev_label, key="fr_d_rev", use_container_width=True):
            st.session_state["fr_drill_reveal"] = not st.session_state["fr_drill_reveal"]
            st.rerun()
    with a2:
        if st.button("Reshuffle Blanks", key="fr_d_shuf", use_container_width=True):
            st.session_state["fr_drill_seed"] += 1
            st.rerun()
    with a3:
        if st.button("Mark Reviewing", key="fr_d_mark_rev", use_container_width=True):
            if update_row_by_id("Faith_Journal", cur_id, {"Memorized_Status": "Reviewing"}):
                st.toast(f"{cur_pass} → Reviewing")
                st.rerun()
    with a4:
        if st.button("Mark Memorized", type="primary", key="fr_d_mark_mem", use_container_width=True):
            if update_row_by_id("Faith_Journal", cur_id, {"Memorized_Status": "Memorized"}):
                st.toast(f"{cur_pass} → Memorized")
                st.rerun()


def _render_reading_snapshot(library_df: pd.DataFrame, notes_df: pd.DataFrame) -> None:
    st.markdown("#### Currently Reading")
    st.caption("Quick progress update synced with your `Library` tab. Full catalog, ISBN lookup, and shelf management arrive in `library.py`.")

    if library_df.empty:
        st.info("Your `Library` tab is still empty. Add books once Step 3 (`library.py`) is in place, or enter a row via Admin Console.")
        return

    reading_df = library_df[library_df["Status"].apply(_clean_str).str.lower() == "reading"].copy()
    if reading_df.empty:
        st.info(f"{len(library_df)} book(s) in `Library`, but none currently marked `Reading`.")
    else:
        for _, brow in reading_df.iterrows():
            bid = _clean_str(brow.get("Book_ID", ""))
            title = _clean_str(brow.get("Title", "Untitled"))
            author = _clean_str(brow.get("Author", ""))
            pages = max(0, _to_int(brow.get("Pages"), 0))
            curr = max(0, _to_int(brow.get("Current_Page"), 0))
            pct = min(1.0, curr / pages) if pages > 0 else 0.0

            st.markdown(f"**{title}**" + (f" — *{author}*" if author else ""))
            st.progress(pct, text=f"Page {curr} of {pages} ({int(pct * 100)}%)" if pages > 0 else f"Page {curr}")

            c1, c2, c3 = st.columns([1.2, 1.1, 1.1])
            with c1:
                new_pg = st.number_input("Update page", min_value=0, max_value=max(pages, 5000), value=curr, step=1, key=f"fr_pg_{bid}_{curr}", label_visibility="collapsed")
            with c2:
                if st.button("Save Page", key=f"fr_pg_save_{bid}", use_container_width=True):
                    if update_row_by_id("Library", bid, {"Current_Page": int(new_pg)}):
                        st.toast(f"Saved page {int(new_pg)} for {title}")
                        st.rerun()
            with c3:
                if st.button("Mark Finished", key=f"fr_pg_fin_{bid}", use_container_width=True):
                    updates = {"Status": "Finished", "Date_Finished": today_iso()}
                    if pages > 0:
                        updates["Current_Page"] = pages
                    if update_row_by_id("Library", bid, updates):
                        st.toast(f"Finished {title}!")
                        st.rerun()
            st.markdown("---")

    st.markdown("#### Recent Book Notes")
    if notes_df.empty:
        st.caption("No commonplace notes logged in `Book_Notes` yet.")
        return

    title_map = {
        _clean_str(r.get("Book_ID", "")): _clean_str(r.get("Title", "Untitled"))
        for _, r in library_df.iterrows()
        if _clean_str(r.get("Book_ID", ""))
    }
    nq = st.text_input("Search book notes", key="fr_notes_q")
    nview = notes_df.copy()
    if nq.strip():
        ql = nq.strip().lower()
        nview = nview[nview.apply(lambda r: ql in " ".join(r.astype(str)).lower(), axis=1)]

    for _, nrow in nview.iloc[::-1].head(8).iterrows():
        btitle = title_map.get(_clean_str(nrow.get("Book_ID", "")), "Personal Library")
        pref = _clean_str(nrow.get("Page_Ref", ""))
        ntype = _clean_str(nrow.get("Type", "Note"))
        content = _clean_str(nrow.get("Content", ""))
        head = f"{ntype} • {btitle}" + (f", p. {pref}" if pref else "")
        st.markdown(
            f'<div class="quote-box" style="margin:6px 0;">'
            f'{_render_safe_pre_text(content)}'
            f'<div style="font-style:normal;color:#D4AF37;font-size:0.78rem;margin-top:6px;">{html.escape(head)}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )


def render_faith_and_reading() -> None:
    h_l, h_r = st.columns([4, 1])
    with h_l:
        st.subheader("Faith & Reading")
        st.caption("Daily prompts, Reformed study journal, memorization drills, and reading progress.")
    with h_r:
        if st.button("Refresh", key="fr_refresh_btn", use_container_width=True):
            clear_sheet_cache()
            st.rerun()

    faith_df = load_sheet_cached("Faith_Journal")
    library_df = load_sheet_cached("Library")
    notes_df = load_sheet_cached("Book_Notes")

    t_over, t_log, t_arch, t_drill, t_read = st.tabs([
        "Overview & Prompt",
        "Log Study Entry",
        "Journal Archive",
        "Memorization Drill",
        "Reading Snapshot",
    ])

    with t_over:
        _render_overview(faith_df, library_df, notes_df)
    with t_log:
        _render_log_form()
    with t_arch:
        _render_archive(faith_df)
    with t_drill:
        _render_memorization_drill(faith_df)
    with t_read:
        _render_reading_snapshot(library_df, notes_df)
