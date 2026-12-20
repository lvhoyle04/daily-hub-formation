import html
import math
import random
import re
import pandas as pd
import requests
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
    today_iso,
    update_row_by_id,
)
from ui_kit import kpi_card


BOOK_STATUSES = ["To Read", "Reading", "Finished", "On Hold", "Reference", "Wishlist"]

BOOK_CATEGORIES = [
    "Fiction / Fantasy",
    "Theology & Reformed",
    "Leadership & Growth",
    "Biography & Memoir",
    "History & Classics",
    "Philosophy & Culture",
    "Technology & Craft",
    "Reference",
    "Other",
]

# Matches command_center.py resurfaced quote filter (quote/principle/theology/vocabulary)
NOTE_TYPES = ["Quote", "Principle", "Theology", "Vocabulary", "Summary", "Question", "Personal"]

REQUEST_HEADERS = {"User-Agent": "DailyHubFormation/1.0 (personal-library-tracker)"}
CARDS_PER_PAGE = 24


def _clean_str(val) -> str:
    if val is None or pd.isna(val):
        return ""
    s = str(val).strip()
    return "" if s.lower() == "nan" else s


def _clean_isbn(val) -> str:
    s = _clean_str(val)
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    cleaned = re.sub(r"[^0-9Xx]", "", s).upper()
    return cleaned


def _to_int(val, default: int = 0) -> int:
    try:
        if val is None or pd.isna(val) or str(val).strip() == "":
            return default
        return int(round(float(val)))
    except (ValueError, TypeError):
        return default


def _safe_url(val) -> str:
    u = _clean_str(val)
    if u.startswith(("https://", "http://")):
        if u.startswith("http://books.google.com"):
            u = "https://" + u[len("http://"):]
        return u
    return ""


def _safe_pre(text: str) -> str:
    return html.escape(text).replace("_", "&#95;").replace("\n", "<br>")


def _stars(val) -> str:
    r = _to_int(val, 0)
    if 1 <= r <= 5:
        return ("★" * r) + ("☆" * (5 - r))
    return "Unrated"


def _title_map(library_df: pd.DataFrame) -> dict[str, str]:
    out = {}
    if not library_df.empty:
        for _, r in library_df.iterrows():
            bid = _clean_str(r.get("Book_ID", ""))
            if bid:
                out[bid] = _clean_str(r.get("Title", "Untitled"))
    return out


def _lookup_book_by_isbn(raw_isbn: str) -> tuple[dict | None, str]:
    isbn = _clean_isbn(raw_isbn)
    if len(isbn) not in (10, 13):
        return None, "Enter a valid 10- or 13-digit ISBN (hyphens and spaces are fine)."

    # 1) Open Library Books API
    try:
        resp = requests.get(
            "https://openlibrary.org/api/books",
            params={"bibkeys": f"ISBN:{isbn}", "format": "json", "jscmd": "data"},
            headers=REQUEST_HEADERS,
            timeout=8,
        )
        if resp.status_code == 200:
            data = resp.json()
            info = data.get(f"ISBN:{isbn}")
            if info:
                title = _clean_str(info.get("title", ""))
                subtitle = _clean_str(info.get("subtitle", ""))
                if subtitle and subtitle.lower() not in title.lower():
                    title = f"{title}: {subtitle}"
                authors = ", ".join(
                    _clean_str(a.get("name", ""))
                    for a in info.get("authors", [])
                    if _clean_str(a.get("name", ""))
                )
                pages = _to_int(info.get("number_of_pages"), 0)
                cover_dict = info.get("cover", {}) or {}
                cover_url = _safe_url(cover_dict.get("medium") or cover_dict.get("large") or "")
                subjects = [
                    _clean_str(s.get("name", ""))
                    for s in (info.get("subjects", []) or [])[:5]
                    if _clean_str(s.get("name", ""))
                ]
                return (
                    {
                        "isbn": isbn,
                        "title": title,
                        "author": authors,
                        "pages": pages,
                        "cover_url": cover_url,
                        "subjects": ", ".join(subjects),
                    },
                    "Open Library",
                )
    except Exception:
        pass

    # 2) Fallback: Google Books API
    try:
        resp = requests.get(
            "https://www.googleapis.com/books/v1/volumes",
            params={"q": f"isbn:{isbn}", "maxResults": 1},
            headers=REQUEST_HEADERS,
            timeout=8,
        )
        if resp.status_code == 200:
            items = resp.json().get("items", [])
            if items:
                vol = items[0].get("volumeInfo", {}) or {}
                title = _clean_str(vol.get("title", ""))
                subtitle = _clean_str(vol.get("subtitle", ""))
                if subtitle and subtitle.lower() not in title.lower():
                    title = f"{title}: {subtitle}"
                authors = ", ".join(_clean_str(a) for a in vol.get("authors", []) if _clean_str(a))
                pages = _to_int(vol.get("pageCount"), 0)
                imgs = vol.get("imageLinks", {}) or {}
                cover_url = _safe_url(imgs.get("thumbnail") or imgs.get("smallThumbnail") or "")
                cats = ", ".join(_clean_str(c) for c in (vol.get("categories", []) or [])[:3])
                return (
                    {
                        "isbn": isbn,
                        "title": title,
                        "author": authors,
                        "pages": pages,
                        "cover_url": cover_url,
                        "subjects": cats,
                    },
                    "Google Books",
                )
    except Exception:
        pass

    return None, f"No match found for ISBN `{isbn}` on Open Library or Google Books."


