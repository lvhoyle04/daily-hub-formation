import html
import io
import re
import zipfile
import pandas as pd
import streamlit as st

from data_store import (
    SCHEMAS,
    append_row,
    clear_sheet_cache,
    delete_row_by_id,
    get_conn,
    load_sheet_cached,
    make_id,
    now_local_str,
    today_iso,
    update_row_by_id,
)
from ui_kit import kpi_card


DEFAULT_CATEGORIES = [
    "Routines & Checklists",
    "Cooking & Recipes",
    "Training & Recovery",
    "Travel & Packing",
    "Gear & Setup",
    "Writing & Projects",
    "Reference & Guides",
    "Other",
]

STARTER_TEMPLATES = {
    "Blank Manual": {
        "category": "Reference & Guides",
        "tags": "",
        "body": "## Overview\n\n## Key Steps\n- Step 1\n- Step 2\n\n## Notes\n",
    },
    "Interactive Checklist / Packing List": {
        "category": "Travel & Packing",
        "tags": "checklist, packing",
        "body": (
            "## Essentials\n"
            "- [ ] Wallet, ID, keys\n"
            "- [ ] Phone + charger + cable\n"
            "- [ ] Water bottle\n\n"
            "## Clothes & Gear\n"
            "- [ ] Layers / jacket\n"
            "- [ ] Shoes\n\n"
            "## Before Leaving\n"
            "- [ ] Trash / lights / doors locked\n"
        ),
    },
    "Griddle / Kitchen Recipe Card": {
        "category": "Cooking & Recipes",
        "tags": "recipe, hot-meal",
        "body": (
            "## Summary\n"
            "- **Yield / Servings:** 2–4\n"
            "- **Prep / Cook Time:** 10 min / 15 min\n"
            "- **Seasoning Blend:** \n\n"
            "## Ingredients\n"
            "- \n"
            "- \n\n"
            "## Prep & Cook Steps\n"
            "1. Preheat surface and prep ingredients.\n"
            "2. Cook main protein first, then sides.\n"
            "3. Rest briefly and plate hot.\n\n"
            "## Tweaks for Next Time\n"
            "- \n"
        ),
    },
    "Standard Operating Checklist (SOP)": {
        "category": "Routines & Checklists",
        "tags": "sop, repeatable",
        "body": (
            "## Purpose\n"
            "One sentence describing what a successful run looks like.\n\n"
            "## Pre-Checks\n"
            "- [ ] Required inputs or tools ready\n"
            "- [ ] Target time block set\n\n"
            "## Procedure\n"
            "1. \n"
            "2. \n"
            "3. \n\n"
            "## Post-Check & Cleanup\n"
            "- [ ] Verify output / result\n"
            "- [ ] Reset space or log notes\n"
        ),
    },
    "Weekly Review Routine": {
        "category": "Routines & Checklists",
        "tags": "weekly, review",
        "body": (
            "## Snapshot\n"
            "- **Top win this week:** \n"
            "- **Biggest friction / drift:** \n\n"
            "## Quick Checks\n"
            "- [ ] Review Daily Check-Ins & weight trend\n"
            "- [ ] Review open items in Setbacks Log\n"
            "- [ ] Update current page on active books\n"
            "- [ ] Pick top 3 priorities for next week\n\n"
            "## Adjustments\n"
            "- \n"
        ),
    },
    "Project / Gear Setup Reference": {
        "category": "Gear & Setup",
        "tags": "reference, setup",
        "body": (
            "## Equipment / Items\n"
            "- \n\n"
            "## Baseline Settings\n"
            "- \n\n"
            "## Quick Troubleshooting\n"
            "- **Symptom:**  → **Fix:** \n\n"
            "## Notes\n"
            "- \n"
        ),
    },
}


def _clean_str(val) -> str:
    if val is None or pd.isna(val):
        return ""
    s = str(val).strip()
    return "" if s.lower() == "nan" else s


def _split_tags(raw: str) -> list[str]:
    seen = set()
    out = []
    for part in _clean_str(raw).split(","):
        t = part.strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def _collect_all_tags(df: pd.DataFrame) -> list[str]:
    tag_map: dict[str, str] = {}
    if not df.empty:
        for raw in df["Tags"]:
            for t in _split_tags(raw):
                tag_map.setdefault(t.lower(), t)
    return sorted(tag_map.values(), key=str.lower)


