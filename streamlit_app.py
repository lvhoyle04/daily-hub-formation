import streamlit as st

st.set_page_config(
    page_title="Daily Hub & Formation",
    page_icon="📖",
    layout="wide",
    initial_sidebar_state="collapsed",
)

from ui_kit import inject_theme
from data_store import record_login
from app_pages.command_center import render_command_center
from app_pages.fitness_and_diet import render_fitness_and_diet
from app_pages.faith_and_reading import render_faith_and_reading
from app_pages.library import render_library
from app_pages.field_manuals import render_field_manuals
from app_pages.admin_console import render_admin_console

inject_theme()

if "hub_user" not in st.session_state:
    st.session_state.hub_user = None
if "hub_is_admin" not in st.session_state:
    st.session_state.hub_is_admin = False

# ==========================================
# PIN AUTHENTICATION GATE
# ==========================================
if not st.session_state.hub_user:
    st.markdown('<div class="hub-title">📖 DAILY HUB & FORMATION</div>', unsafe_allow_html=True)
    st.markdown('<div class="hub-sub">Faith • Library • Discipline • Strategy Command Center</div>', unsafe_allow_html=True)

    c1, c2, c3 = st.columns([1, 1.2, 1])
    with c2:
        players_cfg = st.secrets.get("players", {"Lukas": {"pin": "0000", "is_admin": True}})
        player_names = list(players_cfg.keys())
        sel_player = st.selectbox("Profile", player_names)
        pin_input = st.text_input("4-Digit PIN", type="password", max_chars=4)
        if st.button("Enter Study", type="primary", use_container_width=True):
            rec = players_cfg.get(sel_player, {})
            if str(pin_input) == str(rec.get("pin", "")):
                st.session_state.hub_user = sel_player
                st.session_state.hub_is_admin = bool(rec.get("is_admin", False))
                record_login(sel_player, "Daily Hub & Formation")
                st.rerun()
            else:
                st.error("Invalid PIN.")
    st.stop()

# ==========================================
# AUTHENTICATED SHELL
# ==========================================
top_l, top_r = st.columns([5, 1])
with top_l:
    st.markdown('<div class="hub-title">📖 DAILY HUB & FORMATION</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="hub-sub">Signed in as <b>{st.session_state.hub_user}</b></div>', unsafe_allow_html=True)
with top_r:
    if st.button("Log Out", use_container_width=True):
        st.session_state.hub_user = None
        st.session_state.hub_is_admin = False
        st.rerun()

pages = [
    st.Page(render_command_center, title="Command Center", icon="🧭", url_path="command-center", default=True),
    st.Page(render_fitness_and_diet, title="Fitness & Diet", icon="🏋️", url_path="fitness-and-diet"),
    st.Page(render_faith_and_reading, title="Faith & Reading", icon="✝️", url_path="faith-and-reading"),
    st.Page(render_library, title="Library", icon="📚", url_path="library"),
    st.Page(render_field_manuals, title="Field Manuals", icon="🗂️", url_path="field-manuals"),
]

if st.session_state.hub_is_admin:
    pages.append(
        st.Page(render_admin_console, title="Admin & Maintenance", icon="🛠️", url_path="admin-console")
    )

pg = st.navigation(pages, position="top")
pg.run()