def _render_book_card(row: pd.Series, note_count: int) -> None:
    title = _clean_str(row.get("Title", "Untitled")) or "Untitled"
    author = _clean_str(row.get("Author", "")) or "Unknown Author"
    status = _clean_str(row.get("Status", "")) or "To Read"
    cat = _clean_str(row.get("Category", ""))
    loc = _clean_str(row.get("Location", ""))
    bid = _clean_str(row.get("Book_ID", ""))
    pages = max(0, _to_int(row.get("Pages"), 0))
    curr = max(0, _to_int(row.get("Current_Page"), 0))
    rating_str = _stars(row.get("Rating_1_5"))
    cover_url = _safe_url(row.get("Cover_URL", ""))

    status_colors = {
        "reading": "#D4AF37",
        "finished": "#4ADE80",
        "to read": "#60A5FA",
        "on hold": "#FBBF24",
        "reference": "#A78BFA",
        "wishlist": "#94A3B8",
    }
    badge_color = status_colors.get(status.lower(), "#9BA7B4")

    if cover_url:
        thumb_html = (
            f'<img src="{html.escape(cover_url, quote=True)}" '
            f'alt="" style="width:62px;height:94px;object-fit:cover;border-radius:6px;'
            f'border:1px solid rgba(148,163,184,0.25);flex-shrink:0;" '
            f'onerror="this.style.display=\'none\'">'
        )
    else:
        thumb_html = (
            '<div style="width:62px;height:94px;border-radius:6px;flex-shrink:0;'
            'background:rgba(13,17,23,0.85);border:1px solid rgba(212,175,55,0.22);'
            'display:flex;align-items:center;justify-content:center;color:#9BA7B4;font-size:1.2rem;">'
            '📕</div>'
        )

    pg_line = ""
    if pages > 0 and status.lower() == "reading":
        pct = min(100, int((curr / pages) * 100))
        pg_line = f"p. {curr}/{pages} ({pct}%)"
    elif pages > 0:
        pg_line = f"{pages} pp."

    meta_bits = [b for b in [cat, pg_line, rating_str if rating_str != "Unrated" else ""] if b]
    meta_html = " • ".join(html.escape(b) for b in meta_bits)
    loc_html = f'<div style="font-size:0.78rem;color:#9BA7B4;margin-top:4px;">Shelf: {html.escape(loc)}</div>' if loc else ""
    note_badge = f" • {note_count} note(s)" if note_count > 0 else ""

    st.markdown(
        f'<div class="card-slate" style="display:flex;gap:12px;align-items:flex-start;min-height:126px;">'
        f'{thumb_html}'
        f'<div style="min-width:0;flex:1;">'
        f'<div style="font-size:0.7rem;letter-spacing:0.08em;font-weight:700;color:{badge_color};">'
        f'{html.escape(status.upper())}{html.escape(note_badge)}</div>'
        f'<div style="font-size:1.02rem;font-weight:700;color:#F3E5AB;line-height:1.25;margin:2px 0;">'
        f'{html.escape(title)}</div>'
        f'<div style="font-size:0.86rem;color:#E6EDF3;margin-bottom:4px;">{html.escape(author)}</div>'
        f'<div style="font-size:0.78rem;color:#C9D1D9;">{meta_html or html.escape(bid)}</div>'
        f'{loc_html}'
        f'</div></div>',
        unsafe_allow_html=True,
    )