def _slugify(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", _clean_str(text)).strip("_")
    return s[:50] or "manual"


def _parse_checklist_items(body: str) -> list[tuple[int, bool, str]]:
    items: list[tuple[int, bool, str]] = []
    in_fence = False
    for line_idx, line in enumerate(body.splitlines()):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^\s*[-*]\s+\[([ xX])\]\s+(.+)$", line)
        if match:
            items.append((line_idx, match.group(1).lower() == "x", match.group(2).strip()))
    return items


def _apply_checklist_updates(body: str, updates: dict[int, bool]) -> str:
    lines = body.splitlines()
    for line_idx, checked in updates.items():
        if 0 <= line_idx < len(lines):
            mark = "x" if checked else " "
            lines[line_idx] = re.sub(
                r"^(\s*[-*]\s+\[)[ xX](\]\s+)",
                rf"\g<1>{mark}\g<2>",
                lines[line_idx],
                count=1,
            )
    return "\n".join(lines)


def _build_markdown_export(row: pd.Series) -> str:
    fid = _clean_str(row.get("ID", ""))
    cat = _clean_str(row.get("Category", ""))
    title = _clean_str(row.get("Title", "Untitled"))
    tags = _clean_str(row.get("Tags", ""))
    updated = _clean_str(row.get("Updated_At", ""))
    body = _clean_str(row.get("Body", ""))
    return (
        "---\n"
        f"id: {fid}\n"
        f"title: {title}\n"
        f"category: {cat}\n"
        f"tags: {tags}\n"
        f"updated_at: {updated}\n"
        "---\n\n"
        f"# {title}\n\n"
        f"{body}\n"
    )


def _build_zip_export(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for _, row in df.iterrows():
            fid = _clean_str(row.get("ID", "")) or "manual"
            fname = f"{_slugify(row.get('Title', 'manual'))}_{fid}.md"
            zf.writestr(fname, _build_markdown_export(row))
    buf.seek(0)
    return buf.getvalue()


def _render_tag_pills(raw_tags: str) -> None:
    tags = _split_tags(raw_tags)
    if not tags:
        return
    pills = "".join(
        f'<span style="display:inline-block;padding:2px 9px;margin:2px 6px 2px 0;'
        f'border-radius:999px;font-size:0.75rem;color:#F3E5AB;'
        f'background:rgba(212,175,55,0.12);border:1px solid rgba(212,175,55,0.35);">'
        f'{html.escape(t)}</span>'
        for t in tags
    )
    st.markdown(f'<div style="margin:6px 0 10px 0;">{pills}</div>', unsafe_allow_html=True)


def _render_browse(manuals_df: pd.DataFrame) -> None:
    total_manuals = len(manuals_df)
    all_cats = sorted({v for v in manuals_df["Category"].apply(_clean_str) if v}) if not manuals_df.empty else []
    all_tags = _collect_all_tags(manuals_df)
    latest_upd = "—"
    if not manuals_df.empty:
        parsed_dt = pd.to_datetime(manuals_df["Updated_At"], errors="coerce")
        if parsed_dt.notna().any():
            latest_upd = _clean_str(manuals_df.loc[parsed_dt.idxmax(), "Updated_At"])
        else:
            non_empty = [v for v in manuals_df["Updated_At"].apply(_clean_str) if v]
            if non_empty:
                latest_upd = non_empty[-1]

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        kpi_card("Manuals", str(total_manuals), "Saved in Field_Manual", gold=True)
    with k2:
        kpi_card("Categories", str(len(all_cats)), "Active sections", gold=False)
    with k3:
        kpi_card("Unique Tags", str(len(all_tags)), "Comma-separated index", gold=True)
    with k4:
        kpi_card("Last Updated", latest_upd, "Most recent edit", gold=False)

    if manuals_df.empty:
        st.info("No manuals saved yet. Open **Create Manual** to build one from scratch or from a starter template.")
        return

    f1, f2, f3 = st.columns([1.8, 1.2, 1.1])
    with f1:
        q = st.text_input("Search title, body, category, or tags", key="fm_q")
    with f2:
        sel_cat = st.selectbox("Category", ["All"] + all_cats, key="fm_f_cat")
    with f3:
        sel_tag = st.selectbox("Tag", ["All"] + all_tags, key="fm_f_tag")

    view = manuals_df.copy()
    if sel_cat != "All":
        view = view[view["Category"].apply(_clean_str) == sel_cat]
    if sel_tag != "All":
        tl = sel_tag.lower()
        view = view[view["Tags"].apply(lambda r: tl in {t.lower() for t in _split_tags(r)})]
    if q.strip():
        ql = q.strip().lower()
        view = view[
            view.apply(
                lambda r: ql in " ".join(
                    [
                        _clean_str(r.get("Title", "")),
                        _clean_str(r.get("Body", "")),
                        _clean_str(r.get("Category", "")),
                        _clean_str(r.get("Tags", "")),
                    ]
                ).lower(),
                axis=1,
            )
        ]

    view["_dt"] = pd.to_datetime(view["Updated_At"], errors="coerce")
    view = view.sort_values(["_dt", "Title"], ascending=[False, True]).drop(columns=["_dt"]).reset_index(drop=True)

    c_cap, c_mode = st.columns([4, 1])
    with c_cap:
        st.caption(f"Showing {len(view)} of {len(manuals_df)} manual(s)")
    with c_mode:
        index_table = st.toggle("Index Table", value=False, key="fm_tbl_mode")

    if view.empty:
        st.info("No manuals match those filters.")
        return

    if index_table:
        disp = view.copy()
        disp["Lines"] = disp["Body"].apply(lambda b: len(_clean_str(b).splitlines()))
        st.dataframe(
            disp[["ID", "Category", "Title", "Tags", "Updated_At", "Lines"]],
            use_container_width=True,
            hide_index=True,
        )
        return

    list_col, read_col = st.columns([1.05, 1.95])
    options = []
    lookup: dict[str, pd.Series] = {}
    for _, row in view.iterrows():
        fid = _clean_str(row.get("ID", ""))
        title = _clean_str(row.get("Title", "Untitled")) or "Untitled"
        cat = _clean_str(row.get("Category", "")) or "General"
        lbl = f"{title}  ({cat} • {fid})"
        options.append(lbl)
        lookup[lbl] = row

    with list_col:
        st.markdown("##### Library Index")
        if len(options) <= 15:
            picked_lbl = st.radio("Select manual", options, label_visibility="collapsed", key="fm_pick_radio")
        else:
            picked_lbl = st.selectbox("Select manual", options, label_visibility="collapsed", key="fm_pick_sel")

    with read_col:
        sel = lookup[picked_lbl]
        fid = _clean_str(sel.get("ID", ""))
        cat = _clean_str(sel.get("Category", "")) or "General"
        title = _clean_str(sel.get("Title", "Untitled")) or "Untitled"
        tags = _clean_str(sel.get("Tags", ""))
        updated = _clean_str(sel.get("Updated_At", "")) or "—"
        body = _clean_str(sel.get("Body", ""))

        st.markdown(
            f'<div class="card">'
            f'<div class="card-label">{html.escape(cat)} • {html.escape(fid)} • Updated {html.escape(updated)}</div>'
            f'<div style="font-size:1.35rem;font-weight:700;color:#F3E5AB;margin-top:2px;">{html.escape(title)}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )
        _render_tag_pills(tags)

        checklist_items = _parse_checklist_items(body)
        if checklist_items:
            v_doc, v_chk = st.tabs(["Rendered Manual", f"Interactive Checklist ({len(checklist_items)})"])
            with v_doc:
                st.markdown(body if body else "*Empty body.*")
            with v_chk:
                nonce = st.session_state.get(f"fm_chk_nonce_{fid}", 0)
                new_states: dict[int, bool] = {}
                done_count = 0
                for line_idx, is_checked, label in checklist_items:
                    val = st.checkbox(label, value=is_checked, key=f"fm_chk_{fid}_{line_idx}_{nonce}")
                    new_states[line_idx] = val
                    if val:
                        done_count += 1
                st.progress(done_count / len(checklist_items), text=f"{done_count} of {len(checklist_items)} checked")

                ck1, ck2 = st.columns(2)
                with ck1:
                    if st.button("Save Check States to Sheet", key=f"fm_chk_save_{fid}", use_container_width=True):
                        updated_body = _apply_checklist_updates(body, new_states)
                        if update_row_by_id("Field_Manual", fid, {"Body": updated_body, "Updated_At": now_local_str()}):
                            st.toast(f"Saved checklist progress for {title}")
                            st.rerun()
                with ck2:
                    if st.button("Clear All Checks (View Only)", key=f"fm_chk_rst_{fid}", use_container_width=True):
                        st.session_state[f"fm_chk_nonce_{fid}"] = nonce + 1
                        # Clear checks by writing unchecked only in current widget? Force unchecked via sheet save notice
                        cleared_body = _apply_checklist_updates(body, {i: False for i, _, _ in checklist_items})
                        if update_row_by_id("Field_Manual", fid, {"Body": cleared_body, "Updated_At": now_local_str()}):
                            st.session_state[f"fm_chk_nonce_{fid}"] = nonce + 1
                            st.toast(f"Reset checklist on {title}")
                            st.rerun()
        else:
            st.markdown(body if body else "*Empty body.*")

        st.markdown("")
        act1, act2 = st.columns(2)
        with act1:
            st.download_button(
                "Download .md",
                data=_build_markdown_export(sel).encode("utf-8"),
                file_name=f"{_slugify(title)}_{fid}.md",
                mime="text/markdown",
                use_container_width=True,
                key=f"fm_dl_{fid}",
            )
        with act2:
            if st.button("Duplicate Manual", use_container_width=True, key=f"fm_dup_{fid}"):
                new_id = make_id("FM")
                dup_row = {
                    "ID": new_id,
                    "Category": cat,
                    "Title": f"{title} (Copy)",
                    "Tags": tags,
                    "Body": body,
                    "Updated_At": now_local_str(),
                }
                if append_row("Field_Manual", dup_row):
                    st.toast(f"Duplicated as {new_id}")
                    st.rerun()

        with st.expander("View Raw Markdown (for easy copy)"):
            st.code(body, language="markdown")


def _render_create(manuals_df: pd.DataFrame) -> None:
    st.markdown("#### Create New Manual")
    st.caption("Start blank or load a starter template. Standard Markdown is supported, including `- [ ]` checklists, tables, and code blocks.")

    if "fm_add_nonce" not in st.session_state:
        st.session_state["fm_add_nonce"] = 0

    t1, t2 = st.columns([2.2, 1.0])
    with t1:
        tpl_name = st.selectbox("Starter Template", list(STARTER_TEMPLATES.keys()), key="fm_tpl_pick")
    with t2:
        st.write("")
        st.write("")
        if st.button("Load Template", use_container_width=True, key="fm_tpl_load"):
            st.session_state["fm_draft"] = dict(STARTER_TEMPLATES[tpl_name])
            st.session_state["fm_add_nonce"] += 1
            st.toast(f"Loaded '{tpl_name}' template")
            st.rerun()

    draft = st.session_state.get("fm_draft", {"category": DEFAULT_CATEGORIES[0], "tags": "", "body": ""})
    nonce = st.session_state["fm_add_nonce"]

    existing_cats = sorted({v for v in manuals_df["Category"].apply(_clean_str) if v}) if not manuals_df.empty else []
    cat_choices = list(dict.fromkeys(DEFAULT_CATEGORIES + existing_cats))
    default_cat = draft.get("category", DEFAULT_CATEGORIES[0])
    cat_idx = cat_choices.index(default_cat) if default_cat in cat_choices else 0

    with st.form(f"fm_create_form_{nonce}"):
        c1, c2 = st.columns([1.8, 1.2])
        with c1:
            in_title = st.text_input("Title *", placeholder="e.g., Weekend Campout Packing List", key=f"fm_c_title_{nonce}")
        with c2:
            in_cat = st.selectbox("Category", cat_choices, index=cat_idx, key=f"fm_c_cat_{nonce}")

        c3, c4 = st.columns([1.2, 1.8])
        with c3:
            custom_cat = st.text_input("Or New Category (optional)", placeholder="Overrides dropdown if filled", key=f"fm_c_ccat_{nonce}")
        with c4:
            in_tags = st.text_input("Tags (comma-separated)", value=draft.get("tags", ""), placeholder="packing, checklist, winter", key=f"fm_c_tags_{nonce}")

        in_body = st.text_area(
            "Markdown Body",
            value=draft.get("body", ""),
            height=300,
            placeholder="Write headings (##), bullets, numbered steps, or checklists (- [ ] item)...",
            key=f"fm_c_body_{nonce}",
        )

        if st.form_submit_button("Save Manual", type="primary", use_container_width=True):
            final_title = in_title.strip()
            final_cat = custom_cat.strip() or in_cat
            if not final_title:
                st.warning("Enter a title before saving.")
            else:
                fid = make_id("FM")
                payload = {
                    "ID": fid,
                    "Category": final_cat,
                    "Title": final_title,
                    "Tags": ", ".join(_split_tags(in_tags)),
                    "Body": in_body.strip(),
                    "Updated_At": now_local_str(),
                }
                if append_row("Field_Manual", payload):
                    st.session_state.pop("fm_draft", None)
                    st.session_state["fm_add_nonce"] += 1
                    st.toast(f"Saved '{final_title}' ({fid})")
                    st.rerun()


def _render_edit(manuals_df: pd.DataFrame) -> None:
    st.markdown("#### Edit or Delete Manual")
    if manuals_df.empty:
        st.info("No manuals available to edit yet.")
        return

    existing_cats = sorted({v for v in manuals_df["Category"].apply(_clean_str) if v})
    cat_choices = list(dict.fromkeys(DEFAULT_CATEGORIES + existing_cats))

    opts: dict[str, pd.Series] = {}
    for _, row in manuals_df.iterrows():
        fid = _clean_str(row.get("ID", ""))
        if not fid:
            continue
        lbl = f"{_clean_str(row.get('Title', 'Untitled'))} — {_clean_str(row.get('Category', ''))} ({fid})"
        opts[lbl] = row

    if not opts:
        st.warning("No rows in `Field_Manual` have an `ID` value.")
        return

    pick_lbl = st.selectbox("Select Manual to Edit", list(opts.keys()), key="fm_ed_pick")
    sel = opts[pick_lbl]
    fid = _clean_str(sel.get("ID", ""))
    cur_cat = _clean_str(sel.get("Category", "")) or DEFAULT_CATEGORIES[0]
    if cur_cat not in cat_choices:
        cat_choices = [cur_cat] + cat_choices

    with st.form(f"fm_edit_form_{fid}"):
        e1, e2 = st.columns([1.8, 1.2])
        with e1:
            ed_title = st.text_input("Title", value=_clean_str(sel.get("Title", "")), key=f"fm_et_{fid}")
        with e2:
            ed_cat = st.selectbox("Category", cat_choices, index=cat_choices.index(cur_cat), key=f"fm_ec_{fid}")

        e3, e4 = st.columns([1.2, 1.8])
        with e3:
            ed_custom_cat = st.text_input("Or New Category (optional)", placeholder="Overrides dropdown if filled", key=f"fm_ecc_{fid}")
        with e4:
            ed_tags = st.text_input("Tags (comma-separated)", value=_clean_str(sel.get("Tags", "")), key=f"fm_etg_{fid}")

        ed_body = st.text_area("Markdown Body", value=_clean_str(sel.get("Body", "")), height=320, key=f"fm_eb_{fid}")

        if st.form_submit_button("Save Changes", type="primary", use_container_width=True):
            if not ed_title.strip():
                st.warning("Title cannot be blank.")
            else:
                updates = {
                    "Category": ed_custom_cat.strip() or ed_cat,
                    "Title": ed_title.strip(),
                    "Tags": ", ".join(_split_tags(ed_tags)),
                    "Body": ed_body.strip(),
                    "Updated_At": now_local_str(),
                }
                if update_row_by_id("Field_Manual", fid, updates):
                    st.toast(f"Updated '{ed_title.strip()}'")
                    st.rerun()

    with st.expander("Preview Saved Version"):
        st.markdown(_clean_str(sel.get("Body", "")) or "*Empty body.*")

    st.divider()
    conf = st.checkbox(f"Confirm permanent delete of `{fid}` ({_clean_str(sel.get('Title', ''))})", key=f"fm_del_chk_{fid}")
    if st.button("Delete Manual", disabled=not conf, key=f"fm_del_btn_{fid}"):
        if delete_row_by_id("Field_Manual", fid):
            st.toast(f"Deleted {fid}")
            st.rerun()


def _render_import_export(manuals_df: pd.DataFrame) -> None:
    st.markdown("#### Exports & Backups")
    e1, e2, e3 = st.columns(3)
    with e1:
        st.download_button(
            "Blank CSV Template",
            data=pd.DataFrame(columns=SCHEMAS["Field_Manual"]).to_csv(index=False).encode("utf-8"),
            file_name="Field_Manual_template.csv",
            mime="text/csv",
            use_container_width=True,
        )
    with e2:
        st.download_button(
            f"Export CSV ({len(manuals_df)})",
            data=manuals_df.to_csv(index=False).encode("utf-8"),
            file_name=f"Field_Manual_{today_iso()}.csv",
            mime="text/csv",
            use_container_width=True,
        )
    with e3:
        if manuals_df.empty:
            st.button("Download All (.md ZIP)", disabled=True, use_container_width=True)
        else:
            st.download_button(
                "Download All (.md ZIP)",
                data=_build_zip_export(manuals_df),
                file_name=f"field_manuals_md_{today_iso()}.zip",
                mime="application/zip",
                use_container_width=True,
            )

    st.divider()
    st.markdown("#### Import a Single Markdown File (`.md` / `.txt`)")
    md_file = st.file_uploader("Upload .md or .txt file", type=["md", "txt"], key="fm_md_up")
    if md_file:
        try:
            raw_text = md_file.getvalue().decode("utf-8", errors="replace").strip()
        except Exception as exc:
            st.error(f"Could not read file: {exc}")
            raw_text = ""

        if raw_text:
            default_title = re.sub(r"\.(md|txt)$", "", md_file.name, flags=re.IGNORECASE).replace("_", " ").replace("-", " ").strip()
            body_text = raw_text
            lines = raw_text.splitlines()
            if lines and lines[0].startswith("# "):
                default_title = lines[0][2:].strip() or default_title
                body_text = "\n".join(lines[1:]).lstrip()

            with st.form("fm_md_imp_form"):
                i1, i2 = st.columns([1.8, 1.2])
                with i1:
                    m_title = st.text_input("Title", value=default_title, key="fm_mi_title")
                with i2:
                    m_cat = st.selectbox("Category", DEFAULT_CATEGORIES, key="fm_mi_cat")
                m_tags = st.text_input("Tags (comma-separated)", key="fm_mi_tags")
                st.caption(f"Previewing {len(body_text)} characters")
                with st.expander("Imported content preview"):
                    st.markdown(body_text[:1500])
                if st.form_submit_button("Import Markdown Manual", type="primary", use_container_width=True):
                    if not m_title.strip():
                        st.warning("Title is required.")
                    else:
                        fid = make_id("FM")
                        if append_row(
                            "Field_Manual",
                            {
                                "ID": fid,
                                "Category": m_cat,
                                "Title": m_title.strip(),
                                "Tags": ", ".join(_split_tags(m_tags)),
                                "Body": body_text,
                                "Updated_At": now_local_str(),
                            },
                        ):
                            st.toast(f"Imported '{m_title.strip()}' ({fid})")
                            st.rerun()

    st.divider()
    st.markdown("#### Bulk CSV Import")
    st.code(" | ".join(SCHEMAS["Field_Manual"]), language="text")
    csv_up = st.file_uploader("Upload CSV", type=["csv"], key="fm_csv_up")
    if csv_up:
        try:
            imp_raw = pd.read_csv(csv_up, dtype=str).fillna("")
        except Exception as exc:
            st.error(f"Could not read CSV: {exc}")
            imp_raw = pd.DataFrame()

        if not imp_raw.empty:
            aligned = pd.DataFrame()
            for col in SCHEMAS["Field_Manual"]:
                aligned[col] = imp_raw[col].apply(_clean_str) if col in imp_raw.columns else ""
            aligned["ID"] = aligned["ID"].apply(lambda v: v if v else make_id("FM"))
            aligned["Category"] = aligned["Category"].apply(lambda v: v if v else "Reference & Guides")
            aligned["Updated_At"] = aligned["Updated_At"].apply(lambda v: v if v else now_local_str())

            st.dataframe(aligned.head(10), use_container_width=True, hide_index=True)
            if st.button(f"Append {len(aligned)} Row(s) to Field_Manual", type="primary", use_container_width=True, key="fm_csv_go"):
                try:
                    conn = get_conn()
                    current = load_sheet_cached("Field_Manual")
                    final_df = pd.concat([current, aligned], ignore_index=True).fillna("")
                    conn.update(worksheet="Field_Manual", data=final_df)
                    clear_sheet_cache()
                    st.success(f"Appended {len(aligned)} row(s) to `Field_Manual`.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Bulk import failed: {exc}")


def render_field_manuals() -> None:
    h_l, h_r = st.columns([4, 1])
    with h_l:
        st.subheader("Field Manuals & Checklists")
        st.caption("Searchable Markdown library for repeatable routines, recipes, packing lists, SOPs, and reference notes.")
    with h_r:
        if st.button("Refresh", key="fm_refresh_btn", use_container_width=True):
            clear_sheet_cache()
            st.rerun()

    manuals_df = load_sheet_cached("Field_Manual")

    t_browse, t_create, t_edit, t_io = st.tabs([
        "Browse & Read",
        "Create Manual",
        "Edit & Delete",
        "Import & Export",
    ])

    with t_browse:
        _render_browse(manuals_df)
    with t_create:
        _render_create(manuals_df)
    with t_edit:
        _render_edit(manuals_df)
    with t_io:
        _render_import_export(manuals_df)
