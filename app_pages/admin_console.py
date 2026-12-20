import io
import zipfile
import pandas as pd
import streamlit as st

from data_store import (
    ID_COL_MAP,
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


PREFIX_MAP = {
    "Daily_Checkins": "CHK",
    "Workouts": "WRK",
    "Setbacks_Log": "STB",
    "Faith_Journal": "FTH",
    "Library": "BK",
    "Book_Notes": "NT",
    "Game_History": "GM",
    "Field_Manual": "FM",
}

CRUD_TABS = [t for t in SCHEMAS.keys() if t != "Logins"]


def _clean_str(val) -> str:
    if val is None or pd.isna(val):
        return ""
    s = str(val).strip()
    return "" if s.lower() == "nan" else s


def _build_full_zip_backup() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for tab in SCHEMAS.keys():
            df = load_sheet_cached(tab)
            zf.writestr(f"{tab}.csv", df.to_csv(index=False))
    buf.seek(0)
    return buf.getvalue()


def _format_row_label(tab: str, row: pd.Series, id_col: str) -> str:
    rid = _clean_str(row.get(id_col, ""))
    for hint_col in ("Title", "Passage", "Exercise", "Issue", "Game", "Date", "Type"):
        if hint_col in row.index:
            hv = _clean_str(row.get(hint_col, ""))
            if hv:
                short = hv if len(hv) <= 42 else hv[:42] + "…"
                return f"{rid} — {short}"
    return rid or "(no ID)"


def _run_live_schema_audit() -> list[dict]:
    conn = get_conn()
    results = []
    for tab, expected_cols in SCHEMAS.items():
        try:
            raw = conn.read(worksheet=tab, ttl=0)
            if raw is None or raw.empty and len(raw.columns) == 0:
                results.append(
                    {
                        "Tab": tab,
                        "Status": "Empty / No Headers",
                        "Rows": 0,
                        "Missing_Cols": ", ".join(expected_cols),
                        "Extra_Cols": "",
                    }
                )
                continue
            raw_cols = [str(c).strip() for c in raw.columns]
            missing = [c for c in expected_cols if c not in raw_cols]
            extra = [c for c in raw_cols if c not in expected_cols and not c.startswith("Unnamed")]
            row_count = int(len(raw.dropna(how="all")))
            status = "OK" if not missing else "Missing Columns"
            results.append(
                {
                    "Tab": tab,
                    "Status": status,
                    "Rows": row_count,
                    "Missing_Cols": ", ".join(missing) if missing else "—",
                    "Extra_Cols": ", ".join(extra) if extra else "—",
                }
            )
        except Exception as exc:
            results.append(
                {
                    "Tab": tab,
                    "Status": "Error",
                    "Rows": 0,
                    "Missing_Cols": str(exc)[:80],
                    "Extra_Cols": "—",
                }
            )
    return results


def _render_health_and_backups() -> None:
    counts = {tab: len(load_sheet_cached(tab)) for tab in SCHEMAS.keys()}
    total_rows = sum(counts.values())

    c1, c2, c3 = st.columns(3)
    with c1:
        kpi_card("Worksheets Tracked", str(len(SCHEMAS)), "Defined in data_store.SCHEMAS", gold=True)
    with c2:
        kpi_card("Total Rows", str(total_rows), "Across all cached tabs", gold=False)
    with c3:
        kpi_card("Undo Stack", str(len(st.session_state.get("adm_undo_stack", []))), "Deleted rows recoverable this session", gold=True)

    b_col1, b_col2 = st.columns([1.2, 1])
    with b_col1:
        zip_bytes = _build_full_zip_backup()
        st.download_button(
            "Download Full Backup (All Tabs .ZIP)",
            data=zip_bytes,
            file_name=f"daily_hub_backup_{today_iso()}.zip",
            mime="application/zip",
            type="primary",
            use_container_width=True,
        )
    with b_col2:
        if st.button("Run Live Schema Audit", key="adm_run_audit", use_container_width=True):
            with st.spinner("Checking worksheet headers in Google Sheets..."):
                st.session_state["adm_audit_results"] = _run_live_schema_audit()

    if "adm_audit_results" in st.session_state:
        st.markdown("##### Live Schema Audit Results")
        st.dataframe(pd.DataFrame(st.session_state["adm_audit_results"]), use_container_width=True, hide_index=True)

    st.markdown("##### Tab Row Counts & Individual CSV Backups")
    for tab in SCHEMAS.keys():
        df = load_sheet_cached(tab)
        r1, r2, r3 = st.columns([2.2, 1.1, 1.3])
        with r1:
            st.markdown(f"**`{tab}`** — {len(SCHEMAS[tab])} cols")
        with r2:
            st.caption(f"{len(df)} rows")
        with r3:
            st.download_button(
                "Export CSV",
                data=df.to_csv(index=False).encode("utf-8"),
                file_name=f"{tab}_{today_iso()}.csv",
                mime="text/csv",
                key=f"adm_dl_{tab}",
                use_container_width=True,
            )


def _render_crud_manager() -> None:
    if "adm_undo_stack" not in st.session_state:
        st.session_state["adm_undo_stack"] = []

    top_sel, top_undo = st.columns([2.5, 1.5])
    with top_sel:
        tab = st.selectbox("Select Worksheet", CRUD_TABS, key="adm_crud_tab")
    with top_undo:
        st.write("")
        undo_stack = st.session_state["adm_undo_stack"]
        if undo_stack:
            last_tab, last_row = undo_stack[-1]
            id_key = ID_COL_MAP.get(last_tab, "ID")
            last_id = last_row.get(id_key, "row")
            if st.button(f"Undo Delete ({last_id})", key="adm_undo_btn", use_container_width=True):
                if append_row(last_tab, last_row):
                    undo_stack.pop()
                    st.toast(f"Restored {last_id} to {last_tab}")
                    st.rerun()
        else:
            st.button("Undo Delete (empty)", disabled=True, use_container_width=True)

    df = load_sheet_cached(tab)
    cols = SCHEMAS[tab]
    id_col = ID_COL_MAP.get(tab, "ID")

    search_q = st.text_input("Filter rows (searches all columns)", key=f"adm_search_{tab}")
    view_df = df.copy()
    if search_q.strip() and not view_df.empty:
        q_low = search_q.strip().lower()
        mask = view_df.apply(lambda r: q_low in " ".join(r.astype(str)).lower(), axis=1)
        view_df = view_df[mask]

    st.caption(f"Showing {len(view_df)} of {len(df)} rows in `{tab}`")
    st.dataframe(view_df, use_container_width=True, hide_index=True)

    action_add, action_edit, action_del = st.tabs(["Add Row", "Edit Row", "Delete Row"])

    # --- ADD ---
    with action_add:
        with st.form(f"adm_add_form_{tab}"):
            new_row = {}
            for col in cols:
                default_val = ""
                if col == id_col:
                    default_val = make_id(PREFIX_MAP.get(tab, "ID"))
                elif col in {"Date", "Date_Added", "Date_Logged"}:
                    default_val = today_iso()
                elif col == "Updated_At":
                    default_val = now_local_str()
                elif col == "Resolved":
                    default_val = "No"

                if col in {"Notes", "Reflection", "Content", "Body", "Quote", "Lesson", "Recovery_Plan", "PGN_Or_Meta"}:
                    new_row[col] = st.text_area(col, value=default_val, key=f"adm_add_{tab}_{col}")
                else:
                    new_row[col] = st.text_input(col, value=default_val, key=f"adm_add_{tab}_{col}")

            if st.form_submit_button(f"Add to {tab}", type="primary", use_container_width=True):
                if not _clean_str(new_row.get(id_col, "")):
                    new_row[id_col] = make_id(PREFIX_MAP.get(tab, "ID"))
                if append_row(tab, new_row):
                    st.toast(f"Added {new_row[id_col]} to {tab}")
                    st.rerun()

    # --- EDIT ---
    with action_edit:
        if df.empty:
            st.info(f"`{tab}` has no rows to edit yet.")
        else:
            options = []
            id_lookup = {}
            for _, row in df.iterrows():
                rid = _clean_str(row.get(id_col, ""))
                if not rid:
                    continue
                lbl = _format_row_label(tab, row, id_col)
                options.append(lbl)
                id_lookup[lbl] = (rid, row)

            if not options:
                st.warning(f"No rows contain a value in `{id_col}`.")
            else:
                sel_lbl = st.selectbox("Select Record to Edit", options, key=f"adm_edit_sel_{tab}")
                sel_id, sel_row = id_lookup[sel_lbl]

                with st.form(f"adm_edit_form_{tab}_{sel_id}"):
                    updates = {}
                    for col in cols:
                        cur_val = _clean_str(sel_row.get(col, ""))
                        if col == id_col:
                            st.text_input(f"{col} (locked)", value=cur_val, disabled=True, key=f"adm_ed_{tab}_{sel_id}_{col}")
                            continue
                        if col == "Updated_At":
                            updates[col] = now_local_str()
                            st.text_input(col, value=updates[col], disabled=True, key=f"adm_ed_{tab}_{sel_id}_{col}")
                            continue
                        if col in {"Notes", "Reflection", "Content", "Body", "Quote", "Lesson", "Recovery_Plan", "PGN_Or_Meta"}:
                            updates[col] = st.text_area(col, value=cur_val, key=f"adm_ed_{tab}_{sel_id}_{col}")
                        else:
                            updates[col] = st.text_input(col, value=cur_val, key=f"adm_ed_{tab}_{sel_id}_{col}")

                    if st.form_submit_button("Save Changes", type="primary", use_container_width=True):
                        if update_row_by_id(tab, sel_id, updates):
                            st.toast(f"Updated {sel_id}")
                            st.rerun()

    # --- DELETE ---
    with action_del:
        if df.empty:
            st.info(f"`{tab}` has no rows to delete.")
        else:
            del_options = []
            del_lookup = {}
            for _, row in df.iterrows():
                rid = _clean_str(row.get(id_col, ""))
                if not rid:
                    continue
                lbl = _format_row_label(tab, row, id_col)
                del_options.append(lbl)
                del_lookup[lbl] = (rid, row.to_dict())

            if not del_options:
                st.warning(f"No rows contain a value in `{id_col}`.")
            else:
                sel_del_lbl = st.selectbox("Select Record to Delete", del_options, key=f"adm_del_sel_{tab}")
                del_id, del_dict = del_lookup[sel_del_lbl]
                st.json(del_dict, expanded=False)
                confirm_del = st.checkbox(f"Confirm permanent removal of `{del_id}` from `{tab}`", key=f"adm_del_chk_{tab}_{del_id}")
                if st.button("Delete Row", type="primary", disabled=not confirm_del, key=f"adm_del_btn_{tab}_{del_id}"):
                    if delete_row_by_id(tab, del_id):
                        st.session_state["adm_undo_stack"].append((tab, del_dict))
                        st.toast(f"Deleted {del_id} (Undo available above)")
                        st.rerun()


def _render_bulk_import() -> None:
    st.markdown("##### Bulk CSV Import")
    st.caption("Upload a CSV matching a worksheet's schema. Missing columns are filled blank; missing IDs are auto-generated.")

    tab = st.selectbox("Target Worksheet", CRUD_TABS, key="adm_imp_tab")
    expected_cols = SCHEMAS[tab]
    id_col = ID_COL_MAP.get(tab, "ID")
    st.code(" | ".join(expected_cols), language="text")

    uploaded = st.file_uploader("Choose CSV file", type=["csv"], key=f"adm_imp_file_{tab}")
    if not uploaded:
        return

    try:
        imp_df = pd.read_csv(uploaded)
    except Exception as exc:
        st.error(f"Could not read CSV: {exc}")
        return

    if imp_df.empty:
        st.warning("Uploaded CSV has no data rows.")
        return

    aligned = pd.DataFrame()
    for col in expected_cols:
        if col in imp_df.columns:
            aligned[col] = imp_df[col].fillna("")
        else:
            aligned[col] = ""

    # Auto-generate missing IDs
    prefix = PREFIX_MAP.get(tab, "ID")
    aligned[id_col] = aligned[id_col].apply(
        lambda v: _clean_str(v) if _clean_str(v) else make_id(prefix)
    )

    st.dataframe(aligned.head(10), use_container_width=True, hide_index=True)
    mode = st.radio("Import Mode", ["Append to existing rows", "Replace entire worksheet"], horizontal=True, key=f"adm_imp_mode_{tab}")

    confirm_replace = True
    if mode == "Replace entire worksheet":
        existing = load_sheet_cached(tab)
        st.download_button(
            "Download Current Tab Backup First",
            data=existing.to_csv(index=False).encode("utf-8"),
            file_name=f"{tab}_pre_replace_{today_iso()}.csv",
            mime="text/csv",
            key=f"adm_imp_bak_{tab}",
        )
        confirm_replace = st.checkbox(f"I understand this overwrites all {len(existing)} rows in `{tab}`.", key=f"adm_imp_conf_{tab}")

    if st.button(f"Import {len(aligned)} Rows into {tab}", type="primary", disabled=not confirm_replace, key=f"adm_imp_go_{tab}"):
        try:
            conn = get_conn()
            if mode == "Append to existing rows":
                current = load_sheet_cached(tab)
                final_df = pd.concat([current, aligned], ignore_index=True).fillna("")
            else:
                final_df = aligned.fillna("")
            conn.update(worksheet=tab, data=final_df)
            clear_sheet_cache()
            st.success(f"Imported {len(aligned)} rows into `{tab}`.")
            st.rerun()
        except Exception as exc:
            st.error(f"Import failed: {exc}")


def _render_login_audit() -> None:
    st.markdown("##### Cross-App Login Audit")
    df = load_sheet_cached("Logins")
    if df.empty:
        st.info("No sign-in records found in `Logins`.")
        return

    f1, f2 = st.columns(2)
    apps = ["All"] + sorted({v for v in df["App_Name"].apply(_clean_str) if v})
    players = ["All"] + sorted({v for v in df["Player"].apply(_clean_str) if v})

    with f1:
        sel_app = st.selectbox("App", apps, key="adm_log_app")
    with f2:
        sel_player = st.selectbox("Profile", players, key="adm_log_player")

    view = df.copy()
    if sel_app != "All":
        view = view[view["App_Name"].apply(_clean_str) == sel_app]
    if sel_player != "All":
        view = view[view["Player"].apply(_clean_str) == sel_player]

    c1, c2 = st.columns(2)
    with c1:
        kpi_card("Matching Logins", str(len(view)), f"Total recorded: {len(df)}", gold=True)
    with c2:
        latest_ts = _clean_str(view["Timestamp"].iloc[-1]) if not view.empty else "—"
        kpi_card("Most Recent Entry", latest_ts, sel_app if sel_app != "All" else "All Apps", gold=False)

    st.dataframe(view.iloc[::-1], use_container_width=True, hide_index=True)


def render_admin_console() -> None:
    if not st.session_state.get("hub_is_admin", False):
        st.error("Admin privileges required to access this console.")
        st.stop()

    h_l, h_r = st.columns([4, 1])
    with h_l:
        st.subheader("Admin & Maintenance Console")
        st.caption("Schema checks, backups, full CRUD, bulk import, and cross-app login history.")
    with h_r:
        if st.button("Clear Cache", key="adm_clear_cache", use_container_width=True):
            clear_sheet_cache()
            st.toast("Sheet cache cleared.")
            st.rerun()

    t_health, t_crud, t_import, t_logins = st.tabs([
        "Health & Backups",
        "Manage Records (CRUD)",
        "Bulk CSV Import",
        "Login Audit",
    ])

    with t_health:
        _render_health_and_backups()
    with t_crud:
        _render_crud_manager()
    with t_import:
        _render_bulk_import()
    with t_logins:
        _render_login_audit()