def _render_catalog(library_df: pd.DataFrame, notes_df: pd.DataFrame) -> None:
    total_books = len(library_df)
    reading_df = pd.DataFrame(columns=library_df.columns)
    finished_count = 0
    to_read_count = 0
    on_hold_count = 0
    pages_logged = 0
    avg_rating_str = "No ratings yet"

    if not library_df.empty:
        statuses = library_df["Status"].apply(_clean_str).str.lower()
        reading_df = library_df[statuses == "reading"].copy()
        finished_df = library_df[statuses == "finished"]
        finished_count = len(finished_df)
        to_read_count = int((statuses == "to read").sum())
        on_hold_count = int((statuses == "on hold").sum())

        fin_pages = sum(max(0, _to_int(v, 0)) for v in finished_df["Pages"])
        read_pages = sum(max(0, _to_int(v, 0)) for v in reading_df["Current_Page"])
        pages_logged = fin_pages + read_pages

        ratings = [r for r in (_to_int(v, 0) for v in library_df["Rating_1_5"]) if 1 <= r <= 5]
        if ratings:
            avg_rating_str = f"Avg rating: {sum(ratings) / len(ratings):.1f}/5 ({len(ratings)} rated)"

    notes_count = len(notes_df)
    linked_books = (
        notes_df["Book_ID"].apply(_clean_str).replace("", pd.NA).dropna().nunique()
        if not notes_df.empty else 0
    )

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        kpi_card("Total Books", str(total_books), f"{finished_count} finished • {len(reading_df)} reading", gold=True)
    with k2:
        kpi_card("Reading Queue", str(to_read_count), f"{on_hold_count} on hold", gold=False)
    with k3:
        kpi_card("Pages Logged", f"{pages_logged:,}", avg_rating_str, gold=True)
    with k4:
        kpi_card("Commonplace Notes", str(notes_count), f"Across {linked_books} book(s)", gold=False)

    if library_df.empty:
        st.info("Your `Library` tab is empty. Add your first book via **Add Book (ISBN Lookup)** or load your catalog in **Bulk Import & Export**.")
        return

    # Active reads strip for fast page updates
    if not reading_df.empty:
        st.markdown("#### Currently Reading")
        for _, brow in reading_df.iterrows():
            bid = _clean_str(brow.get("Book_ID", ""))
            title = _clean_str(brow.get("Title", "Untitled"))
            author = _clean_str(brow.get("Author", ""))
            pages = max(0, _to_int(brow.get("Pages"), 0))
            curr = max(0, _to_int(brow.get("Current_Page"), 0))
            pct = min(1.0, curr / pages) if pages > 0 else 0.0

            c_info, c_pg, c_save, c_fin = st.columns([2.6, 0.9, 0.9, 1.0])
            with c_info:
                st.markdown(f"**{title}**" + (f" — *{author}*" if author else ""))
                st.progress(pct, text=f"p. {curr} / {pages} ({int(pct * 100)}%)" if pages > 0 else f"Page {curr}")
            with c_pg:
                new_pg = st.number_input(
                    "Page",
                    min_value=0,
                    max_value=max(pages, 5000),
                    value=curr,
                    step=1,
                    key=f"lib_qp_{bid}_{curr}",
                    label_visibility="collapsed",
                )
            with c_save:
                if st.button("Save Pg", key=f"lib_qs_{bid}", use_container_width=True):
                    if update_row_by_id("Library", bid, {"Current_Page": int(new_pg)}):
                        st.toast(f"Updated {title} → p. {int(new_pg)}")
                        st.rerun()
            with c_fin:
                if st.button("Finish", key=f"lib_qf_{bid}", use_container_width=True):
                    upd = {"Status": "Finished", "Date_Finished": today_iso()}
                    if pages > 0:
                        upd["Current_Page"] = pages
                    if update_row_by_id("Library", bid, upd):
                        st.toast(f"Finished {title}!")
                        st.rerun()
        st.divider()

    # Filters
    f1, f2, f3, f4 = st.columns([1.8, 1.0, 1.2, 1.1])
    with f1:
        q = st.text_input("Search title, author, ISBN, or shelf", key="lib_q")
    with f2:
        stat_opts = ["All"] + sorted(set(BOOK_STATUSES) | {v for v in library_df["Status"].apply(_clean_str) if v})
        sel_stat = st.selectbox("Status", stat_opts, key="lib_f_stat")
    with f3:
        cat_opts = ["All"] + sorted({v for v in library_df["Category"].apply(_clean_str) if v})
        sel_cat = st.selectbox("Category", cat_opts, key="lib_f_cat")
    with f4:
        loc_opts = ["All"] + sorted({v for v in library_df["Location"].apply(_clean_str) if v})
        sel_loc = st.selectbox("Shelf / Location", loc_opts, key="lib_f_loc")

    view = library_df.copy()
    if sel_stat != "All":
        view = view[view["Status"].apply(_clean_str) == sel_stat]
    if sel_cat != "All":
        view = view[view["Category"].apply(_clean_str) == sel_cat]
    if sel_loc != "All":
        view = view[view["Location"].apply(_clean_str) == sel_loc]
    if q.strip():
        ql = q.strip().lower()
        view = view[
            view.apply(
                lambda r: ql in " ".join(
                    [
                        _clean_str(r.get("Title", "")),
                        _clean_str(r.get("Author", "")),
                        _clean_isbn(r.get("ISBN", "")),
                        _clean_str(r.get("Location", "")),
                        _clean_str(r.get("Category", "")),
                    ]
                ).lower(),
                axis=1,
            )
        ]

    s_col, cap_col, mode_col = st.columns([1.6, 2.2, 1.0])
    with s_col:
        sort_by = st.selectbox(
            "Sort",
            ["Reading First", "Title A–Z", "Author A–Z", "Recently Added", "Highest Rated"],
            key="lib_sort",
            label_visibility="collapsed",
        )
    with cap_col:
        st.markdown(f"<div style='padding-top:8px;color:#9BA7B4;font-size:0.86rem;'>Showing <b>{len(view)}</b> of <b>{len(library_df)}</b> books</div>", unsafe_allow_html=True)
    with mode_col:
        table_mode = st.toggle("Table View", value=False, key="lib_tbl_mode")

    if view.empty:
        st.info("No books match those filters.")
        return

    if sort_by == "Title A–Z":
        view = view.assign(_k=view["Title"].apply(_clean_str).str.lower()).sort_values("_k").drop(columns=["_k"])
    elif sort_by == "Author A–Z":
        view = view.assign(_k=view["Author"].apply(_clean_str).str.lower()).sort_values("_k").drop(columns=["_k"])
    elif sort_by == "Recently Added":
        view = view.assign(_k=pd.to_datetime(view["Date_Added"], errors="coerce")).sort_values("_k", ascending=False).drop(columns=["_k"])
    elif sort_by == "Highest Rated":
        view = view.assign(_k=view["Rating_1_5"].apply(lambda v: _to_int(v, 0))).sort_values("_k", ascending=False).drop(columns=["_k"])
    else:
        rank = {"reading": 0, "to read": 1, "on hold": 2, "reference": 3, "finished": 4, "wishlist": 5}
        view = (
            view.assign(
                _r=view["Status"].apply(lambda v: rank.get(_clean_str(v).lower(), 9)),
                _t=view["Title"].apply(_clean_str).str.lower(),
            )
            .sort_values(["_r", "_t"])
            .drop(columns=["_r", "_t"])
        )

    note_counts = {}
    if not notes_df.empty:
        note_counts = notes_df["Book_ID"].apply(_clean_str).value_counts().to_dict()

    if table_mode:
        disp = view.copy()
        disp["ISBN"] = disp["ISBN"].apply(_clean_isbn)
        cols_order = ["Book_ID", "Title", "Author", "Category", "Status", "Current_Page", "Pages", "Rating_1_5", "Location", "ISBN"]
        st.dataframe(disp[[c for c in cols_order if c in disp.columns]], use_container_width=True, hide_index=True)
    else:
        total_pages = max(1, math.ceil(len(view) / CARDS_PER_PAGE))
        cur_pg = 1
        if total_pages > 1:
            cur_pg = st.number_input("Page", min_value=1, max_value=total_pages, value=1, step=1, key="lib_card_pg")
            st.caption(f"Catalog page {cur_pg} of {total_pages} ({CARDS_PER_PAGE} books/page)")
        start_idx = (cur_pg - 1) * CARDS_PER_PAGE
        chunk = view.iloc[start_idx : start_idx + CARDS_PER_PAGE].reset_index(drop=True)

        for i in range(0, len(chunk), 2):
            c_left, c_right = st.columns(2)
            with c_left:
                r = chunk.iloc[i]
                _render_book_card(r, int(note_counts.get(_clean_str(r.get("Book_ID", "")), 0)))
            if i + 1 < len(chunk):
                with c_right:
                    r = chunk.iloc[i + 1]
                    _render_book_card(r, int(note_counts.get(_clean_str(r.get("Book_ID", "")), 0)))

    st.divider()
    with st.expander("Edit or Delete a Book"):
        opts = {}
        for _, row in view.iterrows():
            rid = _clean_str(row.get("Book_ID", ""))
            if rid:
                lbl = f"{_clean_str(row.get('Title', 'Untitled'))} — {_clean_str(row.get('Author', ''))} ({rid})"
                opts[lbl] = row
        if opts:
            pick_lbl = st.selectbox("Select Book", list(opts.keys()), key="lib_ed_sel")
            sel = opts[pick_lbl]
            bid = _clean_str(sel.get("Book_ID", ""))

            cur_stat = _clean_str(sel.get("Status", "")) or "To Read"
            s_opts = BOOK_STATUSES if cur_stat in BOOK_STATUSES else [cur_stat] + BOOK_STATUSES
            cur_cat = _clean_str(sel.get("Category", "")) or "Other"
            c_opts = BOOK_CATEGORIES if cur_cat in BOOK_CATEGORIES else [cur_cat] + BOOK_CATEGORIES

            with st.form(f"lib_edit_form_{bid}"):
                e1, e2, e3 = st.columns([2, 1.5, 1.1])
                with e1:
                    ed_title = st.text_input("Title", value=_clean_str(sel.get("Title", "")), key=f"lib_et_{bid}")
                with e2:
                    ed_author = st.text_input("Author", value=_clean_str(sel.get("Author", "")), key=f"lib_ea_{bid}")
                with e3:
                    ed_isbn = st.text_input("ISBN", value=_clean_isbn(sel.get("ISBN", "")), key=f"lib_ei_{bid}")

                e4, e5, e6, e7 = st.columns([1.3, 1.1, 0.8, 0.8])
                with e4:
                    ed_cat = st.selectbox("Category", c_opts, index=c_opts.index(cur_cat), key=f"lib_ec_{bid}")
                with e5:
                    ed_stat = st.selectbox("Status", s_opts, index=s_opts.index(cur_stat), key=f"lib_es_{bid}")
                with e6:
                    ed_pages = st.number_input("Pages", min_value=0, max_value=10000, value=max(0, _to_int(sel.get("Pages"), 0)), key=f"lib_ep_{bid}")
                with e7:
                    ed_curr = st.number_input("Current Pg", min_value=0, max_value=10000, value=max(0, _to_int(sel.get("Current_Page"), 0)), key=f"lib_ecp_{bid}")

                e8, e9, e10 = st.columns([1, 1.4, 1.2])
                with e8:
                    ed_rat = st.selectbox("Rating (0=Unrated)", [0, 1, 2, 3, 4, 5], index=max(0, min(5, _to_int(sel.get("Rating_1_5"), 0))), key=f"lib_er_{bid}")
                with e9:
                    ed_loc = st.text_input("Shelf / Location", value=_clean_str(sel.get("Location", "")), key=f"lib_el_{bid}")
                with e10:
                    ed_dfin = st.text_input("Date Finished (YYYY-MM-DD)", value=_clean_str(sel.get("Date_Finished", "")), key=f"lib_edf_{bid}")

                ed_cov = st.text_input("Cover URL", value=_safe_url(sel.get("Cover_URL", "")), key=f"lib_ecov_{bid}")

                if st.form_submit_button("Save Book Changes", type="primary", use_container_width=True):
                    fin_date = ed_dfin.strip()
                    if ed_stat == "Finished" and not fin_date:
                        fin_date = today_iso()
                    updates = {
                        "ISBN": _clean_isbn(ed_isbn),
                        "Title": ed_title.strip(),
                        "Author": ed_author.strip(),
                        "Category": ed_cat,
                        "Pages": int(ed_pages),
                        "Current_Page": int(ed_curr),
                        "Status": ed_stat,
                        "Rating_1_5": int(ed_rat) if ed_rat > 0 else "",
                        "Date_Finished": fin_date,
                        "Cover_URL": _safe_url(ed_cov),
                        "Location": ed_loc.strip(),
                    }
                    if update_row_by_id("Library", bid, updates):
                        st.toast(f"Updated {ed_title.strip()}")
                        st.rerun()

            conf_del = st.checkbox(f"Confirm permanent delete of `{bid}` ({_clean_str(sel.get('Title', ''))})", key=f"lib_del_chk_{bid}")
            if st.button("Delete Book", disabled=not conf_del, key=f"lib_del_btn_{bid}"):
                if delete_row_by_id("Library", bid):
                    st.toast(f"Deleted {bid}")
                    st.rerun()


