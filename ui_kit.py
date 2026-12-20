import streamlit as st

STUDY_CSS = """
<style>
    .stApp {
        background: radial-gradient(circle at top right, #141923 0%, #0D1117 60%, #090C10 100%);
        color: #E6EDF3;
    }
    h1, h2, h3 {
        letter-spacing: 0.02em;
    }
    .hub-title {
        font-size: 1.9rem;
        font-weight: 800;
        color: #F3E5AB;
        margin-bottom: 0.15rem;
    }
    .hub-sub {
        color: #9BA7B4;
        font-size: 0.9rem;
        margin-bottom: 1rem;
    }
    .card {
        background: rgba(22, 27, 34, 0.92);
        border: 1px solid rgba(212, 175, 55, 0.28);
        border-radius: 12px;
        padding: 14px 16px;
        margin-bottom: 10px;
    }
    .card-slate {
        background: rgba(22, 27, 34, 0.92);
        border: 1px solid rgba(148, 163, 184, 0.24);
        border-radius: 12px;
        padding: 14px 16px;
        margin-bottom: 10px;
    }
    .card-label {
        font-size: 0.72rem;
        text-transform: uppercase;
        letter-spacing: 0.09em;
        color: #9BA7B4;
        margin-bottom: 4px;
    }
    .card-val {
        font-size: 1.45rem;
        font-weight: 700;
        color: #F3E5AB;
    }
    .card-val-light {
        font-size: 1.45rem;
        font-weight: 700;
        color: #F8FAFC;
    }
    .quote-box {
        background: rgba(22, 27, 34, 0.95);
        border-left: 4px solid #D4AF37;
        border-radius: 8px;
        padding: 14px 18px;
        margin: 10px 0;
        font-style: italic;
        color: #E6EDF3;
        line-height: 1.55;
    }
    .stTabs [data-baseweb="tab"] {
        background-color: #161B22;
        border: 1px solid rgba(148, 163, 184, 0.2);
        border-radius: 8px 8px 0 0;
        padding: 8px 14px;
        color: #C9D1D9;
    }
    .stTabs [aria-selected="true"] {
        border-color: #D4AF37 !important;
        color: #F3E5AB !important;
    }
</style>
"""


def inject_theme() -> None:
    st.markdown(STUDY_CSS, unsafe_allow_html=True)


def kpi_card(label: str, value: str, sub: str = "", gold: bool = True) -> None:
    cls = "card" if gold else "card-slate"
    v_cls = "card-val" if gold else "card-val-light"
    sub_html = f'<div style="font-size:0.8rem;color:#9BA7B4;margin-top:3px;">{sub}</div>' if sub else ""
    st.markdown(
        f'<div class="{cls}"><div class="card-label">{label}</div>'
        f'<div class="{v_cls}">{value}</div>{sub_html}</div>',
        unsafe_allow_html=True,
    )
