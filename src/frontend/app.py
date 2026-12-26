"""ShelfSense — Retail Demand & Smart Restock App.

Warm, mobile-first retail storefront assistant designed for everyday shop owners.
Zero developer terminology is surfaced in the user interface.
"""

from __future__ import annotations

import html
import os
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

API_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
PLOTLY_CFG = {"displayModeBar": False, "responsive": True}

st.set_page_config(
    page_title="ShelfSense — Smart Restock for Shops",
    page_icon="🛍️",
    layout="wide",
    initial_sidebar_state="collapsed",
)


def inject_app_theme() -> None:
    st.markdown(
        """
        <style>
        /* Hide developer/Streamlit chrome so it feels like a real standalone app */
        #MainMenu, footer, header,
        [data-testid="stToolbar"],
        [data-testid="stDecoration"],
        [data-testid="stStatusWidget"],
        [data-testid="collapsedControl"],
        section[data-testid="stSidebar"] {
            display: none !important;
            visibility: hidden !important;
            height: 0 !important;
        }

        /* Subtle warm textured backdrop */
        html, body, [data-testid="stAppViewContainer"] {
            background-color: #f3f6f9 !important;
            background-image:
                radial-gradient(rgba(15, 118, 110, 0.06) 1px, transparent 1px),
                linear-gradient(180deg, #eef6f5 0%, #f3f6f9 260px, #f5f7fa 100%) !important;
            background-size: 20px 20px, 100% 100% !important;
            color: #0f172a !important;
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
        }

        .block-container {
            padding: 1.1rem 1rem 3.2rem 1rem !important;
            max-width: 1120px !important;
        }

        /* Clean brand hero banner with tactile diagonal sheen */
        .ss-hero {
            position: relative;
            overflow: hidden;
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.75rem;
            padding: 1.15rem 1.35rem;
            border-radius: 20px;
            background:
                repeating-linear-gradient(
                    135deg,
                    rgba(255, 255, 255, 0.05) 0px,
                    rgba(255, 255, 255, 0.05) 14px,
                    transparent 14px,
                    transparent 28px
                ),
                linear-gradient(125deg, #0b524c 0%, #0f766e 55%, #0d9488 100%);
            color: #ffffff;
            box-shadow: 0 12px 28px rgba(15, 118, 110, 0.18), 0 2px 6px rgba(15, 23, 42, 0.08);
            margin-bottom: 1rem;
        }
        .ss-hero-title {
            font-size: 1.35rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            line-height: 1.2;
            color: #ffffff;
        }
        .ss-hero-sub {
            font-size: 0.86rem;
            color: rgba(255, 255, 255, 0.86);
            margin-top: 0.18rem;
        }
        .ss-hero-badge {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            background: rgba(255, 255, 255, 0.18);
            backdrop-filter: blur(8px);
            border: 1px solid rgba(255, 255, 255, 0.30);
            color: #ffffff;
            padding: 0.32rem 0.8rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 600;
        }

        /* Crisp elevated surface cards */
        .ss-card {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 18px;
            padding: 1.15rem 1.2rem;
            box-shadow: 0 4px 16px rgba(15, 23, 42, 0.04), 0 1px 2px rgba(15, 23, 42, 0.03);
            margin-bottom: 0.85rem;
        }
        .ss-section-title {
            font-size: 1.1rem;
            font-weight: 800;
            color: #0f172a;
            letter-spacing: -0.015em;
            margin: 0.25rem 0 0.2rem 0;
        }
        .ss-section-sub {
            font-size: 0.86rem;
            color: #64748b;
            margin-bottom: 0.85rem;
        }

        /* Tactile KPI grid (4-col desktop, 2-col mobile) */
        .ss-kpi-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.8rem;
            margin: 0.35rem 0 1rem 0;
        }
        .ss-kpi {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 18px;
            padding: 1rem 1.05rem;
            box-shadow: 0 4px 14px rgba(15, 23, 42, 0.04);
            position: relative;
            overflow: hidden;
        }
        .ss-kpi::before {
            content: "";
            position: absolute;
            top: 0; left: 0; right: 0;
            height: 4px;
            border-radius: 18px 18px 0 0;
        }
        .ss-kpi-teal::before { background: linear-gradient(90deg, #0f766e, #14b8a6); }
        .ss-kpi-blue::before { background: linear-gradient(90deg, #0284c7, #38bdf8); }
        .ss-kpi-coral::before { background: linear-gradient(90deg, #dc2626, #f87171); }
        .ss-kpi-amber::before { background: linear-gradient(90deg, #d97706, #fbbf24); }
        .ss-kpi-label {
            font-size: 0.76rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: #64748b;
        }
        .ss-kpi-value {
            font-size: 1.55rem;
            font-weight: 800;
            color: #0f172a;
            margin-top: 0.3rem;
            line-height: 1.15;
            letter-spacing: -0.02em;
        }
        .ss-kpi-note {
            font-size: 0.76rem;
            color: #64748b;
            margin-top: 0.25rem;
        }

        /* Status pills */
        .ss-pill {
            display: inline-block;
            padding: 0.24rem 0.68rem;
            border-radius: 999px;
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.02em;
        }
        .ss-pill-now { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
        .ss-pill-soon { background: #fffbeb; color: #b45309; border: 1px solid #fde68a; }
        .ss-pill-good { background: #f0fdf4; color: #15803d; border: 1px solid #bbf7d0; }
        .ss-pill-info { background: #f0f9ff; color: #0369a1; border: 1px solid #bae6fd; }

        /* Restock item cards */
        .ss-item-card {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 16px;
            padding: 0.95rem 1.05rem;
            margin-bottom: 0.65rem;
            box-shadow: 0 3px 10px rgba(15, 23, 42, 0.035);
        }
        .ss-item-top {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.5rem;
            margin-bottom: 0.45rem;
        }
        .ss-item-name {
            font-size: 0.98rem;
            font-weight: 800;
            color: #0f172a;
        }
        .ss-bar-bg {
            width: 100%;
            height: 7px;
            background: #e2e8f0;
            border-radius: 999px;
            overflow: hidden;
            margin: 0.4rem 0 0.6rem 0;
        }
        .ss-bar-fill {
            height: 100%;
            border-radius: 999px;
        }
        .ss-item-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.5rem;
        }
        .ss-item-stat-label {
            font-size: 0.72rem;
            color: #64748b;
            font-weight: 600;
        }
        .ss-item-stat-val {
            font-size: 1rem;
            font-weight: 800;
            color: #0f172a;
        }
        .ss-buy-highlight {
            color: #0f766e !important;
        }

        /* Crisp pill navigation bar */
        div[role="radiogroup"] {
            display: flex !important;
            flex-wrap: wrap !important;
            gap: 0.28rem !important;
            padding: 0.34rem !important;
            background: #ffffff !important;
            border: 1px solid #e2e8f0 !important;
            border-radius: 16px !important;
            box-shadow: 0 2px 10px rgba(15, 23, 42, 0.03) !important;
            margin-bottom: 0.9rem !important;
        }
        div[role="radiogroup"] label {
            flex: 1 1 auto !important;
            justify-content: center !important;
            text-align: center !important;
            white-space: nowrap !important;
            padding: 0.46rem 0.58rem !important;
            border-radius: 11px !important;
            background: transparent !important;
            border: 1px solid transparent !important;
            color: #475569 !important;
            font-size: 0.82rem !important;
            font-weight: 650 !important;
            margin: 0 !important;
            cursor: pointer;
            transition: all 0.16s ease;
        }
        div[role="radiogroup"] label:hover {
            background: #f1f5f9 !important;
            color: #0f172a !important;
        }
        div[role="radiogroup"] label:has(input:checked) {
            background: #0f766e !important;
            color: #ffffff !important;
            box-shadow: 0 4px 10px rgba(15, 118, 110, 0.25) !important;
        }
        div[role="radiogroup"] label:has(input:checked) p {
            color: #ffffff !important;
        }
        div[role="radiogroup"] label > div:first-child,
        div[role="radiogroup"] label [data-baseweb="radio"],
        div[role="radiogroup"] label input[type="radio"],
        div[role="radiogroup"] label span:has(input[type="radio"]) {
            display: none !important;
            width: 0 !important;
            height: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
        }
        [data-testid="stAppViewContainer"], .main {
            overflow-x: hidden !important;
        }

        /* Form card polish */
        [data-testid="stForm"] {
            background: #ffffff !important;
            border: 1px solid #e2e8f0 !important;
            border-radius: 18px !important;
            padding: 1.25rem !important;
            box-shadow: 0 8px 24px rgba(15, 23, 42, 0.05) !important;
        }
        div.stButton > button,
        div.stDownloadButton > button,
        div.stFormSubmitButton > button {
            min-height: 46px !important;
            border-radius: 12px !important;
            font-weight: 700 !important;
            width: 100%;
            box-shadow: 0 2px 6px rgba(15, 23, 42, 0.06);
        }
        div.stButton > button[kind="primary"],
        div.stFormSubmitButton > button[kind="primary"] {
            background: linear-gradient(125deg, #0f766e 0%, #0d9488 100%) !important;
            border: none !important;
            color: #ffffff !important;
        }
        input, select, textarea {
            font-size: 16px !important; /* Prevents iOS Safari auto-zoom */
        }

        /* Auth welcome feature tiles */
        .ss-feature-grid {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 0.7rem;
            margin-top: 0.9rem;
        }
        .ss-feature-tile {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 16px;
            padding: 0.9rem;
            box-shadow: 0 2px 10px rgba(15, 23, 42, 0.03);
        }
        .ss-feature-icon { font-size: 1.35rem; margin-bottom: 0.3rem; }
        .ss-feature-title { font-size: 0.88rem; font-weight: 800; color: #0f172a; }
        .ss-feature-text { font-size: 0.78rem; color: #64748b; margin-top: 0.18rem; line-height: 1.35; }

        /* Pricing cards */
        .ss-plan-card {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 18px;
            padding: 1.15rem;
            box-shadow: 0 4px 14px rgba(15, 23, 42, 0.04);
            margin-bottom: 0.7rem;
        }
        .ss-plan-card-featured {
            border: 2px solid #0f766e;
            background: linear-gradient(180deg, #f0fdfa 0%, #ffffff 42%);
        }
        .ss-plan-price {
            font-size: 1.65rem;
            font-weight: 800;
            color: #0f172a;
            margin: 0.25rem 0;
        }

        /* Notice strip */
        .ss-notice {
            background: #fffbeb;
            border: 1px solid #fde68a;
            color: #92400e;
            padding: 0.65rem 0.9rem;
            border-radius: 12px;
            font-size: 0.84rem;
            font-weight: 600;
            margin-bottom: 0.8rem;
        }

        /* Mobile breakpoints */
        @media (max-width: 768px) {
            .block-container {
                padding: 0.75rem 0.65rem 3rem 0.65rem !important;
            }
            .ss-hero {
                padding: 0.95rem 1.05rem;
                border-radius: 16px;
            }
            .ss-hero-title { font-size: 1.16rem; }
            .ss-kpi-grid {
                grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
                gap: 0.55rem !important;
            }
            .ss-kpi { padding: 0.85rem 0.85rem; }
            .ss-kpi-value { font-size: 1.25rem !important; }
            .ss-item-grid {
                grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
            }
            .ss-feature-grid {
                grid-template-columns: 1fr !important;
            }
            div[role="radiogroup"] {
                flex-wrap: nowrap !important;
                overflow-x: auto !important;
                -webkit-overflow-scrolling: touch;
                scrollbar-width: none;
            }
            div[role="radiogroup"]::-webkit-scrollbar {
                display: none;
            }
            div[role="radiogroup"] label {
                flex: 0 0 auto !important;
                padding: 0.48rem 0.82rem !important;
                font-size: 0.83rem !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _headers() -> dict[str, str]:
    token = st.session_state.get("token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def _friendly_error(status_code: int, raw_detail: Any) -> str:
    """Convert backend errors into calm, human-friendly shop-owner messages."""
    if isinstance(raw_detail, list) and raw_detail:
        msg = str(raw_detail[0].get("msg", "")).lower()
        if "email" in msg:
            return "Please enter a valid email address (for example, name@gmail.com)."
        if "at least 8" in msg:
            return "Password must be at least 8 characters long."
        if "at least 2" in msg:
            return "Please fill in your shop name and full name."
        return "Please check the details you entered and try again."
    text_msg = str(raw_detail or "")
    low = text_msg.lower()
    if status_code == 401:
        return "Incorrect email or password. Please try again."
    if status_code == 409:
        return "An account with this email already exists. Try signing in instead."
    if status_code == 429:
        return "Too many sign-in attempts. Please wait a few minutes and try again."
    if status_code == 402:
        return "You have reached your current plan limit. Visit Account to upgrade."
    if "negative" in low:
        return "Sales numbers cannot be negative. Please check your file and upload again."
    if "unparseable dates" in low:
        return "Some dates in your file could not be read. Please use YYYY-MM-DD or DD/MM/YYYY format."
    if "empty" in low:
        return "This file looks empty. Please choose a file with your sales rows."
    if "no sales data" in low:
        return "Add your sales data first, or try our Sample Store to explore."
    if "at least 14" in low:
        return "Please upload at least 2 weeks of daily sales so we can spot your buying pattern."
    return "Something went wrong. Please try again in a moment."


def _api(method: str, path: str, **kwargs) -> tuple[bool, Any]:
    url = f"{API_URL}{path}"
    headers = kwargs.pop("headers", {})
    headers.update(_headers())
    try:
        resp = requests.request(method, url, headers=headers, timeout=120, **kwargs)
    except requests.RequestException:
        return False, "We could not connect right now. Please check your connection and try again."
    if resp.status_code >= 400:
        try:
            raw_detail = resp.json().get("detail", resp.text)
        except Exception:
            raw_detail = resp.text
        return False, _friendly_error(resp.status_code, raw_detail)
    if "text/csv" in resp.headers.get("content-type", ""):
        return True, resp.content
    return True, resp.json()


def _fmt_inr(value: float | int) -> str:
    return f"₹{value:,.0f}"


def _sample_sales_csv() -> bytes:
    return (
        "date,product,sales,price,category\n"
        "2026-11-01,Basmati Rice 5kg,12,420,Grocery\n"
        "2026-11-02,Basmati Rice 5kg,15,420,Grocery\n"
        "2026-11-01,Sunflower Oil 1L,8,165,Grocery\n"
    ).encode("utf-8")


def _sample_inventory_csv() -> bytes:
    return (
        "product,on_hand,on_order,lead_time_days,unit_cost\n"
        "Basmati Rice 5kg,35,20,5,340\n"
        "Sunflower Oil 1L,12,0,4,132\n"
    ).encode("utf-8")


def _kpi_strip(items: list[tuple[str, str, str, str]]) -> None:
    html_cards = "".join(
        f'<div class="ss-kpi ss-kpi-{color}">'
        f'<div class="ss-kpi-label">{html.escape(label)}</div>'
        f'<div class="ss-kpi-value">{html.escape(value)}</div>'
        f'<div class="ss-kpi-note">{html.escape(note)}</div></div>'
        for color, label, value, note in items
    )
    st.markdown(f'<div class="ss-kpi-grid">{html_cards}</div>', unsafe_allow_html=True)


def _friendly_urgency(code: str) -> tuple[str, str]:
    if code == "CRITICAL":
        return "Order Now", "ss-pill-now"
    if code == "LOW":
        return "Order Soon", "ss-pill-soon"
    return "In Stock", "ss-pill-good"


def _human_chart_layout(fig: go.Figure, title: str, y_title: str = "", height: int = 310) -> go.Figure:
    fig.update_layout(
        title={"text": title, "font": {"size": 15, "color": "#0f172a"}, "x": 0.02},
        template="plotly_white",
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        margin={"l": 44, "r": 16, "t": 44, "b": 34},
        height=height,
        xaxis={"showgrid": False, "title": "", "tickfont": {"color": "#64748b"}},
        yaxis={"gridcolor": "#f1f5f9", "title": y_title, "tickfont": {"color": "#64748b"}},
        font={"family": "Inter, sans-serif", "color": "#334155"},
        legend={"orientation": "h", "y": -0.22, "x": 0, "font": {"size": 12}},
    )
    return fig


def render_auth_screen() -> None:
    st.markdown(
        """
        <div class="ss-hero">
            <div>
                <div class="ss-hero-title">🛍️ ShelfSense</div>
                <div class="ss-hero-sub">Know what to restock, how much to buy, and when — right from your phone.</div>
            </div>
            <span class="ss-hero-badge">Built for Retail Shops</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_login, tab_signup = st.tabs(["Sign In", "Create Free Account"])
    with tab_login:
        with st.form("login_form"):
            st.markdown("#### Welcome back")
            email = st.text_input("Email Address", placeholder="owner@yourshop.com")
            password = st.text_input("Password", type="password", placeholder="Enter your password")
            submitted = st.form_submit_button("Sign In to My Shop", type="primary")
        if submitted:
            if not email.strip() or not password:
                st.error("Please enter both your email and password.")
            else:
                ok, data = _api("POST", "/auth/login", json={"email": email.strip(), "password": password})
                if ok:
                    st.session_state["token"] = data["access_token"]
                    st.session_state["user"] = data["user"]
                    st.session_state["shop"] = data["shop"]
                    st.rerun()
                else:
                    st.error(data)

    with tab_signup:
        with st.form("signup_form"):
            st.markdown("#### Start your 6-week free shop trial")
            shop_name = st.text_input("Shop Name", placeholder="e.g. Lakshmi Super Mart")
            full_name = st.text_input("Your Full Name", placeholder="e.g. Rajesh Kumar")
            email = st.text_input("Email Address", placeholder="you@gmail.com")
            password = st.text_input("Create Password", type="password", placeholder="At least 8 characters")
            lead_time = st.number_input("Usual Supplier Delivery Time (days)", min_value=1, max_value=60, value=7)
            submitted = st.form_submit_button("Create My Shop", type="primary")
        if submitted:
            if len(shop_name.strip()) < 2 or len(full_name.strip()) < 2:
                st.error("Please enter your shop name and full name.")
            elif len(password) < 8:
                st.error("Password must be at least 8 characters long.")
            else:
                ok, data = _api(
                    "POST",
                    "/auth/signup",
                    json={
                        "shop_name": shop_name.strip(),
                        "full_name": full_name.strip(),
                        "email": email.strip(),
                        "password": password,
                        "default_lead_time_days": int(lead_time),
                        "default_service_level": 0.90,
                    },
                )
                if ok:
                    st.session_state["token"] = data["access_token"]
                    st.session_state["user"] = data["user"]
                    st.session_state["shop"] = data["shop"]
                    st.rerun()
                else:
                    st.error(data)

    st.markdown(
        """
        <div class="ss-feature-grid">
            <div class="ss-feature-tile">
                <div class="ss-feature-icon">📋</div>
                <div class="ss-feature-title">Clear Daily Order List</div>
                <div class="ss-feature-text">See exactly which items are running low and how many units to buy.</div>
            </div>
            <div class="ss-feature-tile">
                <div class="ss-feature-icon">🔒</div>
                <div class="ss-feature-title">Private to Your Shop</div>
                <div class="ss-feature-text">Your sales, prices, and stock stay completely separated from every other store.</div>
            </div>
            <div class="ss-feature-tile">
                <div class="ss-feature-icon">📱</div>
                <div class="ss-feature-title">Works on Any Phone</div>
                <div class="ss-feature-text">Check your store reports and approve reorders smoothly on mobile or desktop.</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_home(summary: dict[str, Any]) -> None:
    if summary.get("active_skus", 0) == 0:
        st.markdown(
            """
            <div class="ss-card">
                <div class="ss-section-title">Welcome! Let’s set up your store</div>
                <div class="ss-section-sub">Upload your sales sheet in <b>Add Data</b>, or tap <b>Try Sample Store</b> to explore everything right away.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("Explore with Sample Store", type="primary"):
            ok, _ = _api("POST", "/data/load-demo")
            if ok:
                _api("POST", "/forecasts/run", json={"horizon_days": 28, "engine": "auto"})
                st.rerun()
        return

    if summary.get("latest_is_demo"):
        st.markdown(
            '<div class="ss-notice">Viewing a <b>Sample Store</b>. Add your own sales file under <b>Add Data</b> for live recommendations.</div>',
            unsafe_allow_html=True,
        )

    _kpi_strip(
        [
            ("teal", "Total Sales Value", _fmt_inr(summary["total_revenue"]), f"Last {summary['days_of_history']} days"),
            ("blue", "Units Sold", f"{summary['total_units']:,.0f}", f"Across {summary['active_skus']} items"),
            ("coral", "Order Now", str(summary["critical_skus"]), f"{summary['order_skus']} items to restock"),
            ("amber", "Estimated Buy", _fmt_inr(summary["est_reorder_cost"]), f"{summary['total_order_units']:,} units"),
        ]
    )

    ok_t, trend = _api("GET", "/analytics/daily-trend", params={"days": 60})
    ok_cat, cat_rep = _api("GET", "/analytics/sql-reports/category_performance")
    ok_pulse, pulse = _api("GET", "/analytics/live-pulse")

    if ok_pulse and pulse.get("has_data"):
        p_pct = float(pulse.get("pace_pct", 0))
        bg = "#f0fdf4" if p_pct >= 0 else "#fffbeb"
        bd = "#bbf7d0" if p_pct >= 0 else "#fde68a"
        fg = "#166534" if p_pct >= 0 else "#92400e"
        fest_html = ""
        fests = pulse.get("upcoming_festivals", [])
        if fests:
            f0 = fests[0]
            when = "Today" if f0["days_away"] == 0 else (f"in {f0['days_away']} day" if f0["days_away"] == 1 else f"in {f0['days_away']} days")
            fest_html = f'<div style="margin-top:0.28rem;font-size:0.8rem;color:#0f766e;">🎉 <b>{html.escape(f0["name"])}</b> {when} — {html.escape(f0["boost_hint"])}</div>'
        weather = pulse.get("weather", {})
        w_html = f'<div style="margin-top:0.18rem;font-size:0.78rem;color:#475569;">☁️ {html.escape(weather.get("label", "Clear"))}: {html.escape(weather.get("demand_note", ""))}</div>'
        st.markdown(
            f"""
            <div style="background:{bg};border:1px solid {bd};color:{fg};border-radius:14px;padding:0.75rem 1rem;margin-bottom:0.85rem;">
                <div style="font-weight:700;font-size:0.9rem;">⚡ {html.escape(pulse.get("pace_label", ""))}</div>
                {fest_html}
                {w_html}
            </div>
            """,
            unsafe_allow_html=True,
        )

    col1, col2 = st.columns([3, 2])
    with col1:
        if ok_t and trend:
            tdf = pd.DataFrame(trend)
            fig = go.Figure(
                go.Scatter(
                    x=tdf["date"],
                    y=tdf["total_revenue"],
                    mode="lines",
                    fill="tozeroy",
                    line={"color": "#0f766e", "width": 2.8},
                    fillcolor="rgba(15, 118, 110, 0.14)",
                    name="Sales (₹)",
                )
            )
            st.plotly_chart(
                _human_chart_layout(fig, "Recent Sales Trend", "₹", height=300),
                use_container_width=True,
                config=PLOTLY_CFG,
            )

    with col2:
        if ok_cat and cat_rep.get("rows"):
            cdf = pd.DataFrame(cat_rep["rows"])
            palette = ["#0f766e", "#0284c7", "#d97706", "#e11d48", "#7c3aed", "#059669"]
            fig_c = px.pie(
                cdf,
                names="category",
                values="estimated_revenue",
                hole=0.56,
                color_discrete_sequence=palette,
            )
            fig_c.update_layout(
                title={"text": "Sales by Category", "font": {"size": 15, "color": "#0f172a"}, "x": 0.02},
                paper_bgcolor="#ffffff",
                plot_bgcolor="#ffffff",
                margin={"l": 10, "r": 10, "t": 44, "b": 14},
                height=300,
                legend={"orientation": "h", "y": -0.14, "font": {"size": 11}},
            )
            st.plotly_chart(fig_c, use_container_width=True, config=PLOTLY_CFG)

    # Calm quick summary list of top items needing attention
    ok_ro, ro_data = _api("GET", "/reorder/latest", params={"only_order_today": True})
    if ok_ro and ro_data.get("items"):
        st.markdown('<div class="ss-section-title">Needs Attention Today</div>', unsafe_allow_html=True)
        for item in ro_data["items"][:4]:
            label, pill_cls = _friendly_urgency(item["urgency"])
            st.markdown(
                f"""
                <div class="ss-item-card">
                    <div class="ss-item-top">
                        <span class="ss-item-name">{html.escape(item['sku'])}</span>
                        <span class="ss-pill {pill_cls}">{label} · Buy {item['order_qty']}</span>
                    </div>
                    <div style="font-size:0.82rem;color:#64748b;">
                        In shop: <b>{item['on_hand']:.0f}</b> &nbsp;·&nbsp;
                        On the way: <b>{item['on_order']:.0f}</b> &nbsp;·&nbsp;
                        Covers about <b>{item['days_of_cover']} days</b>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )


def render_order_list() -> None:
    st.markdown('<div class="ss-section-title">Your Order List</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="ss-section-sub">Adjust live stock right from the aisle, group orders by supplier, or plan within your weekly budget.</div>',
        unsafe_allow_html=True,
    )

    tab_items, tab_sup, tab_budget = st.tabs(["Restock Items", "Send to Suppliers", "Budget Plan"])

    with tab_items:
        c1, c2, c3 = st.columns([2, 1.5, 1.2])
        with c1:
            search_q = st.text_input("Find item", placeholder="Search product...", label_visibility="collapsed")
        with c2:
            flt = st.selectbox("Show", ["Items to Order", "Order Now Only", "All Products"], label_visibility="collapsed")
        with c3:
            if st.button("Refresh List", type="primary"):
                with st.spinner("Updating your latest order list..."):
                    ok_r, err_r = _api("POST", "/forecasts/run", json={"horizon_days": 28, "engine": "auto"})
                if ok_r:
                    st.success("Your order list is updated!")
                    st.rerun()
                else:
                    st.error(err_r)

        only_order = flt != "All Products"
        ok_ro, ro_data = _api("GET", "/reorder/latest", params={"only_order_today": only_order})
        if not ok_ro:
            st.info("No order list yet. Open **Add Data** to add your sales, then tap **Refresh List**.")
            return

        items = ro_data["items"]
        if flt == "Order Now Only":
            items = [i for i in items if i["urgency"] == "CRITICAL"]
        if search_q.strip():
            needle = search_q.strip().lower()
            items = [i for i in items if needle in i["sku"].lower()]

        if ro_data.get("is_demo"):
            st.markdown(
                '<div class="ss-notice">Showing <b>Sample Store</b> quantities. Upload your own sales and stock for real purchases.</div>',
                unsafe_allow_html=True,
            )
        elif any(i.get("stock_source") == "SIMULATED" for i in items):
            st.markdown(
                '<div class="ss-notice">Some stock counts are <b>Estimated</b>. Tap <b>−</b> or <b>+</b> below to enter your real shelf count.</div>',
                unsafe_allow_html=True,
            )

        if not items:
            st.success("Everything looks well stocked right now!")
        else:
            for item in items:
                label, pill_cls = _friendly_urgency(item["urgency"])
                target_level = max(1.0, item["demand_over_lead_time"] + item["safety_stock"])
                stock_pct = min(100, int(round((item["inventory_position"] / target_level) * 100)))
                bar_color = "#dc2626" if item["urgency"] == "CRITICAL" else ("#d97706" if item["urgency"] == "LOW" else "#16a34a")
                est_note = ' <span class="ss-pill ss-pill-info">Est. Stock</span>' if item.get("stock_source") == "SIMULATED" else ""
                sd = item.get("stockout_in_days")
                days_left = (f"{sd} day" if sd == 1 else f"{sd} days") if sd is not None else "Plenty"
                cost_txt = _fmt_inr(item["estimated_order_cost"]) if item.get("estimated_order_cost") else "—"

                st.markdown(
                    f"""
                    <div class="ss-item-card">
                        <div class="ss-item-top">
                            <span class="ss-item-name">{html.escape(item['sku'])}{est_note}</span>
                            <span class="ss-pill {pill_cls}">{label}</span>
                        </div>
                        <div class="ss-bar-bg">
                            <div class="ss-bar-fill" style="width:{stock_pct}%; background:{bar_color};"></div>
                        </div>
                        <div class="ss-item-grid">
                            <div>
                                <div class="ss-item-stat-label">Buy Today</div>
                                <div class="ss-item-stat-val ss-buy-highlight">{item['order_qty']} units</div>
                            </div>
                            <div>
                                <div class="ss-item-stat-label">In Shop / Coming</div>
                                <div class="ss-item-stat-val">{item['on_hand']:.0f} / {item['on_order']:.0f}</div>
                            </div>
                            <div>
                                <div class="ss-item-stat-label">Runs Out In</div>
                                <div class="ss-item-stat-val">{days_left}</div>
                            </div>
                            <div>
                                <div class="ss-item-stat-label">Est. Cost</div>
                                <div class="ss-item-stat-val">{cost_txt}</div>
                            </div>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                b1, b2, b3, b4 = st.columns(4)
                for col, delta, caption in ((b1, -5, "−5 Stock"), (b2, -1, "−1 Stock"), (b3, 1, "+1 Stock"), (b4, 5, "+5 Stock")):
                    if col.button(caption, key=f"adj_{item['sku']}_{delta}"):
                        ok_adj, _ = _api("PATCH", f"/inventory/{item['sku']}/adjust", json={"delta": delta})
                        if ok_adj:
                            st.rerun()

            ok_csv, csv_bytes = _api(
                "GET",
                "/reorder/export-csv",
                params={"run_id": ro_data["run_id"], "only_order_today": only_order},
            )
            if ok_csv:
                st.download_button(
                    "Download Order List (Excel / CSV)",
                    data=csv_bytes,
                    file_name="order_list.csv",
                    mime="text/csv",
                )

    with tab_sup:
        ok_po, po_data = _api("GET", "/orders/purchase-orders")
        if not ok_po or not po_data.get("suppliers"):
            st.info("No pending supplier orders right now.")
        else:
            st.caption(f"Total across all suppliers: **{po_data['total_units']:,} units** · **{_fmt_inr(po_data['total_cost'])}**")
            for sup in po_data["suppliers"]:
                st.markdown(
                    f"""
                    <div class="ss-item-card">
                        <div class="ss-item-top">
                            <span class="ss-item-name">🚚 {html.escape(sup['supplier_name'])}</span>
                            <span class="ss-pill ss-pill-info">{sup['total_units']} units · {_fmt_inr(sup['total_cost'])}</span>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                with st.expander("Preview Order Message", expanded=False):
                    st.text_area(
                        "Message",
                        value=sup["whatsapp_message"],
                        height=130,
                        label_visibility="collapsed",
                        key=f"msg_{sup['supplier_name']}",
                    )
                st.link_button("Open in WhatsApp to Send", sup["whatsapp_url"], use_container_width=True)

    with tab_budget:
        budget_val = st.number_input("Weekly Purchase Budget (₹)", min_value=0, value=20000, step=1000)
        ok_bp, bp = _api("GET", "/orders/budget-plan", params={"budget_inr": float(budget_val)})
        if ok_bp:
            _kpi_strip(
                [
                    ("teal", "Budget", _fmt_inr(bp["budget_inr"] or 0), "Your weekly limit"),
                    ("blue", "Buy Now Spend", _fmt_inr(bp["spent_inr"]), f"{len(bp['buy_now'])} priority items"),
                    ("amber", "Left Over", _fmt_inr(bp["remaining_inr"] or 0), "Remaining cash"),
                    ("coral", "Can Wait", str(len(bp["defer"])), "Next order cycle"),
                ]
            )
            if bp["buy_now"]:
                st.markdown("#### Priority — Buy Within Budget")
                st.dataframe(
                    pd.DataFrame(bp["buy_now"]).rename(
                        columns={
                            "product_name": "Product",
                            "order_qty": "Buy Qty",
                            "days_of_cover": "Days Left",
                            "estimated_cost": "Est. Cost (₹)",
                        }
                    )[["Product", "Buy Qty", "Days Left", "Est. Cost (₹)"]],
                    use_container_width=True,
                    hide_index=True,
                )
            if bp["defer"]:
                st.markdown("#### Hold for Next Cycle")
                st.dataframe(
                    pd.DataFrame(bp["defer"]).rename(
                        columns={
                            "product_name": "Product",
                            "order_qty": "Buy Qty",
                            "days_of_cover": "Days Left",
                            "estimated_cost": "Est. Cost (₹)",
                        }
                    )[["Product", "Buy Qty", "Days Left", "Est. Cost (₹)"]],
                    use_container_width=True,
                    hide_index=True,
                )


def render_demand_outlook() -> None:
    st.markdown('<div class="ss-section-title">Upcoming Demand Outlook</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="ss-section-sub">Compare past sales against expected customer demand for the next few weeks.</div>',
        unsafe_allow_html=True,
    )
    ok_runs, runs = _api("GET", "/forecasts/runs")
    if not ok_runs or not runs:
        st.info("Tap **Refresh Order List** in **Order List** first to generate your demand outlook.")
        return
    run = runs[0]
    ok_p, prods = _api("GET", "/data/products")
    if not ok_p or not prods:
        return

    name_map = {p["sku"]: (p.get("name") or p["sku"]) for p in prods}
    options = {f"{name_map[p['sku']]}": p["sku"] for p in prods}
    chosen_label = st.selectbox("Choose Product", list(options.keys()))
    sku = options[chosen_label]

    ok_h, hist = _api("GET", "/data/sales-history", params={"sku": sku, "days": 60})
    ok_f, fc = _api("GET", f"/forecasts/runs/{run['id']}/series", params={"sku": sku})
    if not (ok_h and ok_f):
        st.error("Could not load demand outlook right now.")
        return

    hdf = pd.DataFrame(hist)
    fdf = pd.DataFrame(fc)
    if not fdf.empty:
        _kpi_strip(
            [
                ("teal", "Next 7 Days", f"{fdf.head(7)['p50'].sum():,.0f}", "Expected units"),
                ("blue", "Next 4 Weeks", f"{fdf['p50'].sum():,.0f}", "Expected units"),
                ("amber", "Busy Day High", f"{fdf['p90'].max():,.0f}", "Plan buffer up to"),
                ("coral", "Slow Day Low", f"{fdf['p10'].min():,.0f}", "Typical minimum"),
            ]
        )

    fig = go.Figure()
    if not hdf.empty:
        fig.add_trace(
            go.Scatter(
                x=hdf["date"],
                y=hdf["sales"],
                mode="lines+markers",
                name="Past Sales",
                line={"color": "#0284c7", "width": 2.2},
                marker={"size": 4},
            )
        )
    if not fdf.empty:
        fig.add_trace(go.Scatter(x=fdf["target_date"], y=fdf["p90"], mode="lines", line={"width": 0}, showlegend=False))
        fig.add_trace(
            go.Scatter(
                x=fdf["target_date"],
                y=fdf["p10"],
                mode="lines",
                line={"width": 0},
                fill="tonexty",
                fillcolor="rgba(15, 118, 110, 0.16)",
                name="Possible Range",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=fdf["target_date"],
                y=fdf["p50"],
                mode="lines+markers",
                name="Expected Sales",
                line={"color": "#0f766e", "width": 2.8},
                marker={"size": 4},
            )
        )
    st.plotly_chart(
        _human_chart_layout(fig, f"{chosen_label} — Sales & Outlook", "Units", height=360),
        use_container_width=True,
        config=PLOTLY_CFG,
    )


def render_reports() -> None:
    st.markdown('<div class="ss-section-title">Store Reports</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="ss-section-sub">Easy summaries of your sales, busiest days, and best-selling items.</div>',
        unsafe_allow_html=True,
    )

    friendly_reports = {
        "Monthly Sales Summary": ("monthly_sales_trend", "Month-by-month units sold and estimated sales value."),
        "Sales by Category": ("category_performance", "How each product group performs in your store."),
        "Best & Slow Sellers": ("top_and_slow_skus", "See which products move fastest and which sit on shelves."),
        "Weekday vs Weekend": ("weekday_vs_weekend", "Compare typical sales on weekends against weekdays."),
        "Festival & Offer Days": ("event_festival_lift", "See how much extra demand arrives on special days."),
        "Restock Budget Summary": ("reorder_budget_summary", "Total units and estimated spend grouped by urgency."),
        "Low Stock Watchlist": ("stockout_risk_items", "Items closest to running out if not ordered soon."),
    }

    choice = st.selectbox("Pick a Report", list(friendly_reports.keys()))
    rep_key, rep_desc = friendly_reports[choice]
    st.caption(rep_desc)

    ok_rep, rep = _api("GET", f"/analytics/sql-reports/{rep_key}")
    if not ok_rep:
        st.info("Add sales data first to view this report.")
        return

    rows = rep.get("rows", [])
    if not rows:
        st.info("No data available for this report yet.")
        return

    df = pd.DataFrame(rows)
    # Clean column titles into human-readable labels
    rename_cols = {
        "month": "Month",
        "active_skus": "Products",
        "total_units": "Units Sold",
        "estimated_revenue": "Sales Value (₹)",
        "category": "Category",
        "sku_count": "Products",
        "avg_daily_units_per_sku": "Avg / Day",
        "sku": "Item Code",
        "product_name": "Product",
        "avg_daily_units": "Avg / Day",
        "zero_sales_days": "No-Sale Days",
        "observed_days": "Total Days",
        "day_type": "Day Type",
        "sku_day_rows": "Records",
        "day_flag": "Day Type",
        "urgency": "Priority",
        "total_order_units": "Units to Buy",
        "total_estimated_cost": "Est. Cost (₹)",
        "avg_days_of_cover": "Avg Days Left",
        "on_hand": "In Shop",
        "on_order": "On the Way",
        "lead_time_days": "Delivery Days",
        "demand_over_lead_time": "Expected Need",
        "safety_stock": "Extra Buffer",
        "order_qty": "Buy Qty",
        "days_of_cover": "Days Left",
        "stockout_in_days": "Runs Out In (Days)",
        "stock_source": "Stock Basis",
    }
    df = df.rename(columns={k: v for k, v in rename_cols.items() if k in df.columns})
    if "Priority" in df.columns:
        df["Priority"] = df["Priority"].map({"CRITICAL": "Order Now", "LOW": "Order Soon", "OK": "In Stock"}).fillna(df["Priority"])
    if "Stock Basis" in df.columns:
        df["Stock Basis"] = df["Stock Basis"].map({"SIMULATED": "Estimated", "ACTUAL": "Uploaded"}).fillna(df["Stock Basis"])

    # Clean companion visual for key reports
    if rep_key == "top_and_slow_skus" and "Product" in df.columns and "Units Sold" in df.columns:
        top = df.head(8).sort_values("Units Sold", ascending=True)
        fig = px.bar(top, x="Units Sold", y="Product", orientation="h", color_discrete_sequence=["#0f766e"])
        st.plotly_chart(_human_chart_layout(fig, "Top Selling Products", "", height=280), use_container_width=True, config=PLOTLY_CFG)
    elif rep_key == "monthly_sales_trend" and "Month" in df.columns and "Sales Value (₹)" in df.columns:
        fig = px.bar(df, x="Month", y="Sales Value (₹)", color_discrete_sequence=["#0284c7"])
        st.plotly_chart(_human_chart_layout(fig, "Monthly Sales Value", "₹", height=270), use_container_width=True, config=PLOTLY_CFG)
    elif rep_key == "weekday_vs_weekend" and "Day Type" in df.columns:
        fig = px.bar(df, x="Day Type", y="Avg / Day", color_discrete_sequence=["#d97706"])
        st.plotly_chart(_human_chart_layout(fig, "Average Sales Pace", "Units", height=250), use_container_width=True, config=PLOTLY_CFG)

    st.dataframe(df, use_container_width=True, hide_index=True)

    ok_csv, csv_bytes = _api("GET", f"/analytics/sql-reports/{rep_key}/export-csv")
    if ok_csv:
        st.download_button(
            "Download Report (Excel / CSV)",
            data=csv_bytes,
            file_name=f"{choice.lower().replace(' ', '_')}.csv",
            mime="text/csv",
        )


def render_add_data() -> None:
    st.markdown('<div class="ss-section-title">Add Your Store Data</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="ss-section-sub">Upload your daily sales and current stock sheet. We keep a safe copy privately for your shop.</div>',
        unsafe_allow_html=True,
    )

    t1, t2 = st.columns(2)
    t1.download_button("Sample Sales Sheet", _sample_sales_csv(), "sales_sample.csv", "text/csv")
    t2.download_button("Sample Stock Sheet", _sample_inventory_csv(), "stock_sample.csv", "text/csv")

    st.markdown('<div class="ss-card"><div class="ss-item-name">Step 1 · Upload Past Sales</div></div>', unsafe_allow_html=True)
    sales_file = st.file_uploader("Choose your sales sheet (.csv)", type=["csv"], key="sales_up")
    if sales_file is not None and st.button("Save Sales Sheet", type="primary"):
        ok, res = _api(
            "POST",
            "/data/upload-sales",
            files={"file": (sales_file.name, sales_file.getvalue(), "text/csv")},
        )
        if ok:
            st.success(f"Saved {res['validation']['rows_ingested']} sales entries for {res['validation']['unique_skus']} products!")
        else:
            st.error(res)

    st.markdown('<div class="ss-card"><div class="ss-item-name">Step 2 · Upload Current Stock</div></div>', unsafe_allow_html=True)
    inv_file = st.file_uploader("Choose your stock sheet (.csv)", type=["csv"], key="inv_up")
    if inv_file is not None and st.button("Save Stock Sheet"):
        ok, res = _api(
            "POST",
            "/data/upload-inventory",
            files={"file": (inv_file.name, inv_file.getvalue(), "text/csv")},
        )
        if ok:
            st.success(f"Updated stock levels for {res['ingest']['upserted']} products!")
        else:
            st.error(res)

    st.divider()
    st.markdown("#### Just Looking Around?")
    if st.button("Try Sample Store (8 Products)"):
        ok, _ = _api("POST", "/data/load-demo")
        if ok:
            with st.spinner("Setting up your sample store..."):
                _api("POST", "/forecasts/run", json={"horizon_days": 28, "engine": "auto"})
            st.success("Sample store ready! Tap **Home** or **Order List**.")
        else:
            st.error("Could not load sample store right now.")


def render_store_health() -> None:
    st.markdown('<div class="ss-section-title">Store Health, Expiry & Alerts</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="ss-section-sub">Track expiring batches, spot demand shifts early, and share your morning summary on WhatsApp.</div>',
        unsafe_allow_html=True,
    )

    tab_health, tab_exp, tab_alerts = st.tabs(["Demand Health", "Expiry Dates", "Alerts & Digest"])

    with tab_health:
        ok_runs, runs = _api("GET", "/forecasts/runs")
        if not ok_runs or not runs:
            st.info("Refresh your order list first to see your store health summary.")
        else:
            run = runs[0]
            sim = run.get("simulation", {})
            ml_pol = sim.get("ml_policy", {})
            base_pol = sim.get("baseline_policy", {})

            ok_d, drift = _api("GET", "/drift/latest")
            status_label = "Healthy"
            status_note = "Steady customer demand"
            if ok_d:
                if drift["status"] == "DRIFT":
                    status_label = "Big Shift"
                    status_note = "Refresh order list soon"
                elif drift["status"] == "WARN":
                    status_label = "Slight Shift"
                    status_note = "Demand is changing"

            fill_rate = f"{ml_pol.get('fill_rate_pct', 0):.0f}%" if ml_pol else "—"
            saved_units = max(0, round(float(base_pol.get("stockout_units", 0)) - float(ml_pol.get("stockout_units", 0)))) if ml_pol and base_pol else 0

            _kpi_strip(
                [
                    ("teal", "Demand Status", status_label, status_note),
                    ("blue", "Orders Filled", fill_rate, "Estimated shelf availability"),
                    ("amber", "Shortages Avoided", f"{saved_units:,}", "Compared to simple average"),
                    ("coral", "Recent Change", f"{drift['mean_shift_pct']:+.1f}%" if ok_d else "—", "vs earlier weeks"),
                ]
            )

            if ok_d:
                top = drift.get("details", {}).get("top_shifted_skus", [])
                if top:
                    st.markdown('<div class="ss-section-title">Biggest Movers Recently</div>', unsafe_allow_html=True)
                    tdf = pd.DataFrame(top).rename(
                        columns={"sku": "Product", "ref_mean": "Earlier / Day", "cur_mean": "Recent / Day", "pct_change": "Change %"}
                    )
                    st.dataframe(tdf, use_container_width=True, hide_index=True)

            st.markdown(
                '<div class="ss-notice">Availability and shortage-avoided figures are estimates based on your past sales history.</div>',
                unsafe_allow_html=True,
            )

    with tab_exp:
        ok_b, batches = _api("GET", "/batches")
        if ok_b and batches:
            for b in batches:
                st_cls = "ss-pill-now" if b["status"] == "expired" else ("ss-pill-soon" if b["status"] == "expiring_soon" else "ss-pill-good")
                st_lbl = "Expired" if b["status"] == "expired" else (f"{b['days_to_expiry']}d left" if b["status"] == "expiring_soon" else f"{b['days_to_expiry']}d left")
                st.markdown(
                    f"""
                    <div class="ss-item-card">
                        <div class="ss-item-top">
                            <span class="ss-item-name">{html.escape(b['sku'])} · {html.escape(b['batch_code'])}</span>
                            <span class="ss-pill {st_cls}">{st_lbl}</span>
                        </div>
                        <div style="font-size:0.82rem;color:#64748b;">
                            Quantity: <b>{b['quantity']:.0f}</b> &nbsp;·&nbsp; Expires: <b>{b['expiry_date']}</b>
                            {(' · ' + html.escape(b['notes'])) if b.get('notes') else ''}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
        else:
            st.info("No expiry batches tracked yet. Add one below for pharmacy, dairy, or bakery items.")

        with st.form("add_batch_form"):
            st.markdown("#### Track a New Batch")
            b_sku = st.text_input("Product / Item Code", placeholder="e.g. PARA-500")
            b_code = st.text_input("Batch Name", value="BATCH-1")
            b_qty = st.number_input("Quantity", min_value=1, value=20)
            b_exp = st.date_input("Expiry Date")
            b_notes = st.text_input("Note (optional)", placeholder="e.g. Move to front shelf")
            add_sub = st.form_submit_button("Add Batch", type="primary")
        if add_sub and b_sku.strip():
            ok_ab, res_ab = _api(
                "POST",
                "/batches",
                json={
                    "sku": b_sku.strip(),
                    "batch_code": b_code.strip(),
                    "quantity": float(b_qty),
                    "expiry_date": str(b_exp),
                    "notes": b_notes.strip() or None,
                },
            )
            if ok_ab:
                st.success("Batch added!")
                st.rerun()
            else:
                st.error(res_ab)

    with tab_alerts:
        ac1, ac2 = st.columns(2)
        with ac1:
            if st.button("Prepare Morning Summary", type="primary"):
                ok_dg, dg = _api("POST", "/alerts/generate-digest")
                if ok_dg:
                    st.session_state["last_digest"] = dg
                    st.rerun()
        with ac2:
            if st.button("Mark All Read"):
                _api("POST", "/alerts/mark-all-read")
                st.rerun()

        dg_saved = st.session_state.get("last_digest")
        if dg_saved:
            st.text_area("Morning WhatsApp Summary", value=dg_saved["message"], height=130)
            st.link_button("Open in WhatsApp to Share", dg_saved["whatsapp_share_url"], use_container_width=True)

        ok_al, alerts = _api("GET", "/alerts")
        if ok_al and alerts:
            for a in alerts[:15]:
                sev_cls = "ss-pill-now" if a["severity"] == "high" else ("ss-pill-soon" if a["severity"] == "medium" else "ss-pill-info")
                st.markdown(
                    f"""
                    <div class="ss-item-card" style="opacity:{'0.72' if a['is_read'] else '1.0'};">
                        <div class="ss-item-top">
                            <span class="ss-item-name">{html.escape(a['title'])}</span>
                            <span class="ss-pill {sev_cls}">{'Read' if a['is_read'] else 'New'}</span>
                        </div>
                        <div style="font-size:0.83rem;color:#475569;white-space:pre-line;">{html.escape(a['message'])}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
        else:
            st.info("No alerts right now. You’ll see low-stock and expiry reminders here automatically.")


def render_account(overview: dict[str, Any]) -> None:
    st.markdown('<div class="ss-section-title">Account & Plans</div>', unsafe_allow_html=True)
    tab_shop, tab_plans, tab_sync = st.tabs(["Shop Preferences", "Membership Plans", "Connect Billing"])

    with tab_shop:
        with st.form("shop_settings_form"):
            new_name = st.text_input("Shop Name", value=overview["shop"]["name"])
            new_lt = st.number_input(
                "Usual Supplier Delivery Time (days)",
                min_value=1,
                max_value=60,
                value=int(overview["shop"]["default_lead_time_days"]),
            )
            weather_choice = st.selectbox(
                "Current Local Weather",
                ["Clear / Normal", "Rainy / Monsoon", "Hot / Heatwave"],
            )
            buffer_choice = st.select_slider(
                "Extra Stock Cushion",
                options=["Light (80%)", "Balanced (90%)", "Extra Safe (95%)"],
                value="Balanced (90%)",
            )
            save = st.form_submit_button("Save Changes", type="primary")
        if save:
            sl_val = {"Light (80%)": 0.80, "Balanced (90%)": 0.90, "Extra Safe (95%)": 0.95}[buffer_choice]
            w_val = {"Clear / Normal": "normal", "Rainy / Monsoon": "rainy", "Hot / Heatwave": "hot"}[weather_choice]
            ok, res = _api(
                "PATCH",
                "/shop/settings",
                json={
                    "name": new_name.strip(),
                    "default_lead_time_days": int(new_lt),
                    "default_service_level": sl_val,
                    "weather_condition": w_val,
                },
            )
            if ok:
                st.session_state["shop"] = res
                st.success("Shop preferences saved!")
            else:
                st.error(res)

        st.divider()
        if st.button("Sign Out"):
            st.session_state.clear()
            st.rerun()

    with tab_plans:
        st.markdown(
            '<div class="ss-notice">Preview billing mode — clicking a plan simulates an upgrade with <b>no real charge</b>.</div>',
            unsafe_allow_html=True,
        )
        ok_p, plans_data = _api("GET", "/billing/plans")
        ok_b, bill = _api("GET", "/billing/status")
        if ok_p and ok_b:
            sub = bill["subscription"]
            usage = bill["usage"]
            _kpi_strip(
                [
                    ("teal", "Your Plan", sub["plan_name"], "Active"),
                    ("blue", "Products Used", f"{usage['unique_skus_count']} / {usage['skus_limit']}", "Catalog size"),
                    ("amber", "Uploads Used", f"{usage['uploads_count']} / {usage['uploads_limit']}", "This month"),
                    ("coral", "Refreshes Used", f"{usage['forecasts_count']} / {usage['forecasts_limit']}", "This month"),
                ]
            )
            cols = st.columns(len(plans_data["plans"]))
            for col, p in zip(cols, plans_data["plans"]):
                featured = p["code"] == "growth"
                cls = "ss-plan-card ss-plan-card-featured" if featured else "ss-plan-card"
                with col:
                    st.markdown(
                        f"""
                        <div class="{cls}">
                            <div style="font-weight:800;font-size:1.05rem;color:#0f172a;">{p['name']}</div>
                            <div class="ss-plan-price">₹{p['price_inr_per_store_month']:,}<span style="font-size:0.8rem;font-weight:500;color:#64748b;"> / store / mo</span></div>
                            <div style="font-size:0.82rem;color:#475569;line-height:1.6;">
                                Up to <b>{p['max_skus']:,}</b> products<br>
                                Up to <b>{p['max_stores']}</b> store(s)<br>
                                <b>{p['max_uploads_per_month']}</b> uploads / month
                            </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    if st.button(f"Choose {p['name']}", key=f"upg_{p['code']}"):
                        ok_c, chk = _api("POST", "/billing/test-checkout", json={"plan_code": p["code"], "store_count": 1})
                        if ok_c:
                            sig = chk.pop("test_webhook_signature")
                            ok_w, wres = _api(
                                "POST", "/billing/test-webhook-confirm", json={"payload": chk, "signature": sig}
                            )
                            if ok_w:
                                st.success(f"Switched to {p['name']} (demo mode — no charge).")
                                st.rerun()
                            else:
                                st.error(wres)
                        else:
                            st.error(chk)

    with tab_sync:
        st.markdown(
            """
            <div class="ss-card">
                <div class="ss-item-name">Automatic Billing Sync</div>
                <div class="ss-section-sub" style="margin-bottom:0;">
                    Connect your billing counter software so every sale updates your stock automatically — no daily file uploads needed.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("Generate Store Sync Key", type="primary"):
            ok_sk, sk = _api("POST", "/integrations/pos-key/rotate")
            if ok_sk:
                st.session_state["new_sync_key"] = sk["sync_key"]
                st.success("New sync key created. Copy it now — it won’t be shown again.")
        if st.session_state.get("new_sync_key"):
            st.code(st.session_state["new_sync_key"], language=None)
        st.caption("Share this key privately with your billing software setup team.")


def render_app() -> None:
    shop = st.session_state.get("shop", {})
    user = st.session_state.get("user", {})

    ok_ov, overview = _api("GET", "/shop/overview")
    ok_sum, summary = _api("GET", "/analytics/summary")
    if not ok_ov:
        st.error(overview)
        if st.button("Back to Sign In"):
            st.session_state.clear()
            st.rerun()
        return

    crit_n = summary.get("critical_skus", 0) if ok_sum else 0
    badge_txt = f"{crit_n} to order now" if crit_n > 0 else "All stocked up"
    st.markdown(
        f"""
        <div class="ss-hero">
            <div>
                <div class="ss-hero-title">🛍️ {html.escape(shop.get('name', 'ShelfSense'))}</div>
                <div class="ss-hero-sub">Hi {html.escape(user.get('full_name', '').split(' ')[0] or 'there')} · Here’s how your store is doing today</div>
            </div>
            <span class="ss-hero-badge">{badge_txt}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    page = st.radio(
        "Navigation",
        ["Home", "Order List", "Demand", "Reports", "Add Data", "Health", "Account"],
        horizontal=True,
        label_visibility="collapsed",
    )

    if page == "Home":
        render_home(summary if ok_sum else {"active_skus": 0})
    elif page == "Order List":
        render_order_list()
    elif page == "Demand":
        render_demand_outlook()
    elif page == "Reports":
        render_reports()
    elif page == "Add Data":
        render_add_data()
    elif page == "Health":
        render_store_health()
    elif page == "Account":
        render_account(overview)


inject_app_theme()
if "token" not in st.session_state:
    render_auth_screen()
else:
    render_app()