def _render_add_book(library_df: pd.DataFrame) -> None:
    st.markdown("#### Add Book (ISBN Lookup or Manual Entry)")
    st.caption("Look up an ISBN-10 or ISBN-13 from Open Library (falls back to Google Books) to auto-fill title, author, page count, and cover.")

    if "lib_add_nonce" not in st.session_state:
        st.session_state["lib_add_nonce"] = 0
    prefill = st.session_state.get("lib_lookup_prefill", {})

    l1, l2, l3 = st.columns([2.2, 1.0, 0.9])
    with l1:
        lookup_input = st.text_input("ISBN-10 or ISBN-13", placeholder="e.g., 9780385545969", key="lib_isbn_query")
    with l2:
        st.write("")
        st.write("")
        do_lookup = st.button("Look Up ISBN", type="primary", use_container_width=True, key="lib_isbn_btn")
    with l3:
        st.write("")
        st.write("")
        if st.button("Clear Form", use_container_width=True, key="lib_isbn_clr"):
            st.session_state.pop("lib_lookup_prefill", None)
            st.session_state.pop("lib_lookup_msg", None)
            st.session_state["lib_add_nonce"] += 1
            st.rerun()

    if do_lookup:
        with st.spinner("Searching Open Library / Google Books..."):
            found, source = _lookup_book_by_isbn(lookup_input)
        if found:
            st.session_state["lib_lookup_prefill"] = found
            st.session_state["lib_lookup_msg"] = ("ok", f"Loaded metadata from **{source}**." + (f" Subjects: {found['subjects']}" if found.get("subjects") else ""))
            st.session_state["lib_add_nonce"] += 1
            st.rerun()
        else:
            st.session_state["lib_lookup_msg"] = ("warn", source)

    msg = st.session_state.get("lib_lookup_msg")
    if msg:
        if msg[0] == "ok":
            st.success(msg[1])
        else:
            st.warning(msg[1])

    # Duplicate check warning
    chk_isbn = _clean_isbn(prefill.get("isbn", ""))
    if chk_isbn and not library_df.empty:
        existing_isbns = set(library_df["ISBN"].apply(_clean_isbn))
        if chk_isbn in existing_isbns:
            st.warning(f"ISBN `{chk_isbn}` is already in your `Library` tab. Double-check before adding a duplicate copy.")

    # Cover preview
    cov_prev = _safe_url(prefill.get("cover_url", ""))
    if cov_prev:
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:12px;margin-bottom:10px;">'
            f'<img src="{html.escape(cov_prev, quote=True)}" style="width:68px;height:102px;object-fit:cover;border-radius:6px;border:1px solid rgba(212,175,55,0.3);" onerror="this.style.display=\'none\'">'
            f'<div style="color:#9BA7B4;font-size:0.84rem;">Preview cover ready to save</div></div>',
            unsafe_allow_html=True,
        )

    nonce = st.session_state["lib_add_nonce"]
    with st.form(f"lib_add_form_{nonce}"):
        a1, a2, a3 = st.columns([2.0, 1.5, 1.2])
        with a1:
            in_title = st.text_input("Title *", value=prefill.get("title", ""), key=f"lib_at_{nonce}")
        with a2:
            in_author = st.text_input("Author", value=prefill.get("author", ""), key=f"lib_aa_{nonce}")
        with a3:
            in_isbn = st.text_input("ISBN", value=prefill.get("isbn", ""), key=f"lib_ai_{nonce}")

        a4, a5, a6, a7 = st.columns([1.4, 1.1, 0.8, 0.8])
        with a4:
            in_cat = st.selectbox("Category", BOOK_CATEGORIES, key=f"lib_ac_{nonce}")
        with a5:
            in_stat = st.selectbox("Status", BOOK_STATUSES, key=f"lib_as_{nonce}")
        with a6:
            in_pages = st.number_input("Pages", min_value=0, max_value=10000, value=_to_int(prefill.get("pages"), 0), key=f"lib_ap_{nonce}")
        with a7:
            in_curr = st.number_input("Current Pg", min_value=0, max_value=10000, value=0, key=f"lib_acp_{nonce}")

        a8, a9, a10 = st.columns([1.0, 1.4, 1.2])
        with a8:
            in_rating = st.selectbox("Rating (0=Unrated)", [0, 1, 2, 3, 4, 5], key=f"lib_ar_{nonce}")
        with a9:
            in_loc = st.text_input("Shelf / Location", placeholder="e.g., Main Bookshelf, Bedroom Shelf, Loaned Out", key=f"lib_al_{nonce}")
        with a10:
            in_dfin = st.text_input("Date Finished (optional)", placeholder="YYYY-MM-DD", key=f"lib_adf_{nonce}")

        in_cov = st.text_input("Cover URL", value=cov_prev, key=f"lib_acov_{nonce}")

        if st.form_submit_button("Add Book to Library", type="primary", use_container_width=True):
            if not in_title.strip():
                st.warning("Title is required.")
            else:
                bid = make_id("BK")
                fin_date = in_dfin.strip()
                if in_stat == "Finished" and not fin_date:
                    fin_date = today_iso()
                curr_val = int(in_pages) if (in_stat == "Finished" and in_pages > 0 and in_curr == 0) else int(in_curr)
                payload = {
                    "Book_ID": bid,
                    "ISBN": _clean_isbn(in_isbn),
                    "Title": in_title.strip(),
                    "Author": in_author.strip(),
                    "Category": in_cat,
                    "Pages": int(in_pages),
                    "Current_Page": curr_val,
                    "Status": in_stat,
                    "Rating_1_5": int(in_rating) if in_rating > 0 else "",
                    "Date_Added": today_iso(),
                    "Date_Finished": fin_date,
                    "Cover_URL": _safe_url(in_cov),
                    "Location": in_loc.strip(),
                }
                if append_row("Library", payload):
                    st.session_state.pop("lib_lookup_prefill", None)
                    st.session_state.pop("lib_lookup_msg", None)
                    st.session_state["lib_add_nonce"] += 1
                    st.toast(f"Added '{in_title.strip()}' ({bid})")
                    st.rerun()


def _render_commonplace_notes(library_df: pd.DataFrame, notes_df: pd.DataFrame) -> None:
    st.markdown("#### Commonplace Book (`Book_Notes`)")
    st.caption("Save quotes, principles, theology takeaways, and vocabulary tied to any book. Quote/Principle/Theology/Vocabulary entries resurface on the Command Center.")

    tmap = _title_map(library_df)
    book_choices = ["(Unlinked / General)"]
    label_to_bid = {"(Unlinked / General)": ""}
    if not library_df.empty:
        sorted_books = library_df.assign(_t=library_df["Title"].apply(_clean_str).str.lower()).sort_values("_t")
        for _, r in sorted_books.iterrows():
            bid = _clean_str(r.get("Book_ID", ""))
            if not bid:
                continue
            title = _clean_str(r.get("Title", "Untitled"))
            author = _clean_str(r.get("Author", ""))
            lbl = f"{title} — {author} ({bid})" if author else f"{title} ({bid})"
            book_choices.append(lbl)
            label_to_bid[lbl] = bid

    with st.expander("Log a New Book Note", expanded=notes_df.empty):
        with st.form("lib_note_form", clear_on_submit=True):
            n1, n2, n3 = st.columns([2.2, 0.9, 1.0])
            with n1:
                sel_book_lbl = st.selectbox("Book", book_choices, key="lib_nb_book")
            with n2:
                in_pg = st.text_input("Page Ref", placeholder="e.g., 42 or 42-43", key="lib_nb_pg")
            with n3:
                in_type = st.selectbox("Note Type", NOTE_TYPES, key="lib_nb_type")

            in_content = st.text_area("Quote / Note / Insight", height=110, key="lib_nb_content")
            in_tags = st.text_input("Tags (comma-separated)", placeholder="leadership, discipline, worldview, favorite", key="lib_nb_tags")

            if st.form_submit_button("Save Note", type="primary", use_container_width=True):
                if not in_content.strip():
                    st.warning("Enter quote or note content before saving.")
                else:
                    nid = make_id("NT")
                    payload = {
                        "Note_ID": nid,
                        "Book_ID": label_to_bid[sel_book_lbl],
                        "Page_Ref": in_pg.strip(),
                        "Type": in_type,
                        "Content": in_content.strip(),
                        "Tags": in_tags.strip(),
                        "Date_Logged": today_iso(),
                    }
                    if append_row("Book_Notes", payload):
                        st.toast(f"Saved note {nid}")
                        st.rerun()

    if notes_df.empty:
        st.info("No commonplace notes logged yet.")
        return

    # Resurfaced note box
    rl, rr = st.columns([4, 1.1])
    with rl:
        st.markdown("##### Saved Notes")
    with rr:
        if st.button("Random Spark", key="lib_nb_rand", use_container_width=True):
            st.session_state["lib_nb_seed"] = st.session_state.get("lib_nb_seed", 0) + 1
            pick = random.Random(st.session_state["lib_nb_seed"]).choice(notes_df.to_dict("records"))
            st.session_state["lib_nb_spark"] = pick

    if "lib_nb_spark" in st.session_state:
        sp = st.session_state["lib_nb_spark"]
        sp_title = tmap.get(_clean_str(sp.get("Book_ID", "")), "Personal Library")
        sp_pg = _clean_str(sp.get("Page_Ref", ""))
        sp_src = f"{sp_title}, p. {sp_pg}" if sp_pg else sp_title
        st.markdown(
            f'<div class="quote-box">“{_safe_pre(_clean_str(sp.get("Content", "")))}”'
            f'<div style="font-style:normal;color:#D4AF37;font-size:0.8rem;margin-top:6px;">'
            f'— {html.escape(sp_src)} ({html.escape(_clean_str(sp.get("Type", "Note")))})</div></div>',
            unsafe_allow_html=True,
        )

    nf1, nf2, nf3 = st.columns([1.8, 1.4, 1.1])
    with nf1:
        nq = st.text_input("Search content, tags, or book title", key="lib_nf_q")
    with nf2:
        f_books = ["All Books"] + sorted({tmap.get(_clean_str(b), _clean_str(b)) for b in notes_df["Book_ID"] if _clean_str(b)})
        sel_nb = st.selectbox("Filter by Book", f_books, key="lib_nf_book")
    with nf3:
        f_types = ["All"] + sorted(set(NOTE_TYPES) | {v for v in notes_df["Type"].apply(_clean_str) if v})
        sel_nt = st.selectbox("Type", f_types, key="lib_nf_type")

    nview = notes_df.copy()
    nview["_book_title"] = nview["Book_ID"].apply(lambda b: tmap.get(_clean_str(b), "General / Unlinked"))
    if sel_nb != "All Books":
        nview = nview[nview["_book_title"] == sel_nb]
    if sel_nt != "All":
        nview = nview[nview["Type"].apply(_clean_str) == sel_nt]
    if nq.strip():
        ql = nq.strip().lower()
        nview = nview[
            nview.apply(
                lambda r: ql in " ".join(
                    [_clean_str(r.get("Content", "")), _clean_str(r.get("Tags", "")), _clean_str(r.get("_book_title", ""))]
                ).lower(),
                axis=1,
            )
        ]

    nview["_dt"] = pd.to_datetime(nview["Date_Logged"], errors="coerce")
    nview = nview.sort_values("_dt", ascending=False).drop(columns=["_dt"])

    cc1, cc2 = st.columns([3.5, 1])
    with cc1:
        st.caption(f"Showing {len(nview)} of {len(notes_df)} notes")
    with cc2:
        ntbl = st.toggle("Table View", value=False, key="lib_nf_tbl")

    if nview.empty:
        st.info("No notes match those filters.")
        return

    if ntbl:
        st.dataframe(
            nview[["Note_ID", "_book_title", "Page_Ref", "Type", "Content", "Tags", "Date_Logged"]].rename(columns={"_book_title": "Book"}),
            use_container_width=True,
            hide_index=True,
        )
    else:
        for _, nrow in nview.head(40).iterrows():
            nid = _clean_str(nrow.get("Note_ID", ""))
            btitle = _clean_str(nrow.get("_book_title", ""))
            pref = _clean_str(nrow.get("Page_Ref", ""))
            ntype = _clean_str(nrow.get("Type", "Note"))
            tags = _clean_str(nrow.get("Tags", ""))
            dlog = _clean_str(nrow.get("Date_Logged", ""))
            content = _clean_str(nrow.get("Content", ""))
            header = " • ".join(p for p in [ntype.upper(), btitle, f"p. {pref}" if pref else "", dlog] if p)
            tag_html = f'<div style="font-size:0.76rem;color:#9BA7B4;margin-top:6px;">Tags: {html.escape(tags)}</div>' if tags else ""
            st.markdown(
                f'<div class="card-slate">'
                f'<div style="font-size:0.72rem;letter-spacing:0.07em;color:#D4AF37;font-weight:700;">{html.escape(header)} • {html.escape(nid)}</div>'
                f'<div style="font-size:0.95rem;color:#E6EDF3;line-height:1.55;margin-top:6px;">{_safe_pre(content)}</div>'
                f'{tag_html}</div>',
                unsafe_allow_html=True,
            )

    with st.expander("Edit or Delete a Note"):
        n_opts = {}
        for _, nrow in nview.iterrows():
            nid = _clean_str(nrow.get("Note_ID", ""))
            if nid:
                snip = _clean_str(nrow.get("Content", ""))[:45]
                n_opts[f"{nid} — {snip}…"] = nrow
        if n_opts:
            pick = st.selectbox("Select Note", list(n_opts.keys()), key="lib_ne_sel")
            sel = n_opts[pick]
            nid = _clean_str(sel.get("Note_ID", ""))
            cur_type = _clean_str(sel.get("Type", "")) or "Quote"
            t_list = NOTE_TYPES if cur_type in NOTE_TYPES else [cur_type] + NOTE_TYPES
            with st.form(f"lib_ne_form_{nid}"):
                e_pg = st.text_input("Page Ref", value=_clean_str(sel.get("Page_Ref", "")), key=f"lib_nep_{nid}")
                e_tp = st.selectbox("Type", t_list, index=t_list.index(cur_type), key=f"lib_net_{nid}")
                e_ct = st.text_area("Content", value=_clean_str(sel.get("Content", "")), height=110, key=f"lib_nec_{nid}")
                e_tg = st.text_input("Tags", value=_clean_str(sel.get("Tags", "")), key=f"lib_netg_{nid}")
                if st.form_submit_button("Save Note Changes", type="primary", use_container_width=True):
                    if update_row_by_id("Book_Notes", nid, {"Page_Ref": e_pg.strip(), "Type": e_tp, "Content": e_ct.strip(), "Tags": e_tg.strip()}):
                        st.toast(f"Updated {nid}")
                        st.rerun()

            conf = st.checkbox(f"Confirm permanent delete of `{nid}`", key=f"lib_nd_chk_{nid}")
            if st.button("Delete Note", disabled=not conf, key=f"lib_nd_btn_{nid}"):
                if delete_row_by_id("Book_Notes", nid):
                    st.toast(f"Deleted {nid}")
                    st.rerun()


def _render_bulk_import(library_df: pd.DataFrame, notes_df: pd.DataFrame) -> None:
    st.markdown("#### Templates & Exports")
    d1, d2, d3 = st.columns(3)
    with d1:
        tpl_csv = pd.DataFrame(columns=SCHEMAS["Library"]).to_csv(index=False).encode("utf-8")
        st.download_button("Blank Library CSV Template", data=tpl_csv, file_name="Library_template.csv", mime="text/csv", use_container_width=True)
    with d2:
        st.download_button(
            f"Export Library ({len(library_df)})",
            data=library_df.to_csv(index=False).encode("utf-8"),
            file_name=f"Library_{today_iso()}.csv",
            mime="text/csv",
            use_container_width=True,
        )
    with d3:
        st.download_button(
            f"Export Notes ({len(notes_df)})",
            data=notes_df.to_csv(index=False).encode("utf-8"),
            file_name=f"Book_Notes_{today_iso()}.csv",
            mime="text/csv",
            use_container_width=True,
        )

    st.divider()
    st.markdown("#### Bulk CSV Import (Single Batch Write)")
    st.caption("Upload a CSV matching `Library` or `Book_Notes` headers. Blank IDs and dates are auto-filled; existing rows are preserved.")

    target = st.selectbox("Target Tab", ["Library", "Book_Notes"], key="lib_imp_tab")
    expected_cols = SCHEMAS[target]
    id_col = ID_COL_MAP[target]
    prefix = "BK" if target == "Library" else "NT"
    st.code(" | ".join(expected_cols), language="text")

    uploaded = st.file_uploader("Upload CSV", type=["csv"], key=f"lib_imp_file_{target}")
    if uploaded:
        try:
            imp_raw = pd.read_csv(uploaded, dtype=str).fillna("")
        except Exception as exc:
            st.error(f"Could not read CSV: {exc}")
            imp_raw = pd.DataFrame()

        if not imp_raw.empty:
            aligned = pd.DataFrame()
            for col in expected_cols:
                aligned[col] = imp_raw[col].apply(_clean_str) if col in imp_raw.columns else ""

            if target == "Library":
                aligned["ISBN"] = aligned["ISBN"].apply(_clean_isbn)
                aligned["Date_Added"] = aligned["Date_Added"].apply(lambda v: v if v else today_iso())
                aligned["Status"] = aligned["Status"].apply(lambda v: v if v else "To Read")
                aligned["Current_Page"] = aligned["Current_Page"].apply(lambda v: _to_int(v, 0) if v != "" else 0)
                aligned["Pages"] = aligned["Pages"].apply(lambda v: _to_int(v, 0) if v != "" else 0)

                skip_isbn = st.checkbox("Skip rows whose ISBN already exists in Library", value=True, key="lib_imp_skip_i")
                skip_ta = st.checkbox("Skip rows whose Title + Author already exist in Library", value=True, key="lib_imp_skip_ta")

                existing_isbns = {i for i in library_df["ISBN"].apply(_clean_isbn) if i} if not library_df.empty else set()
                existing_ta = {
                    (_clean_str(r.get("Title", "")).lower(), _clean_str(r.get("Author", "")).lower())
                    for _, r in library_df.iterrows()
                    if _clean_str(r.get("Title", ""))
                } if not library_df.empty else set()

                keep_rows = []
                skipped = 0
                for rec in aligned.to_dict("records"):
                    isbn_val = _clean_isbn(rec.get("ISBN", ""))
                    ta_key = (_clean_str(rec.get("Title", "")).lower(), _clean_str(rec.get("Author", "")).lower())
                    if skip_isbn and isbn_val and isbn_val in existing_isbns:
                        skipped += 1
                        continue
                    if skip_ta and ta_key[0] and ta_key in existing_ta:
                        skipped += 1
                        continue
                    if isbn_val:
                        existing_isbns.add(isbn_val)
                    if ta_key[0]:
                        existing_ta.add(ta_key)
                    keep_rows.append(rec)
                aligned = pd.DataFrame(keep_rows, columns=expected_cols)
                if skipped:
                    st.caption(f"Skipped {skipped} duplicate row(s). Ready to append **{len(aligned)}** new book(s).")
            else:
                aligned["Date_Logged"] = aligned["Date_Logged"].apply(lambda v: v if v else today_iso())

            if not aligned.empty:
                aligned[id_col] = aligned[id_col].apply(lambda v: v if v else make_id(prefix))
                st.dataframe(aligned.head(15), use_container_width=True, hide_index=True)

                if st.button(f"Append {len(aligned)} Row(s) to {target}", type="primary", use_container_width=True, key=f"lib_imp_go_{target}"):
                    try:
                        conn = get_conn()
                        current = load_sheet_cached(target)
                        final_df = pd.concat([current, aligned], ignore_index=True).fillna("")
                        conn.update(worksheet=target, data=final_df)
                        clear_sheet_cache()
                        st.success(f"Appended {len(aligned)} row(s) to `{target}`.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Bulk import failed: {exc}")
            else:
                st.info("No new rows left to import after duplicate filtering.")

    st.divider()
    st.markdown("#### Batch Auto-Fill Missing Covers & Metadata")
    st.caption("Great after importing a spreadsheet of ISBNs—pulls missing Title, Author, Pages, and Cover URL in batches of up to 20 books per click and writes once.")

    if library_df.empty:
        st.info("Import or add books first to run batch enrichment.")
        return

    candidates = []
    for idx, row in library_df.iterrows():
        isbn = _clean_isbn(row.get("ISBN", ""))
        if len(isbn) not in (10, 13):
            continue
        needs = (
            not _safe_url(row.get("Cover_URL", ""))
            or not _clean_str(row.get("Title", ""))
            or not _clean_str(row.get("Author", ""))
            or _to_int(row.get("Pages"), 0) == 0
        )
        if needs:
            candidates.append((idx, isbn))

    st.write(f"**{len(candidates)}** book(s) have a valid ISBN and missing Cover/Author/Pages metadata.")
    batch_size = min(20, len(candidates))
    if candidates and st.button(f"Enrich Next {batch_size} Book(s)", type="primary", key="lib_enrich_btn"):
        df_work = library_df.copy()
        prog = st.progress(0.0, text="Starting ISBN lookups...")
        updated_n = 0
        for step_i, (row_idx, isbn) in enumerate(candidates[:batch_size], start=1):
            prog.progress(step_i / batch_size, text=f"Looking up {isbn} ({step_i}/{batch_size})...")
            info, _src = _lookup_book_by_isbn(isbn)
            if not info:
                continue
            changed = False
            if not _clean_str(df_work.at[row_idx, "Title"]) and info["title"]:
                df_work.at[row_idx, "Title"] = info["title"]
                changed = True
            if not _clean_str(df_work.at[row_idx, "Author"]) and info["author"]:
                df_work.at[row_idx, "Author"] = info["author"]
                changed = True
            if _to_int(df_work.at[row_idx, "Pages"], 0) == 0 and info["pages"] > 0:
                df_work.at[row_idx, "Pages"] = int(info["pages"])
                changed = True
            if not _safe_url(df_work.at[row_idx, "Cover_URL"]) and info["cover_url"]:
                df_work.at[row_idx, "Cover_URL"] = info["cover_url"]
                changed = True
            if changed:
                updated_n += 1
        prog.empty()
        if updated_n > 0:
            try:
                conn = get_conn()
                conn.update(worksheet="Library", data=df_work.fillna(""))
                clear_sheet_cache()
                st.success(f"Updated metadata/covers for {updated_n} of {batch_size} book(s).")
                st.rerun()
            except Exception as exc:
                st.error(f"Failed saving enriched batch: {exc}")
        else:
            st.warning("No new metadata fields were returned for that batch.")


def render_library() -> None:
    h_l, h_r = st.columns([4, 1])
    with h_l:
        st.subheader("Personal Library & Commonplace")
        st.caption("Physical shelf catalog, ISBN lookup, reading progress, commonplace quotes/notes, and batch import.")
    with h_r:
        if st.button("Refresh", key="lib_refresh_btn", use_container_width=True):
            clear_sheet_cache()
            st.rerun()

    library_df = load_sheet_cached("Library")
    notes_df = load_sheet_cached("Book_Notes")

    t_cat, t_add, t_notes, t_imp = st.tabs([
        "Catalog & Shelves",
        "Add Book (ISBN Lookup)",
        "Commonplace Notes",
        "Bulk Import & Export",
    ])

    with t_cat:
        _render_catalog(library_df, notes_df)
    with t_add:
        _render_add_book(library_df)
    with t_notes:
        _render_commonplace_notes(library_df, notes_df)
    with t_imp:
        _render_bulk_import(library_df, notes_df)
