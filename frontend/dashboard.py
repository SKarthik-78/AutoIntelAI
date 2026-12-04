from __future__ import annotations

import base64
import html
import inspect
import json
import os
import re
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
import streamlit as st

try:
    import plotly.express as px
    import plotly.graph_objects as go
except ImportError:
    px = None
    go = None

FRONTEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = FRONTEND_DIR.parent

if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

# ==========================================================
# Guarded imports - same fallback pattern used everywhere else
# in this project so this file works whether it's run as
# `frontend.dashboard_premium` or a bare script from /frontend.
# ==========================================================
try:
    from customer import (
        get_customers,
        add_customer as db_add_customer,
        update_customer as db_update_customer,
        customer_page,
    )
except ImportError:
    from frontend.customer import (
        get_customers,
        add_customer as db_add_customer,
        update_customer as db_update_customer,
        customer_page,
    )

# predict_risk is imported separately and defensively: some installs of
# customer.py don't (yet) expose it as a top-level name, which would
# otherwise crash this whole file with an ImportError before the app
# ever renders. If it's missing, fall back to the same logic customer.py
# itself uses (backend.prediction -> /predict API -> safe default).
try:
    try:
        from customer import predict_risk  # type: ignore[attr-defined]
    except ImportError:
        from frontend.customer import predict_risk  # type: ignore[attr-defined]
except ImportError:
    try:
        from backend.prediction import predict_vehicle_risk as _backend_predict_vehicle_risk
    except ImportError:
        _backend_predict_vehicle_risk = None

    def predict_risk(vehicle_data: Dict[str, Any]) -> Dict[str, Any]:
        """Local fallback used only when customer.py has no predict_risk."""
        if _backend_predict_vehicle_risk is not None:
            try:
                return _backend_predict_vehicle_risk(vehicle_data)
            except Exception:
                pass
        try:
            res = requests.post(f"{API_URL}/predict", json=vehicle_data, timeout=3)
            if res.status_code == 200:
                return res.json()
        except Exception:
            pass
        return {
            "predicted_issue": "Not Predicted",
            "risk_level": "Low",
            "recommended_action": "Regular maintenance recommended.",
            "confidence": 0.0,
            "model_used": "Unavailable",
        }

try:
    from settings import settings_page
except ImportError:
    from frontend.settings import settings_page

try:
    from login import login_page
except ImportError:
    from frontend.login import login_page

# Same access rules the API applies (admin: everything; customer: own bookings only).
# Used only by the offline fallback when the API server cannot be reached.
try:
    from session_access import filter_bookings as _filter_bookings, local_user as _local_user
except ImportError:
    try:
        from frontend.session_access import filter_bookings as _filter_bookings, local_user as _local_user
    except ImportError:
        _filter_bookings = None
        _local_user = None

try:
    from profile import profile_page
except ImportError:
    from frontend.profile import profile_page

try:
    from i18n import (
        t as _t,
        get_current_language,
        set_language,
        get_speech_language_code,
        TRANSLATIONS,
    )
except ImportError:
    from frontend.i18n import (
        t as _t,
        get_current_language,
        set_language,
        get_speech_language_code,
        TRANSLATIONS,
    )

try:
    from shared_logic import generate_vehicle_report_pdf as _shared_generate_pdf
except ImportError:
    from frontend.shared_logic import generate_vehicle_report_pdf as _shared_generate_pdf

try:
    import speech_recognition as sr
except ImportError:
    sr = None

try:
    import pyttsx3
except ImportError:
    pyttsx3 = None

try:
    from fpdf import FPDF  # noqa: F401  (availability probe only)
    _FPDF_AVAILABLE = True
except ImportError:
    _FPDF_AVAILABLE = False

try:
    from voice.speech_to_text import listen as voice_stt_listen
except Exception:
    voice_stt_listen = None

try:
    from voice.text_to_speech import text_to_speech as voice_piper_tts
except Exception:
    voice_piper_tts = None


# ==========================================================
# New translation keys, layered on top of i18n.TRANSLATIONS.
# Falls back to English, then to the raw key, exactly like t().
# ==========================================================
EXTRA_TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "English": {
        "nav_home": "Overview",
        "nav_alerts": "Alerts",
        "nav_assistant": "AI Assistant",
        "nav_analytics": "Vehicle Insights",
        "nav_reports": "Reports",
        "nav_add_customer": "Add Customer",
        "nav_logout": "Logout",
        "nav_bookings": "Service Booking",
        "kpi_total": "Total Customers",
        "kpi_high_risk": "High Risk Vehicles",
        "kpi_avg_battery": "Avg. Battery Health",
        "kpi_service_due": "Service Due",
        "home_welcome": "Welcome back",
        "home_sub": "Here's what's happening across your vehicles today.",
        "search_placeholder_global": "Jump to a customer, model or company...",
        "connectivity_online": "Backend Online",
        "connectivity_offline": "Offline Mode",
        "notif_title": "Notifications",
        "notif_none": "You're all caught up - no critical alerts.",
        "assistant_reply_language_note": "Answers are given in your selected language.",
        "analytics_title": "Vehicle Insights",
        "analytics_risk_dist": "Risk Distribution",
        "analytics_battery_vs_brake": "Battery Health vs. Brake Wear",
        "analytics_top_makes": "Vehicles by Manufacturer",
        "reports_title": "Reports Center",
        "reports_pick_customer": "Select a customer to generate a report for",
        "reports_generate": "Generate PDF Report",
        "reports_no_fpdf": "PDF generation is unavailable - install the 'fpdf' package on the server.",
        "quick_add_title": "Quick Add Customer",
        "quick_add_preview": "Live AI Risk Preview",
        "theme_label": "Appearance",
        "language_label": "Language",
    },
    "Hindi": {
        "nav_home": "अवलोकन",
        "nav_alerts": "अलर्ट",
        "nav_assistant": "एआई सहायक",
        "nav_analytics": "वाहन इनसाइट्स",
        "nav_reports": "रिपोर्ट्स",
        "nav_add_customer": "ग्राहक जोड़ें",
        "nav_logout": "लॉगआउट",
        "nav_bookings": "सर्विस बुकिंग",
        "kpi_total": "कुल ग्राहक",
        "kpi_high_risk": "उच्च जोखिम वाहन",
        "kpi_avg_battery": "औसत बैटरी स्वास्थ्य",
        "kpi_service_due": "सर्विस देय",
        "home_welcome": "वापसी पर स्वागत है",
        "home_sub": "आज आपके वाहनों में यह हो रहा है।",
        "search_placeholder_global": "ग्राहक, मॉडल या कंपनी पर जाएं...",
        "connectivity_online": "बैकएंड ऑनलाइन",
        "connectivity_offline": "ऑफ़लाइन मोड",
        "notif_title": "सूचनाएं",
        "notif_none": "सब ठीक है - कोई गंभीर अलर्ट नहीं।",
        "theme_label": "थीम",
        "language_label": "भाषा",
    },
    "Telugu": {
        "nav_home": "అవలోకనం",
        "nav_alerts": "అలర్ట్‌లు",
        "nav_assistant": "AI అసిస్టెంట్",
        "nav_analytics": "వాహన ఇన్‌సైట్స్",
        "nav_reports": "నివేదికలు",
        "nav_add_customer": "కస్టమర్‌ను జోడించండి",
        "nav_logout": "లాగ్ అవుట్",
        "nav_bookings": "సర్వీస్ బుకింగ్",
        "kpi_total": "మొత్తం కస్టమర్లు",
        "kpi_high_risk": "అధిక ప్రమాద వాహనాలు",
        "kpi_avg_battery": "సగటు బ్యాటరీ ఆరోగ్యం",
        "kpi_service_due": "సర్వీస్ గడువు",
        "home_welcome": "తిరిగి స్వాగతం",
        "home_sub": "ఈరోజు మీ వాహనాలలో ఇది జరుగుతోంది.",
        "search_placeholder_global": "కస్టమర్, మోడల్ లేదా కంపెనీకి వెళ్లండి...",
        "connectivity_online": "బ్యాకెండ్ ఆన్‌లైన్",
        "connectivity_offline": "ఆఫ్‌లైన్ మోడ్",
        "notif_title": "నోటిఫికేషన్‌లు",
        "notif_none": "అంతా బాగానే ఉంది - క్లిష్టమైన హెచ్చరికలు లేవు.",
        "theme_label": "థీమ్",
        "language_label": "భాష",
    },
    "Spanish": {
        "nav_home": "Resumen",
        "nav_alerts": "Alertas",
        "nav_assistant": "Asistente IA",
        "nav_analytics": "Análisis de Vehículos",
        "nav_reports": "Informes",
        "nav_add_customer": "Agregar Cliente",
        "nav_logout": "Cerrar Sesión",
        "nav_bookings": "Reservar Servicio",
        "kpi_total": "Clientes Totales",
        "kpi_high_risk": "Vehículos de Alto Riesgo",
        "kpi_avg_battery": "Salud Media de Batería",
        "kpi_service_due": "Servicio Pendiente",
        "home_welcome": "Bienvenido de nuevo",
        "home_sub": "Esto es lo que pasa hoy en tu flota.",
        "search_placeholder_global": "Ir a un cliente, modelo o marca...",
        "connectivity_online": "Backend en Línea",
        "connectivity_offline": "Modo Sin Conexión",
        "notif_title": "Notificaciones",
        "notif_none": "Todo al día - sin alertas críticas.",
        "theme_label": "Apariencia",
        "language_label": "Idioma",
    },
    "French": {
        "nav_home": "Aperçu",
        "nav_alerts": "Alertes",
        "nav_assistant": "Assistant IA",
        "nav_analytics": "Analyses des Véhicules",
        "nav_reports": "Rapports",
        "nav_add_customer": "Ajouter un Client",
        "nav_logout": "Déconnexion",
        "nav_bookings": "Réserver un Service",
        "kpi_total": "Clients Totaux",
        "kpi_high_risk": "Véhicules à Haut Risque",
        "kpi_avg_battery": "Santé Batterie Moyenne",
        "kpi_service_due": "Entretien à Prévoir",
        "home_welcome": "Content de vous revoir",
        "home_sub": "Voici ce qui se passe dans votre flotte aujourd'hui.",
        "search_placeholder_global": "Rechercher un client, modèle ou marque...",
        "connectivity_online": "Backend en Ligne",
        "connectivity_offline": "Mode Hors Ligne",
        "notif_title": "Notifications",
        "notif_none": "Tout est à jour - aucune alerte critique.",
        "theme_label": "Apparence",
        "language_label": "Langue",
    },
    "German": {
        "nav_home": "Übersicht",
        "nav_alerts": "Warnungen",
        "nav_assistant": "KI-Assistent",
        "nav_analytics": "Fahrzeug-Analysen",
        "nav_reports": "Berichte",
        "nav_add_customer": "Kunde Hinzufügen",
        "nav_logout": "Abmelden",
        "nav_bookings": "Servicetermin",
        "kpi_total": "Kunden Gesamt",
        "kpi_high_risk": "Hochrisiko-Fahrzeuge",
        "kpi_avg_battery": "Durchschn. Batteriezustand",
        "kpi_service_due": "Service Fällig",
        "home_welcome": "Willkommen zurück",
        "home_sub": "Das passiert heute bei Ihren Fahrzeugen.",
        "search_placeholder_global": "Zu Kunde, Modell oder Hersteller springen...",
        "connectivity_online": "Backend Online",
        "connectivity_offline": "Offline-Modus",
        "notif_title": "Benachrichtigungen",
        "notif_none": "Alles erledigt - keine kritischen Warnungen.",
        "theme_label": "Erscheinungsbild",
        "language_label": "Sprache",
    },
}


def tr(key: str, default: str = "") -> str:
    """Extended translator: EXTRA_TRANSLATIONS first, then i18n.t()."""
    lang = get_current_language()
    extra = EXTRA_TRANSLATIONS.get(lang, EXTRA_TRANSLATIONS["English"])
    if key in extra:
        return extra[key]
    if key in EXTRA_TRANSLATIONS["English"]:
        return EXTRA_TRANSLATIONS["English"][key]
    return _t(key, default)


# ==========================================================
# Premium theme system - Light / Dark / Aurora (new)
# ==========================================================
PREMIUM_THEMES: Dict[str, Dict[str, str]] = {
    "Light": {
        "bg": "linear-gradient(180deg, #F8FAFC 0%, #EEF2FF 100%)",
        "sidebar_bg": "linear-gradient(180deg, #FFFFFF 0%, #F8FAFC 100%)",
        "card_bg": "rgba(255, 255, 255, 0.86)",
        "card_border": "rgba(148, 163, 184, 0.28)",
        "text": "#0F172A",
        "text_muted": "#475569",
        "accent": "#2563EB",
        "accent2": "#7C3AED",
        "btn_bg": "linear-gradient(135deg, #1E3A8A 0%, #2563EB 60%, #7C3AED 100%)",
        "btn_text": "#FFFFFF",
        "glass_shadow": "0 8px 30px rgba(30, 41, 59, 0.08)",
        "mode": "light", "input_bg": "#FFFFFF", "menu_bg": "#FFFFFF", "hover_bg": "rgba(37, 99, 235, 0.08)",
    },
    "Dark": {
        "bg": "linear-gradient(180deg, #05070D 0%, #0B1120 100%)",
        "sidebar_bg": "linear-gradient(180deg, #05070D 0%, #0C1425 100%)",
        "card_bg": "rgba(15, 23, 42, 0.72)",
        "card_border": "rgba(148, 163, 184, 0.16)",
        "text": "#F1F5F9",
        "text_muted": "#94A3B8",
        "accent": "#60A5FA",
        "accent2": "#A78BFA",
        "btn_bg": "linear-gradient(135deg, #1E3A8A 0%, #2563EB 60%, #7C3AED 100%)",
        "btn_text": "#FFFFFF",
        "glass_shadow": "0 8px 30px rgba(0, 0, 0, 0.45)",
        "mode": "dark", "input_bg": "#111B2E", "menu_bg": "#0F1A2E", "hover_bg": "rgba(96, 165, 250, 0.16)",
    },
    "Aurora": {
        "bg": "linear-gradient(160deg, #0B1026 0%, #191049 45%, #0B1026 100%)",
        "sidebar_bg": "linear-gradient(180deg, #0B1026 0%, #14103A 100%)",
        "card_bg": "rgba(30, 27, 75, 0.55)",
        "card_border": "rgba(167, 139, 250, 0.28)",
        "text": "#F5F3FF",
        "text_muted": "#C4B5FD",
        "accent": "#22D3EE",
        "accent2": "#F472B6",
        "btn_bg": "linear-gradient(135deg, #22D3EE 0%, #7C3AED 55%, #F472B6 100%)",
        "btn_text": "#0B1026",
        "glass_shadow": "0 8px 40px rgba(124, 58, 237, 0.35)",
        "mode": "dark", "input_bg": "#1B1747", "menu_bg": "#17133F", "hover_bg": "rgba(34, 211, 238, 0.16)",
    },
}


# One colour per sidebar item (button key -> colour). Edit these hex codes to re-colour the menu.
NAV_COLORS = {
    "nav_home": "#2563EB",          # Overview          - blue
    "nav_customers": "#7C3AED",     # Customer Mgmt     - violet
    "nav_add_customer": "#16A34A",  # Add Customer      - green
    "nav_bookings": "#D97706",      # Service Booking   - amber
    "nav_alerts": "#F97316",        # Alerts            - orange
    "nav_assistant": "#EC4899",     # AI Assistant      - pink
    "nav_analytics": "#0EA5E9",     # Vehicle Insights   - sky blue
    "nav_reports": "#14B8A6",       # Reports           - teal
    "nav_profile": "#6366F1",       # Profile           - indigo
    "nav_settings": "#64748B",      # Settings          - slate
    "nav_logout_btn": "#EF4444",    # Logout            - red
}


# Icon colours on the DARK themes: lighter shades, so every icon stays clearly visible on a dark sidebar.
NAV_COLORS_DARK = {
    "nav_home": "#60A5FA", "nav_customers": "#A78BFA", "nav_add_customer": "#4ADE80",
    "nav_bookings": "#FBBF24",
    "nav_alerts": "#FB923C", "nav_assistant": "#F472B6", "nav_analytics": "#38BDF8",
    "nav_reports": "#2DD4BF", "nav_profile": "#818CF8", "nav_settings": "#94A3B8",
    "nav_logout_btn": "#F87171",
}
# Fill of the ACTIVE item: deeper shades so its white label is easy to read (contrast >= 5:1).
NAV_ACTIVE = {
    "nav_home": "#2563EB", "nav_customers": "#7C3AED", "nav_add_customer": "#15803D",
    "nav_bookings": "#B45309",
    "nav_alerts": "#C2410C", "nav_assistant": "#BE185D", "nav_analytics": "#0369A1",
    "nav_reports": "#0F766E", "nav_profile": "#4F46E5", "nav_settings": "#475569",
    "nav_logout_btn": "#B91C1C",
}


def _hex_rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def _nav_color_css(dark: bool = False) -> str:
    """Per-item colours for the sidebar menu: a soft tint + coloured icon on
    every item, a stronger tint on hover, and a solid colour fill with a
    white icon/label for the page you are on (the 'primary' button)."""
    base = '.stApp [data-testid="stSidebar"] .st-key-%s'
    out = []
    for key, color in NAV_COLORS.items():
        icon = NAV_COLORS_DARK.get(key, color) if dark else color
        fill = NAV_ACTIVE.get(key, color)
        sel = base % key
        out.append(
            f"{sel} button {{ background: {_hex_rgba(icon, 0.12)} !important; }}\n"
            f"{sel} button:hover {{ background: {_hex_rgba(icon, 0.24)} !important; }}\n"
            f"{sel} button [data-testid=\"stIconMaterial\"] {{ color: {icon} !important; }}\n"
            f"{sel} button[kind=\"primary\"], {sel} button[data-testid=\"stBaseButton-primary\"] {{\n"
            f"    background: {fill} !important;\n"
            f"    box-shadow: 0 6px 16px {_hex_rgba(fill, 0.35)} !important;\n"
            f"}}\n"
            f"{sel} button[kind=\"primary\"] *, {sel} button[data-testid=\"stBaseButton-primary\"] * {{\n"
            f"    color: #FFFFFF !important;\n"
            f"}}\n"
        )
    return "".join(out)


# =========================================================
# DARK-MODE LAYER. Until now "Dark" only recoloured the page background,
# the cards and the main text. Streamlit's own components (labels, captions,
# headings, dropdowns, expanders, tabs, info boxes, pop-ups, toasts, the top
# bar...) kept their light-mode colours, e.g. dark-grey label text on a
# near-black page (contrast 1.5:1 - effectively invisible). Everything below
# only applies on the dark themes; Light is left exactly as it was.
# Rules are repeated for the page (.stApp) and for pop-up dialogs, which
# Streamlit draws outside .stApp.
# =========================================================
_DARK_SCOPED_RULES = """
{S} :is(h1, h2, h3, h4, h5, h6, p, li, label, summary, small, legend, td, th, strong, em):not(button *) {
    color: var(--p-text) !important;
}
{S} [data-testid="stCaptionContainer"], {S} [data-testid="stCaptionContainer"] * { color: var(--p-muted) !important; }
{S} ::placeholder { color: var(--p-muted) !important; opacity: 0.85 !important; }
{S} hr { border-color: var(--p-border) !important; }
{S} a:not(button *) { color: var(--p-accent) !important; }

{S} [data-baseweb="input"], {S} [data-baseweb="base-input"], {S} [data-baseweb="textarea"],
{S} [data-baseweb="select"] > div {
    background: var(--p-input-bg) !important; border-color: var(--p-border) !important;
}
{S} input, {S} textarea {
    color: var(--p-text) !important; -webkit-text-fill-color: var(--p-text) !important;
    caret-color: var(--p-text) !important;
}
{S} [data-baseweb="select"] :is(div, span, svg) { color: var(--p-text) !important; fill: var(--p-text) !important; }
{S} [data-testid="stNumberInputStepDown"], {S} [data-testid="stNumberInputStepUp"] {
    background: var(--p-input-bg) !important; color: var(--p-text) !important; border-color: var(--p-border) !important;
}
{S} [data-testid="stChatInput"] { background: var(--p-input-bg) !important; border: 1px solid var(--p-border) !important; }

{S} [data-testid="stExpander"] {
    background: var(--p-card) !important; border: 1px solid var(--p-border) !important; border-radius: 14px !important;
}
{S} [data-testid="stExpander"] details, {S} [data-testid="stExpander"] summary {
    background: transparent !important; color: var(--p-text) !important;
}

{S} [data-baseweb="tab-list"] { background: transparent !important; }
{S} [data-baseweb="tab"] { background: transparent !important; }
{S} [data-baseweb="tab"] * { color: var(--p-muted) !important; }
{S} [data-baseweb="tab"][aria-selected="true"] * { color: var(--p-accent) !important; }
{S} [data-baseweb="tab-border"] { background: var(--p-border) !important; }

{S} [data-testid="stAlert"] { background: rgba(148, 163, 184, 0.12) !important; border: 1px solid var(--p-border) !important; }
{S} [data-testid="stAlert"] > div { background: transparent !important; }
{S} [data-testid="stAlert"] * { color: var(--p-text) !important; }
{S} [data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]) { background: rgba(59, 130, 246, 0.16) !important; }
{S} [data-testid="stAlert"]:has([data-testid="stAlertContentSuccess"]) { background: rgba(34, 197, 94, 0.16) !important; }
{S} [data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]) { background: rgba(245, 158, 11, 0.18) !important; }
{S} [data-testid="stAlert"]:has([data-testid="stAlertContentError"]) { background: rgba(239, 68, 68, 0.18) !important; }

{S} [data-testid="stMetricValue"], {S} [data-testid="stMetricValue"] * { color: var(--p-text) !important; }
{S} [data-testid="stMetricLabel"], {S} [data-testid="stMetricLabel"] * { color: var(--p-muted) !important; }
{S} [data-testid="stSlider"] :is(div, span, p) { color: var(--p-text) !important; }
{S} pre, {S} code { background: var(--p-input-bg) !important; color: var(--p-text) !important; }
"""

_DARK_GLOBAL_RULES = """
:root { color-scheme: dark; }

[data-testid="stHeader"] { background: transparent !important; }
[data-testid="stHeader"] :is(button, a, span, p, svg) { color: var(--p-text) !important; fill: var(--p-text) !important; }

[data-baseweb="popover"] > div, [data-baseweb="popover"] [data-baseweb="menu"], [data-baseweb="popover"] ul {
    background: var(--p-menu-bg) !important; color: var(--p-text) !important; border: 1px solid var(--p-border) !important;
}
[data-baseweb="popover"] li, [data-baseweb="popover"] li * { background: transparent !important; color: var(--p-text) !important; }
[data-baseweb="popover"] li:hover, [data-baseweb="popover"] li[aria-selected="true"] { background: var(--p-hover) !important; }

div[role="dialog"] {
    background: var(--p-menu-bg) !important; color: var(--p-text) !important; border: 1px solid var(--p-border) !important;
}
[data-testid="stToast"] { background: var(--p-menu-bg) !important; border: 1px solid var(--p-border) !important; }
[data-testid="stToast"] * { color: var(--p-text) !important; }
"""


def _dark_component_css() -> str:
    scoped = "".join(_DARK_SCOPED_RULES.replace("{S}", scope) for scope in (".stApp", 'div[role="dialog"]'))
    return _DARK_GLOBAL_RULES + scoped


def _style_fig(fig: Any) -> None:
    """Make a plotly chart follow the active theme. Plotly otherwise draws
    dark-grey axis/legend text, which disappears on the dark themes."""
    theme = PREMIUM_THEMES.get(st.session_state.get("premium_theme"), PREMIUM_THEMES["Light"])
    text = theme["text"]
    grid = "rgba(148, 163, 184, 0.25)"
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=text), legend=dict(font=dict(color=text)),
    )
    fig.update_xaxes(automargin=True, gridcolor=grid, zerolinecolor=grid, linecolor=grid, tickfont=dict(color=text), title_font=dict(color=text))
    fig.update_yaxes(automargin=True, gridcolor=grid, zerolinecolor=grid, linecolor=grid, tickfont=dict(color=text), title_font=dict(color=text))


def inject_premium_css(theme: Dict[str, str]) -> None:
    is_dark = theme.get("mode") == "dark"
    nav_css = _nav_color_css(is_dark)
    dark_css = _dark_component_css() if is_dark else ""
    st.markdown(
        f"""
    <style>
    :root {{
        --p-bg: {theme["bg"]};
        --p-sidebar: {theme["sidebar_bg"]};
        --p-card: {theme["card_bg"]};
        --p-border: {theme["card_border"]};
        --p-text: {theme["text"]};
        --p-muted: {theme["text_muted"]};
        --p-accent: {theme["accent"]};
        --p-accent2: {theme["accent2"]};
        --p-btn: {theme["btn_bg"]};
        --p-btn-text: {theme["btn_text"]};
        --p-shadow: {theme["glass_shadow"]};
        --p-input-bg: {theme.get("input_bg", "#FFFFFF")};
        --p-menu-bg: {theme.get("menu_bg", "#FFFFFF")};
        --p-hover: {theme.get("hover_bg", "rgba(37, 99, 235, 0.08)")};
    }}

    html, body, [data-testid="stAppViewContainer"], .stApp {{
        background: var(--p-bg) !important;
        color: var(--p-text) !important;
    }}

    /* Serif font for text ONLY. Streamlit's own icon glyphs (":material/..."
       icons in buttons, tabs, toggles, expanders) are ligature text drawn with
       Streamlit's bundled "Material Symbols Rounded" font, so they must be
       excluded here and must NOT be given a different icon font - overriding it
       with a font that isn't loaded is what made the raw words "dashboard",
       "group", "person_add"... show up on top of the labels. */
    html, body, .stApp,
    .stApp :is(button, input, select, textarea, div, span, p, h1, h2, h3, h4, h5, h6, label):not([data-testid="stIconMaterial"]):not([data-testid$="DynamicIcon"]) {{
        font-family: "Bookman Old Style", "Bookman", "URW Bookman L", "Georgia", serif !important;
    }}

    [data-testid="stSidebar"] {{
        background: var(--p-sidebar) !important;
        border-right: 1px solid var(--p-border) !important;
    }}

    .p-glass:empty {{ display: none !important; }}
    [data-testid="stElementContainer"]:has(> [data-testid="stMarkdownContainer"] > .p-glass:empty) {{
        display: none !important;
    }}
    .p-glass {{
        background: var(--p-card);
        border: 1px solid var(--p-border);
        border-radius: 20px;
        padding: 20px 22px;
        backdrop-filter: blur(18px);
        -webkit-backdrop-filter: blur(18px);
        box-shadow: var(--p-shadow);
    }}

    .p-kpi {{
        background: var(--p-card);
        border: 1px solid var(--p-border);
        border-radius: 18px;
        padding: 18px 20px;
        backdrop-filter: blur(14px);
        box-shadow: var(--p-shadow);
        transition: transform .18s ease;
    }}
    .p-kpi:hover {{ transform: translateY(-3px); }}
    .p-kpi .p-kpi-label {{
        color: var(--p-muted); font-size: 12.5px; font-weight: 600;
        text-transform: uppercase; letter-spacing: .06em;
    }}
    .p-kpi .p-kpi-value {{
        font-size: 30px; font-weight: 800; margin-top: 4px;
        background: var(--p-btn);
        -webkit-background-clip: text; background-clip: text;
        -webkit-text-fill-color: transparent;
    }}

    .p-hero {{
        border-radius: 26px;
        padding: 30px 34px;
        background: var(--p-btn);
        color: var(--p-btn-text);
        box-shadow: var(--p-shadow);
        margin-bottom: 22px;
    }}
    .p-hero h1 {{ margin: 0 0 6px 0; font-weight: 800; }}
    .p-hero p {{ margin: 0; opacity: .92; }}

    .p-badge {{
        display: inline-block; padding: 3px 12px; border-radius: 999px;
        font-size: 12px; font-weight: 700; letter-spacing: .02em;
    }}
    .p-badge-high {{ background: rgba(239,68,68,.16); color: #EF4444; }}
    .p-badge-medium {{ background: rgba(245,158,11,.16); color: #F59E0B; }}
    .p-badge-low {{ background: rgba(34,197,94,.16); color: #22C55E; }}

    .p-pill {{
        display: inline-flex; align-items: center; gap: 6px;
        padding: 5px 14px; border-radius: 999px; font-size: 12.5px;
        font-weight: 700; border: 1px solid var(--p-border);
        background: var(--p-card); color: var(--p-text);
    }}
    .p-dot {{ width: 8px; height: 8px; border-radius: 50%; }}

    .p-chat-bubble-user {{
        background: var(--p-btn); color: var(--p-btn-text);
        border-radius: 16px 16px 4px 16px; padding: 12px 16px;
        margin: 6px 0; max-width: 85%; margin-left: auto;
        box-shadow: var(--p-shadow);
    }}
    .p-chat-bubble-ai {{
        background: var(--p-card); color: var(--p-text);
        border: 1px solid var(--p-border);
        border-radius: 16px 16px 16px 4px; padding: 12px 16px;
        margin: 6px 0; max-width: 85%; backdrop-filter: blur(12px);
    }}

    .stApp [data-testid="stSidebar"] .stButton > button {{
        background: transparent !important; color: var(--p-text) !important;
        border: 0 !important; border-radius: 12px !important;
        font-weight: 600 !important;
        padding: 9px 14px !important; box-shadow: none !important;
        display: flex !important; align-items: center !important;
        justify-content: flex-start !important; gap: 10px !important;
        width: 100% !important;
    }}
    .stApp [data-testid="stSidebar"] .stButton > button > div,
    .stApp [data-testid="stSidebar"] .stButton > button > div > div,
    .stApp [data-testid="stSidebar"] .stButton > button p {{
        text-align: left !important; margin: 0 !important;
        justify-content: flex-start !important;
    }}
    .stApp [data-testid="stSidebar"] .stButton > button [data-testid="stIconMaterial"] {{
        font-size: 22px !important;
        margin-right: 2px !important;
    }}
    .stApp [data-testid="stSidebar"] .stButton > button:hover {{
        background: rgba(124, 58, 237, 0.14) !important;
    }}
    /* active page */
    .stApp [data-testid="stSidebar"] .stButton > button[kind="primary"],
    .stApp [data-testid="stSidebar"] .stButton > button[data-testid="stBaseButton-primary"] {{
        background: var(--p-btn) !important; color: var(--p-btn-text) !important;
        box-shadow: var(--p-shadow) !important;
    }}
    /* colourful menu: one colour per item (built by _nav_color_css) */
    {nav_css}
    {dark_css}
    .stApp .stButton > button {{
        background: var(--p-btn) !important; color: var(--p-btn-text) !important;
        border: none !important; border-radius: 12px !important;
        font-weight: 700 !important; box-shadow: var(--p-shadow) !important;
    }}
    </style>
    """,
        unsafe_allow_html=True,
    )


# ==========================================================
# Voice + AI helpers (same reuse pattern as the rest of the app)
# ==========================================================
@st.cache_data(show_spinner=False, ttl=10)
def check_backend_status() -> bool:
    """Is the API up? Cached for 10 s: this used to run on EVERY click of
    every page (Streamlit re-runs the whole script per interaction), and
    when the API is down each attempt costs a connection timeout."""
    try:
        res = requests.get(f"{API_URL}/", timeout=0.6)
        return res.status_code == 200
    except Exception:
        return False


# Ollama runs on this machine. Written as 127.0.0.1 on purpose: on Windows
# "localhost" can resolve to IPv6 (::1) first while Ollama listens on IPv4
# only, so every call first waits for the IPv6 attempt to fail (~2 s).
OLLAMA_BASE = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
_OLLAMA_MODELS = {"Qwen 2.5": "qwen2.5:3b", "Llama 3.2": "llama3.2:3b", "Gemma": "gemma2:2b"}
OFFLINE_ANSWER = (
    "I'm running in offline assistant mode right now (no AI backend / Ollama reachable). "
    "Based on the vehicle context provided, please follow the recommended action shown above, "
    "and try again shortly for a full AI-generated answer."
)


def _ollama_model(model_label: str) -> str:
    # OLLAMA_MODEL in .env wins, e.g. OLLAMA_MODEL=qwen2.5:1.5b for a much faster (smaller) model
    return os.getenv("OLLAMA_MODEL") or _OLLAMA_MODELS.get(model_label, "qwen2.5:3b")


@st.cache_data(show_spinner=False, ttl=20)
def ollama_available() -> bool:
    try:
        return requests.get(f"{OLLAMA_BASE}/api/tags", timeout=0.6).status_code == 200
    except Exception:
        return False


@st.cache_resource(show_spinner=False)
def _warm_up_ollama(model_name: str) -> bool:
    """Load the model into memory once, in the background, and keep it there
    for 30 minutes. Ollama unloads an idle model after 5 minutes, and loading
    a 3B model from disk is what makes the first question after a pause
    take far longer than the ones after it."""
    def _load() -> None:
        try:
            requests.post(
                f"{OLLAMA_BASE}/api/generate",
                json={"model": model_name, "prompt": "", "keep_alive": "30m"},
                timeout=180,
            )
        except Exception:
            pass

    threading.Thread(target=_load, daemon=True).start()
    return True


def _backend_ask_ai() -> Any:
    """(function, supports_streaming) for backend.chatbot.ask_ai, or (None, False).
    Some backends' ask_ai has no stream_callback parameter; passing it anyway
    raised a TypeError that was silently swallowed, so the backend's
    Gemini/OpenAI/Ollama chain was never actually used."""
    try:
        from backend.chatbot import ask_ai as fn
    except Exception:
        return None, False
    try:
        return fn, "stream_callback" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn, False


def _ask_ollama(prompt: str, model_name: str, stream_callback: Optional[Any]) -> str:
    payload = {
        "model": model_name,
        "prompt": prompt,
        "stream": stream_callback is not None,
        "keep_alive": "30m",
        # a shorter cap = a shorter wait: CPU generation time is ~ proportional to the tokens written
        "options": {"num_predict": 220, "temperature": 0.3, "num_ctx": 3072},
    }
    if stream_callback is None:
        res = requests.post(f"{OLLAMA_BASE}/api/generate", json=payload, timeout=(3, 90))
        res.raise_for_status()
        return str(res.json().get("response", "")).strip()

    full_text = ""
    with requests.post(f"{OLLAMA_BASE}/api/generate", json=payload, timeout=(3, 90), stream=True) as res:
        res.raise_for_status()
        for line in res.iter_lines():
            if not line:
                continue
            try:
                chunk = json.loads(line.decode("utf-8"))
            except Exception:
                continue
            piece = chunk.get("response", "")
            if piece:
                full_text += piece
                stream_callback(full_text)
            if chunk.get("done"):
                break
    return full_text.strip()


def ask_ai(prompt: str, model_label: str = "Qwen 2.5", stream_callback: Optional[Any] = None) -> str:
    """Answer a question. Who answers, in order:
      * the backend chain (Gemini / OpenAI / Ollama) if it can stream, or if
        a cloud provider was chosen;
      * otherwise Ollama directly, streamed word by word;
      * otherwise the backend chain without streaming;
      * otherwise a fixed 'offline assistant' message.
    How long it took and who answered is left in st.session_state.last_ai_meta."""
    started = time.perf_counter()

    def finish(text: str, via: str) -> str:
        st.session_state["last_ai_meta"] = {"via": via, "seconds": round(time.perf_counter() - started, 1)}
        return text

    lang = get_current_language()
    # Answer in whatever language the customer wrote the question in (any language the model knows).
    # The sidebar language is only the fallback when the question's language is unclear.
    # One short instruction line: every extra word is prompt the CPU has to read before it writes the first word.
    localized_prompt = (f"{prompt}\n\nReply in the language of the Customer Question (default {lang}), "
                        "briefly: a short paragraph or a short list.")

    provider = st.session_state.get("selected_genai_provider", "multi_tier")
    gemini_key = st.session_state.get("gemini_api_key", None)
    backend_fn, backend_streams = _backend_ask_ai()
    prefer_cloud = str(provider).lower().startswith(("gemini", "openai"))
    model_name = _ollama_model(model_label)
    ollama_up = ollama_available()

    steps = []
    if backend_fn is not None and (backend_streams or prefer_cloud):
        steps.append("backend")
    if ollama_up:
        steps.append("ollama")
    if backend_fn is not None and "backend" not in steps:
        steps.append("backend")

    for step in steps:
        try:
            if step == "backend":
                kwargs: Dict[str, Any] = {"provider": provider, "model_label": model_label, "gemini_key": gemini_key}
                if backend_streams:
                    kwargs["stream_callback"] = stream_callback
                text = backend_fn(localized_prompt, **kwargs)
                via = "AI backend"
            else:
                text = _ask_ollama(localized_prompt, model_name, stream_callback)
                via = f"Ollama {model_name}"
            if text and str(text).strip():
                return finish(str(text), via)
        except Exception:
            continue

    return finish(OFFLINE_ANSWER, "offline mode")


def _embed_html(markup: str, height: int = 0) -> None:
    """Embed a small HTML/JS snippet. Uses st.iframe (st.components.v1.html is deprecated and being removed)."""
    if hasattr(st, "iframe"):
        st.iframe(markup, height=height if height > 0 else 1)
    else:  # older Streamlit
        import streamlit.components.v1 as components
        components.html(markup, height=height)


def render_browser_tts(text: str, key: str = "auto_tts") -> None:
    if not text:
        return
    try:
        from voice.text_to_speech import clean_for_speech as _clean_for_speech
        text = _clean_for_speech(text) or text
    except Exception:
        text = re.sub(r"[*_`#|]+", " ", str(text))
    try:
        from frontend.i18n import detect_script_language
    except Exception:
        try:
            from i18n import detect_script_language
        except Exception:
            detect_script_language = lambda _t: ""  # noqa: E731
    lang_code = detect_script_language(text) or get_speech_language_code()
    speed = st.session_state.get("voice_speed", "1.0x")
    try:
        rate_val = float(str(speed).replace("x", ""))
    except ValueError:
        rate_val = 1.0
    safe_text = json.dumps(text)
    _embed_html(
        f"""
        <script>
        (function() {{
            var synth = window.parent.speechSynthesis || window.speechSynthesis;
            if (!synth) return;
            synth.cancel();
            var utter = new SpeechSynthesisUtterance({safe_text});
            utter.lang = '{lang_code}';
            utter.rate = {rate_val};
            synth.speak(utter);
        }})();
        </script>
        """,
        height=0,
    )


_tts_engine = None
if pyttsx3 is not None:
    try:
        _tts_engine = pyttsx3.init()
    except Exception:
        _tts_engine = None


def speak(text: str) -> None:
    if not text:
        return
    if voice_piper_tts is not None:
        try:
            voice_piper_tts(text)
            return
        except Exception:
            pass
    if _tts_engine is None:
        return
    try:
        _tts_engine.say(text)
        _tts_engine.runAndWait()
    except Exception:
        pass


def transcribe_recording(audio_bytes: bytes) -> str:
    """Speech-to-text for a clip recorded in the browser (st.audio_input). Needs no PyAudio."""
    if sr is None:
        st.warning("Speech recognition is not installed. Run: pip install SpeechRecognition")
        return ""
    import io
    try:
        recognizer = sr.Recognizer()
        with sr.AudioFile(io.BytesIO(audio_bytes)) as source:
            audio = recognizer.record(source)
        return str(getattr(recognizer, "recognize_google")(audio, language=get_speech_language_code())).strip()
    except Exception as exc:
        name = type(exc).__name__
        if name == "UnknownValueError":
            st.warning("I could not understand the audio. Please speak clearly and try again.")
        elif name == "RequestError":
            st.error("Voice recognition needs an internet connection. Please check it, or type the question.")
        else:
            st.error(f"Voice input failed: {exc}")
        return ""


def listen() -> str:
    if voice_stt_listen is not None:
        try:
            res = voice_stt_listen()
            if res and res not in (
                "Whisper model is not loaded.",
                "No speech detected.",
                "Speech recognition failed.",
            ):
                return res
        except Exception:
            pass
    if sr is not None:
        recognizer = sr.Recognizer()
        try:
            with sr.Microphone() as source:
                st.info("Listening... speak clearly.", icon=":material/mic:")
                recognizer.adjust_for_ambient_noise(source, duration=0.5)
                audio = recognizer.listen(source, timeout=8, phrase_time_limit=10)
            return getattr(recognizer, "recognize_google")(audio)
        except Exception as e:
            st.error(f"Microphone error: {e}")
            return ""
    st.warning("No microphone/STT engine available on this server.")
    return ""


# ==========================================================
# Customer notifications - "Notify customer" (Alerts page) creates a
# real, persisted, per-customer message (shown on that customer's own
# Overview page next time they log in) and attempts to email it too.
# Same API-first-then-backend-fallback pattern as everything else here.
# ==========================================================
def _api_headers() -> Dict[str, str]:
    """Bearer token from the login (if this login produced one)."""
    token = st.session_state.get("auth_token") or (st.session_state.get("current_user") or {}).get("token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def _delivery_lines(result: Dict[str, Any]) -> Any:
    """(lines, all_delivered) describing what really happened to the e-mail."""
    lines: List[str] = []
    all_ok = True
    for key, label in (("email", "E-mail"),):
        r = result.get(key)
        if not r:
            continue
        to = r.get("to") or "-"
        if r.get("sent"):
            lines.append(f"- {label} to {to}: delivered ✅")
        else:
            all_ok = False
            lines.append(f"- {label} to {to}: **NOT delivered** ❌ - {r.get('reason', 'unknown reason')}")
    return lines, all_ok


def notify_customer(customer_id: int, message: str) -> bool:
    """Save a notification for the customer, then e-mail it.

    Returns True when the in-app notification was SAVED. That is not the same as
    delivered, so the per-channel delivery result is left in
    st.session_state.notify_result ({"email": {...}}), and on a
    failure the reason is left in st.session_state.notify_error."""
    st.session_state.notify_error = ""
    st.session_state.notify_result = {}
    reason = ""
    try:
        res = requests.post(
            f"{API_URL}/notifications",
            json={"customer_id": customer_id, "message": message},
            headers=_api_headers(),
            timeout=40,  # the API waits for the mail server's answer so it can report it
        )
        if res.status_code == 200:
            body = res.json()
            st.session_state.notify_result = {k: body[k] for k in ("email",) if k in body}
            return True
        if res.status_code in (401, 403):
            reason = f"the server refused the request (HTTP {res.status_code}) - sign out, then sign in again as an administrator"
        elif res.status_code == 404:
            reason = "the API doesn't know /notifications (or that customer) - the backend needs the notifications update"
        else:
            reason = f"the server answered HTTP {res.status_code}"
    except requests.RequestException:
        reason = f"the API server is not running at {API_URL}"

    # API refused or unreachable -> store it (and deliver it) directly through the backend modules
    try:
        from backend.notifications import create_notification
        create_notification(customer_id, message)
    except ImportError as exc:
        st.session_state.notify_error = f"{reason}; also backend/notifications.py is missing or broken ({exc})"
        return False
    except Exception as exc:
        st.session_state.notify_error = f"{reason}; the local fallback also failed: {exc}"
        return False

    result: Dict[str, Any] = {}
    try:
        from backend.customer import get_customer as _get_customer
        from backend.email_service import send_email_detailed
        from backend.notify_targets import (
            build_email, build_email_html, email_recipients, summarise,
        )
        cust = _get_customer(customer_id) or {}
        # recipients: the customer's own address, or NOTIFY_EMAIL_TO from .env
        subject, body = build_email(cust, message)
        result["email"] = summarise(
            [(to, *send_email_detailed(to_email=to, subject=subject, message=body, html_message=build_email_html(cust, message)))
             for to in email_recipients(cust)]
        )
    except Exception as exc:
        result.setdefault("email", {"to": "", "sent": False, "reason": f"{type(exc).__name__}: {exc}"})
    st.session_state.notify_result = result
    return True


def fetch_notifications(customer_id: int) -> List[Dict[str, Any]]:
    try:
        res = requests.get(f"{API_URL}/notifications/{customer_id}", headers=_api_headers(), timeout=2)
        if res.status_code == 200:
            return res.json()
    except Exception:
        pass

    try:
        from backend.notifications import get_notifications
        return get_notifications(customer_id)
    except Exception:
        return []


def fetch_all_notifications(limit: int = 200) -> List[Dict[str, Any]]:
    """Every notification that was sent, newest first (admin overview)."""
    try:
        res = requests.get(f"{API_URL}/notifications", params={"limit": limit}, headers=_api_headers(), timeout=2)
        if res.status_code == 200:
            return res.json()
    except Exception:
        pass
    try:
        from backend.notifications import get_all_notifications
        return get_all_notifications(limit)
    except Exception:
        return []


def _when(created_at: Any) -> str:
    return str(created_at or "")[:16].replace("T", " ")


def mark_notification_read_ui(notification_id: int) -> None:
    try:
        res = requests.put(f"{API_URL}/notifications/{notification_id}/read", headers=_api_headers(), timeout=2)
        if res.status_code == 200:
            return
    except Exception:
        pass
    try:
        from backend.notifications import mark_notification_read
        mark_notification_read(notification_id)
    except Exception:
        pass


# ==========================================================
# Small data helpers
# ==========================================================
def _bubble_text(text: Any) -> str:
    """HTML-escape text before it goes into a raw-HTML chat bubble (user
    questions and model answers are untrusted), keeping line breaks."""
    return html.escape(str(text if text is not None else "")).replace("\n", "<br>")


def risk_badge(risk: Any) -> str:
    r = str(risk or "Low").strip().lower()
    cls = "p-badge-low"
    label = tr("risk_low", "Low Risk")
    if r == "high":
        cls, label = "p-badge-high", tr("risk_high", "High Risk")
    elif r == "medium":
        cls, label = "p-badge-medium", tr("risk_medium", "Medium Risk")
    return f'<span class="p-badge {cls}">{label}</span>'


def _to_report_user(c: Dict[str, Any]) -> Dict[str, Any]:
    """Map a DB customer record (snake_case) into the Capitalized-key
    shape shared_logic.generate_vehicle_report_pdf expects."""
    return {
        "Owner Name": c.get("customer_name", "N/A"),
        "Vehicle Model": c.get("vehicle_model", "N/A"),
        "Company": c.get("company", "N/A"),
        "City": c.get("city", "N/A"),
        "Fuel Type": c.get("fuel_type", "N/A"),
        "Transmission": c.get("transmission", "N/A"),
        "Battery Health (%)": c.get("battery_health", "N/A"),
        "Mileage (km)": c.get("mileage", "N/A"),
        "Brake Wear (%)": c.get("brake_wear", "N/A"),
        "Engine Temperature (°C)": c.get("engine_temperature", "N/A"),
        "Tire Pressure (PSI)": c.get("tire_pressure", "N/A"),
        "Fuel Efficiency (km/L)": c.get("fuel_efficiency", "N/A"),
        "Service History": c.get("service_history", "N/A"),
        "Customer ID": c.get("id", "N/A"),
        "Phone": c.get("phone", "N/A"),
        "Email": c.get("email", "N/A"),
        "Vehicle Age": c.get("vehicle_age", "N/A"),
        "Insurance": c.get("insurance", "N/A"),
        "Warranty": c.get("warranty", "N/A"),
    }


@st.cache_data(show_spinner=False, ttl=60)
def _load_customers(user_key: str = "") -> List[Dict[str, Any]]:
    """`user_key` is only part of the cache key. The API returns different rows per login
    (a customer gets just their own vehicle), so without it an admin who signs in right after
    a customer was served that customer's cached one-row list."""
    try:
        return get_customers()
    except Exception:
        return []


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except Exception:
        return default


# ==========================================================
# Role-based access - admins see every customer; a plain
# "customer" account only ever sees the vehicle record(s) that
# match the email on their own login, matched against whatever
# admins have uploaded/imported into the customers table.
# ==========================================================
def is_admin() -> bool:
    user = st.session_state.get("current_user", {}) or {}
    return str(user.get("role", "customer")).lower() == "admin"


def is_manager() -> bool:
    """A service-centre manager: sees and services only the bookings of their own centre."""
    user = st.session_state.get("current_user", {}) or {}
    return str(user.get("role", "")).lower() == "center_manager" and user.get("center_id") is not None


def my_customer_records(customers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Customer records whose email matches the logged-in account's email.
    Admins get everything; everyone else gets only their own match(es)."""
    if is_admin():
        return customers
    user = st.session_state.get("current_user", {}) or {}
    my_email = str(user.get("email", "")).strip().lower()
    if not my_email:
        return []
    return [c for c in customers if str(c.get("email", "")).strip().lower() == my_email]


def visible_customers(customers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What THIS logged-in user is allowed to see anywhere in the app."""
    return customers if is_admin() else my_customer_records(customers)


# ==========================================================
# Session state init
# ==========================================================
def init_state() -> None:
    defaults = {
        "logged_in": False,
        "current_user": {},
        "current_page": "home",
        "premium_theme": "Light",
        "chat_history": [],
        "selected_model": "Qwen 2.5",
        "voice_enabled": True,
        "voice_speed": "1.0x",
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

    # On first load, seed theme/language from settings.json (saved via
    # frontend/settings.py's Settings page) rather than always defaulting
    # to Light/English, so "Save Settings" there actually sticks across
    # a fresh session instead of only affecting the current one.
    if not st.session_state.get("_settings_synced"):
        st.session_state["_settings_synced"] = True
        try:
            try:
                from settings import load_settings as _load_settings
            except ImportError:
                from frontend.settings import load_settings as _load_settings
            saved = _load_settings()
            if saved.get("Dark Mode"):
                st.session_state.premium_theme = "Dark"
            saved_lang = saved.get("Language")
            if saved_lang:
                set_language(saved_lang)
        except Exception:
            pass

    if "voice_language" not in st.session_state and "Language" not in st.session_state:
        set_language("English")


# ==========================================================
# Sidebar
# ==========================================================
NAV_ITEMS = [
    ("home", "nav_home", ":material/dashboard:"),
    ("customers", "nav_customer", ":material/group:"),
    ("add_customer", "nav_add_customer", ":material/person_add:"),
    ("bookings", "nav_bookings", ":material/event_available:"),
    ("alerts", "nav_alerts", ":material/notifications_active:"),
    ("assistant", "nav_assistant", ":material/smart_toy:"),
    ("analytics", "nav_analytics", ":material/monitoring:"),
    ("reports", "nav_reports", ":material/description:"),
    ("profile", "nav_profile", ":material/badge:"),
    ("settings", "nav_settings", ":material/settings:"),
]

# Pages that expose OTHER people's data (the full customer list, fleet
# alerts, fleet analytics, ability to add/report on any customer) are
# admin-only. A plain "customer" account only ever sees its own record,
# via Overview/AI Assistant/Profile/Settings.
ADMIN_ONLY_PAGES = {"customers", "add_customer", "alerts", "analytics"}


MANAGER_PAGES = ("bookings", "settings")


def visible_nav_items() -> List[tuple]:
    if is_admin():
        return NAV_ITEMS
    if is_manager():
        return [item for item in NAV_ITEMS if item[0] in MANAGER_PAGES]
    return [item for item in NAV_ITEMS if item[0] not in ADMIN_ONLY_PAGES]


def _close_sidebar_on_phone() -> None:
    """On a phone the sidebar covers the page. After a page change, fold it away so the new page is visible.
    (Runs once per page: the script text changes only when the current page changes.)"""
    page = str(st.session_state.get("current_page", ""))
    _embed_html(
        "<script>/* page:" + page + """ */
        try {
          const w = window.parent, d = w.document;
          if (w.innerWidth <= 768 && window.__seen !== true) {
            window.__seen = true;
            const btn = d.querySelector('[data-testid="stSidebarCollapseButton"] button, [data-testid="stSidebarHeader"] button');
            const open = d.querySelector('[data-testid="stSidebar"][aria-expanded="true"]');
            if (btn && open && w.__autointelPage && w.__autointelPage !== '""" + page + """') btn.click();
            w.__autointelPage = '""" + page + """';
          }
        } catch (e) {}
        </script>""",
        height=0,
    )


def render_sidebar(customers: List[Dict[str, Any]]) -> None:
    with st.sidebar:
        # Company logo: shows assets/logo.png if present, falls back to
        # the car emoji if the file doesn't exist yet so nothing breaks.
        logo_path = PROJECT_ROOT / "assets" / "logo.png"
        logo_col, title_col = st.columns([1, 4])
        with logo_col:
            if logo_path.exists():
                st.image(str(logo_path), width=40)
            else:
                st.markdown('<div style="font-size:26px;">🚗</div>', unsafe_allow_html=True)
        with title_col:
            st.markdown(
                """
                <div style="padding-top:2px;">
                    <div style="font-weight:800;font-size:18px;line-height:1.1;">AutoIntel AI</div>
                    <div style="font-size:11.5px;opacity:.65;">Premium Dashboard</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        st.markdown("<div style='margin-bottom:10px;'></div>", unsafe_allow_html=True)

        online = check_backend_status()
        dot_color = "#22C55E" if online else "#EF4444"
        status_label = tr("connectivity_online") if online else tr("connectivity_offline")
        st.markdown(
            f'<div class="p-pill"><span class="p-dot" style="background:{dot_color};"></span>{status_label}</div>',
            unsafe_allow_html=True,
        )

        user = st.session_state.get("current_user", {}) or {}
        role_label = "Admin" if is_admin() else "Centre manager" if is_manager() else "Customer"
        st.caption(f"Signed in as **{user.get('username', '')}** · {role_label}")

        # Search (and the customer-jump results it produces) is scoped
        # to whatever this account is allowed to see - an admin can
        # search the whole fleet, a customer account only ever matches
        # its own record.
        scoped_customers = visible_customers(customers)
        if is_admin():
            st.text_input(
                "🔎",
                key="global_search",
                placeholder=tr("search_placeholder_global"),
                label_visibility="collapsed",
            )
            query = (st.session_state.get("global_search") or "").strip().lower()
            if query:
                matches = [
                    c for c in scoped_customers
                    if query in str(c.get("customer_name", "")).lower()
                    or query in str(c.get("vehicle_model", "")).lower()
                    or query in str(c.get("company", "")).lower()
                ][:6]
                for m in matches:
                    if st.button(f"{m.get('customer_name')} · {m.get('vehicle_model')}", key=f"jump_{m.get('id')}"):
                        st.session_state.current_page = "profile"
                        st.session_state.jump_customer_id = m.get("id")
                        st.rerun()

        st.markdown("---")

        for page_key, label_key, icon in visible_nav_items():
            active = st.session_state.current_page == page_key
            if st.button(
                tr(label_key), key=f"nav_{page_key}", icon=icon, width="stretch",
                type="primary" if active else "secondary",
            ):
                st.session_state.current_page = page_key
                st.rerun()

        if st.button(tr("nav_logout"), key="nav_logout_btn", icon=":material/logout:", width="stretch"):
            # forget everything that belongs to the person who just signed out
            for _k in [k for k in list(st.session_state.keys())
                       if k.startswith(("assistant_", "last_ai", "_fb_", "demo_", "chat_"))]:
                st.session_state.pop(_k, None)
            st.session_state.logged_in = False
            st.session_state.current_user = {}
            st.session_state.auth_token = None
            st.session_state.current_page = "home"
            st.session_state.chat_history = []
            _load_customers.clear()
            st.rerun()

        st.markdown("---")

        langs = list(TRANSLATIONS.keys())
        current_lang = get_current_language()
        chosen_lang = st.selectbox(
            tr("language_label"),
            langs,
            index=langs.index(current_lang) if current_lang in langs else 0,
            format_func=lambda code: TRANSLATIONS[code].get("lang_name", code),
        )
        if chosen_lang != current_lang:
            set_language(chosen_lang)
            st.rerun()

        theme_names = list(PREMIUM_THEMES.keys())
        chosen_theme = st.selectbox(
            tr("theme_label"),
            theme_names,
            index=theme_names.index(st.session_state.premium_theme)
            if st.session_state.premium_theme in theme_names else 0,
        )
        if chosen_theme != st.session_state.premium_theme:
            st.session_state.premium_theme = chosen_theme
            st.rerun()

        st.toggle("🔊 " + ("Voice" if get_current_language() == "English" else tr("mic_button", "Voice")),
                   key="voice_enabled")

        if is_admin():
            high_risk = [c for c in scoped_customers if str(c.get("risk_level", "")).lower() == "high"]
            with st.expander(f"🔔 {tr('notif_title')} ({len(high_risk)})"):
                if not high_risk:
                    st.caption(tr("notif_none"))
                else:
                    for c in high_risk[:8]:
                        st.markdown(f"- **{c.get('customer_name')}** ({c.get('vehicle_model')}) - {risk_badge('High')}", unsafe_allow_html=True)
        else:
            my_ids = [c.get("id") for c in scoped_customers if c.get("id") is not None]
            my_notes = []
            for cid in my_ids:
                my_notes.extend(fetch_notifications(cid))
            unread_count = sum(1 for n in my_notes if not n.get("is_read"))
            with st.expander(f"🔔 {tr('notif_title')} ({unread_count})"):
                if not my_notes:
                    st.caption(tr("notif_none"))
                else:
                    for n in my_notes[:8]:
                        prefix = "🟢 " if not n.get("is_read") else ""
                        st.markdown(f"- {prefix}{n.get('message', '')}")


# ==========================================================
# Landing page (before login) + compact page header (after login)
# ==========================================================
UI_CSS = """
<style>
html { scroll-behavior: smooth; }

/* No blinking text cursor on normal page text; real input boxes keep theirs */
.stApp, .stApp * { caret-color: transparent !important; }
.stApp input, .stApp textarea, .stApp [contenteditable="true"] { caret-color: auto !important; }

/* Raw words ("lock", "dashboard"...) showing instead of icons: make sure icon glyphs keep their icon font */
.stApp [data-testid="stIconMaterial"], .stApp span[class*="material-symbols"],
.stApp [data-testid$="DynamicIcon"], [data-testid="stToastDynamicIcon"] {
    font-family: "Material Symbols Rounded", "Material Symbols Outlined" !important;
    font-feature-settings: "liga" !important;
}

/* ---- landing page ---- */
.stApp .l-nav { display:flex; align-items:center; justify-content:space-between; padding:6px 4px 18px 4px; }
.stApp .l-logo { display:flex; align-items:center; gap:10px; font-weight:800; font-size:20px; color:var(--p-text) !important; }
.stApp .l-logo-mark { width:38px; height:38px; border-radius:50%; background:var(--p-btn);
    display:flex; align-items:center; justify-content:center; font-size:19px; }
.stApp .l-links { display:flex; gap:30px; }
.stApp .l-links a { color:var(--p-muted) !important; text-decoration:none !important; font-weight:600; font-size:15px; }
.stApp .l-links a:hover { color:var(--p-accent) !important; }
.stApp .l-cta { display:flex; align-items:center; gap:18px; }
.stApp .l-cta a.l-login { color:var(--p-text) !important; text-decoration:none !important; font-weight:600; }
.stApp a.l-btn { display:inline-block; padding:11px 24px; border-radius:999px; background:var(--p-btn);
    color:var(--p-btn-text) !important; font-weight:700; text-decoration:none !important; box-shadow:var(--p-shadow); }
.stApp a.l-btn-ghost { display:inline-block; padding:11px 26px; border-radius:999px; background:var(--p-card);
    border:1px solid var(--p-border); color:var(--p-text) !important; font-weight:700; text-decoration:none !important; }

.stApp .l-hero { display:grid; grid-template-columns:1.05fr 1fr; gap:30px; align-items:center;
    border-radius:28px; padding:54px 48px; border:1px solid var(--p-border); box-shadow:var(--p-shadow); }
.stApp .l-chip { display:inline-block; padding:6px 14px; border-radius:999px; font-size:13px; font-weight:700;
    background:rgba(37,99,235,.12); color:var(--p-accent) !important; margin-bottom:18px; }
.stApp .l-hero h1 { font-size:54px; line-height:1.07; font-weight:800; margin:0 0 18px 0; color:var(--p-text) !important; }
.stApp .l-hero h1 span { background:var(--p-btn); -webkit-background-clip:text; background-clip:text;
    -webkit-text-fill-color:transparent; }
.stApp .l-hero p.l-sub { font-size:17px; line-height:1.6; color:var(--p-muted) !important; max-width:520px; margin:0 0 26px 0; }
.stApp .l-btn-row { display:flex; gap:14px; flex-wrap:wrap; margin-bottom:22px; }
.stApp .l-checks { display:flex; gap:20px; flex-wrap:wrap; color:var(--p-muted) !important; font-size:14px; font-weight:600; }
.stApp .l-checks span::before { content:"✓ "; color:#16A34A; font-weight:800; }

.stApp .l-visual { position:relative; min-height:360px; }
.stApp .l-card { background:var(--p-card); border:1px solid var(--p-border); border-radius:20px; padding:20px;
    box-shadow:var(--p-shadow); backdrop-filter:blur(16px); -webkit-backdrop-filter:blur(16px); }
.stApp .l-vehicle { position:absolute; right:0; top:26px; width:92%; max-width:430px; }
.stApp .l-vehicle-head { display:flex; justify-content:space-between; align-items:center; font-weight:800; color:var(--p-text) !important; }
.stApp .l-stats { display:grid; grid-template-columns:repeat(3,1fr); gap:10px; margin:16px 0; }
.stApp .l-stat { text-align:center; border:1px solid var(--p-border); border-radius:14px; padding:10px 4px; }
.stApp .l-stat b { display:block; font-size:20px; color:var(--p-text) !important; }
.stApp .l-stat small { color:var(--p-muted) !important; font-size:11.5px; }
.stApp .l-reco { background:rgba(37,99,235,.09); border:1px solid rgba(37,99,235,.2); border-radius:14px; padding:12px 14px;
    font-size:13.5px; color:var(--p-text) !important; line-height:1.5; }
.stApp .l-reco b { color:var(--p-accent) !important; }
.stApp .l-float-top { position:absolute; left:6%; top:0; padding:7px 14px; border-radius:999px; font-weight:700; font-size:13px;
    background:var(--p-card); border:1px solid var(--p-border); color:var(--p-text) !important; box-shadow:var(--p-shadow); }
.stApp .l-float-bot { position:absolute; right:-6px; bottom:6px; padding:9px 16px; border-radius:999px; font-weight:800;
    font-size:13px; background:#F59E0B; color:#FFFFFF !important; box-shadow:var(--p-shadow); }
.stApp .l-mini { position:absolute; left:0; bottom:30px; width:44%; }
.stApp .l-mini .big { font-size:30px; font-weight:800; color:var(--p-text) !important; }
.stApp .l-mini small { color:var(--p-muted) !important; }

.stApp .l-section { margin-top:54px; }
.stApp .l-section h2 { font-size:32px; font-weight:800; text-align:center; color:var(--p-text) !important; margin-bottom:6px; }
.stApp .l-section p.l-center { text-align:center; color:var(--p-muted) !important; margin-bottom:26px; }
.stApp .l-grid4 { display:grid; grid-template-columns:repeat(4,1fr); gap:16px; }
.stApp .l-grid3 { display:grid; grid-template-columns:repeat(3,1fr); gap:16px; }
.stApp .l-feature .ico { font-size:28px; margin-bottom:8px; }
.stApp .l-feature h4 { margin:0 0 6px 0; color:var(--p-text) !important; }
.stApp .l-feature p, .stApp .l-step p { margin:0; color:var(--p-muted) !important; font-size:14px; line-height:1.55; }
.stApp .l-step h4 { margin:0 0 6px 0; color:var(--p-text) !important; }
.stApp .l-step .num { width:34px; height:34px; border-radius:50%; background:var(--p-btn); color:var(--p-btn-text) !important;
    display:flex; align-items:center; justify-content:center; font-weight:800; margin-bottom:10px; }

/* ---- header on the Overview page ---- */
.stApp .p-topbar { display:flex; justify-content:space-between; align-items:center; gap:16px; flex-wrap:wrap; padding:6px 2px 20px 2px; }
.stApp .p-topbar h1 { margin:0; font-size:34px; font-weight:800; color:var(--p-text) !important; }
.stApp .p-topbar .p-sub { color:var(--p-muted) !important; margin-top:4px; font-size:14.5px; }
.stApp .p-userchip { display:flex; align-items:center; gap:10px; padding:6px 16px 6px 6px; border-radius:999px;
    background:var(--p-card); border:1px solid var(--p-border); box-shadow:var(--p-shadow); color:var(--p-text) !important; font-weight:700; line-height:1.2; }
.stApp .p-userchip .av { width:32px; height:32px; border-radius:50%; background:var(--p-btn); color:var(--p-btn-text) !important;
    display:flex; align-items:center; justify-content:center; font-weight:800; }
.stApp .p-userchip small { color:var(--p-muted) !important; font-weight:600; }

/* ---- vehicle report page ---- */
.stApp .r-head { display:flex; justify-content:space-between; align-items:center; gap:24px; flex-wrap:wrap;
    border-radius:22px; padding:26px 30px; margin-bottom:18px; background:var(--p-btn); box-shadow:var(--p-shadow); }
.stApp .r-head .r-label { font-size:12.5px; letter-spacing:.07em; text-transform:uppercase; opacity:.85; color:var(--p-btn-text) !important; }
.stApp .r-head .r-title { font-size:30px; font-weight:800; margin-top:4px; color:var(--p-btn-text) !important; }
.stApp .r-head .r-sub { font-size:15px; opacity:.92; margin-top:2px; color:var(--p-btn-text) !important; }
.stApp .r-head .r-meta { font-size:12.5px; opacity:.8; margin-top:12px; color:var(--p-btn-text) !important; }
.stApp .r-ring { width:112px; height:112px; border-radius:50%; display:flex; align-items:center; justify-content:center; flex-shrink:0; }
.stApp .r-ring-in { width:84px; height:84px; border-radius:50%; background:rgba(15,23,42,.55); display:flex; flex-direction:column;
    align-items:center; justify-content:center; font-size:24px; font-weight:800; color:#FFFFFF !important; line-height:1.1; }
.stApp .r-ring-in small { font-size:10.5px; font-weight:600; opacity:.85; color:#FFFFFF !important; }
.stApp .r-verdict { display:inline-block; margin-top:10px; padding:5px 14px; border-radius:999px; font-size:12.5px; font-weight:800; background:#FFFFFF; }
.stApp .r-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(170px, 1fr)); gap:14px; margin-bottom:18px; }
.stApp .r-tile { background:var(--p-card); border:1px solid var(--p-border); border-radius:18px; padding:16px 18px; box-shadow:var(--p-shadow); }
.stApp .r-tile .r-ico { font-size:22px; }
.stApp .r-tile .r-name { margin-top:6px; font-size:12px; letter-spacing:.05em; text-transform:uppercase; color:var(--p-muted) !important; font-weight:700; }
.stApp .r-tile .r-val { font-size:24px; font-weight:800; margin:2px 0 8px 0; color:var(--p-text) !important; }
.stApp .r-pill { display:inline-block; padding:3px 11px; border-radius:999px; font-size:12px; font-weight:800; }
.stApp .r-bar { height:6px; border-radius:99px; background:rgba(148,163,184,.28); margin-top:12px; overflow:hidden; }
.stApp .r-bar > div { height:100%; border-radius:99px; }
.stApp .r-card h4 { margin:0 0 8px 0; color:var(--p-text) !important; }
.stApp .r-card p { margin:0 0 6px 0; line-height:1.6; color:var(--p-text) !important; font-size:14.5px; }
.stApp .r-card ul { margin:6px 0 0 0; padding-left:20px; }
.stApp .r-card li { margin-bottom:5px; line-height:1.55; font-size:14.5px; color:var(--p-text) !important; }
.stApp .r-card .r-muted { color:var(--p-muted) !important; font-size:13px; }

/* ---- customer overview ---- */
.stApp .ov-hero { position:relative; overflow:hidden; display:flex; justify-content:space-between; align-items:center; gap:28px; flex-wrap:wrap;
    border-radius:26px; padding:30px 34px; margin-bottom:18px; background:var(--p-btn); box-shadow:var(--p-shadow); }
.stApp .ov-hero::after { content:""; position:absolute; right:-70px; top:-90px; width:300px; height:300px; border-radius:50%;
    background:radial-gradient(circle, rgba(255,255,255,.22), rgba(255,255,255,0) 70%); pointer-events:none; }
.stApp .ov-hero .ov-hi { font-size:13px; letter-spacing:.06em; text-transform:uppercase; opacity:.88; color:var(--p-btn-text) !important; }
.stApp .ov-hero .ov-car { font-size:34px; font-weight:800; margin:4px 0 2px 0; line-height:1.15; color:var(--p-btn-text) !important; }
.stApp .ov-hero .ov-line { font-size:15px; opacity:.93; color:var(--p-btn-text) !important; }
.stApp .ov-hero .ov-say { margin-top:12px; font-size:15.5px; font-weight:600; max-width:560px; color:var(--p-btn-text) !important; }
.stApp .ov-chips { display:flex; gap:8px; flex-wrap:wrap; margin-top:16px; }
.stApp .ov-chip { padding:5px 13px; border-radius:999px; font-size:12.5px; font-weight:700; background:rgba(255,255,255,.2);
    border:1px solid rgba(255,255,255,.35); color:var(--p-btn-text) !important; }
.stApp .ov-ring { width:132px; height:132px; border-radius:50%; display:flex; align-items:center; justify-content:center; flex-shrink:0; z-index:1; }
.stApp .ov-ring-in { width:100px; height:100px; border-radius:50%; background:rgba(15,23,42,.55); display:flex; flex-direction:column;
    align-items:center; justify-content:center; font-size:30px; font-weight:800; color:#FFFFFF !important; line-height:1; }
.stApp .ov-ring-in small { font-size:11px; font-weight:600; opacity:.85; margin-top:3px; color:#FFFFFF !important; }
.stApp .r-card ul.ov-steps { list-style:none; margin:6px 0 0 0; padding-left:0; }
.stApp .ov-steps li { display:flex; gap:12px; align-items:flex-start; margin-bottom:10px; font-size:14.5px; line-height:1.5; color:var(--p-text) !important; }
.stApp .ov-steps .n { flex:0 0 26px; height:26px; border-radius:50%; background:var(--p-btn); color:var(--p-btn-text) !important;
    display:flex; align-items:center; justify-content:center; font-size:12.5px; font-weight:800; }
.stApp .ov-tl { margin-top:8px; }
.stApp .ov-tl .row { display:flex; align-items:center; gap:12px; padding:10px 0; border-bottom:1px solid var(--p-border); }
.stApp .ov-tl .row:last-child { border-bottom:0; }
.stApp .ov-tl .dot { width:11px; height:11px; border-radius:50%; flex-shrink:0; }
.stApp .ov-tl .what { flex:1; font-size:14px; font-weight:700; color:var(--p-text) !important; }
.stApp .ov-tl .what small { display:block; font-weight:500; color:var(--p-muted) !important; }
.stApp .fb-item { border:1px solid var(--p-border); background:var(--p-card); border-radius:16px; padding:14px 18px; margin-bottom:10px; box-shadow:var(--p-shadow); }
.stApp .fb-item .top { display:flex; justify-content:space-between; gap:10px; flex-wrap:wrap; align-items:center; }
.stApp .fb-item .stars { color:#F59E0B !important; font-size:17px; letter-spacing:2px; }
.stApp .fb-item .who { font-weight:800; font-size:14px; color:var(--p-text) !important; }
.stApp .fb-item .when { font-size:12.5px; color:var(--p-muted) !important; }
.stApp .fb-item .txt { margin-top:6px; font-size:14.5px; line-height:1.55; color:var(--p-text) !important; white-space:pre-wrap; }
.stApp .fb-item .tag { display:inline-block; padding:2px 10px; border-radius:999px; font-size:11.5px; font-weight:800; background:rgba(148,163,184,.2); color:var(--p-muted) !important; }
.stApp .fb-item.fb-vehicle { border-left:6px solid #3B82F6; }
.stApp .fb-item.fb-service { border-left:6px solid #10B981; }
.stApp .fb-item.fb-vehicle .tag { background:rgba(59,130,246,.15); color:#2563EB !important; }
.stApp .fb-item.fb-service .tag { background:rgba(16,185,129,.16); color:#047857 !important; }
.stApp .fb-item .mood { display:inline-block; padding:2px 10px; border-radius:999px; font-size:11.5px; font-weight:800; margin-left:6px; }
.stApp .fb-item .mood.good { background:rgba(16,185,129,.16); color:#047857 !important; }
.stApp .fb-item .mood.ok { background:rgba(245,158,11,.18); color:#B45309 !important; }
.stApp .fb-item .mood.bad { background:rgba(239,68,68,.15); color:#B91C1C !important; }
.stApp .fb-item .sub { margin-top:6px; font-size:13px; color:var(--p-muted) !important; }
.stApp .fb-item .sub b { color:var(--p-text) !important; }
.stApp .fb-head { margin:14px 0 8px; font-weight:800; font-size:15px; }
.stApp .fb-head .when { font-weight:600; font-size:12.5px; color:var(--p-muted) !important; margin-left:8px; }

/* ---- service bookings ---- */
.stApp .b-next { display:flex; align-items:center; gap:16px; flex-wrap:wrap; border-radius:18px; padding:16px 20px; margin-bottom:16px;
    background:var(--p-card); border:1px solid var(--p-border); box-shadow:var(--p-shadow); }
.stApp .b-next .b-ico { font-size:28px; }
.stApp .b-next .b-big { font-size:17px; font-weight:800; color:var(--p-text) !important; }
.stApp .b-next .b-small { font-size:13.5px; color:var(--p-muted) !important; }
.stApp .b-wrap { overflow-x:auto; border:1px solid var(--p-border); border-radius:16px; background:var(--p-card); box-shadow:var(--p-shadow); }
.stApp table.b-table { width:100%; border-collapse:collapse; font-size:14px; }
.stApp table.b-table th { text-align:left; padding:12px 14px; font-size:12px; letter-spacing:.05em; text-transform:uppercase;
    color:var(--p-muted) !important; border-bottom:1px solid var(--p-border); white-space:nowrap; background:transparent; }
.stApp table.b-table td { padding:12px 14px; border-bottom:1px solid var(--p-border); color:var(--p-text) !important; vertical-align:top; background:transparent; }
.stApp table.b-table tr:last-child td { border-bottom:0; }
.stApp table.b-table td small { color:var(--p-muted) !important; }

/* voice question recorder: hide the "00:00" timer - this is an AI assistant, not an audio recorder */
.stApp [data-testid="stAudioInputWaveformTimeCode"] { display:none !important; }

/* ---- Phone / small-tablet layout --------------------------------------------------------------- */
html, body, .stApp { max-width:100vw; overflow-x:hidden; }
@media (max-width: 768px) {
    .stApp [data-testid="stMainBlockContainer"], .stApp .block-container { padding:3.2rem 14px 4rem 14px !important; max-width:100% !important; }
    .stApp h1 { font-size:1.7rem !important; line-height:1.2 !important; }
    .stApp h2 { font-size:1.35rem !important; }
    .stApp h3, .stApp h4 { font-size:1.1rem !important; }
    /* every column row stacks and every child may shrink instead of pushing the page sideways */
    .stApp [data-testid="stHorizontalBlock"] { flex-wrap:wrap !important; gap:.6rem !important; }
    .stApp [data-testid="stColumn"] { min-width:min(100%, 220px) !important; flex:1 1 100% !important; width:100% !important; }
    .stApp [data-testid="stColumn"] > div, .stApp [data-testid="stVerticalBlock"] { min-width:0; }
    .stApp input, .stApp textarea, .stApp [data-baseweb="select"], .stApp [data-baseweb="input"] { max-width:100% !important; min-width:0 !important; }
    .stApp .stButton > button, .stApp .stDownloadButton > button, .stApp a[data-testid="stBaseLinkButton-secondary"] { width:100%; min-height:44px; }
    .stApp [data-testid="stMetric"] { padding:12px 14px; }
    .stApp [data-testid="stMetricValue"] { font-size:1.6rem; }
    .stApp [data-testid="stTabs"] [role="tablist"], .stApp [data-testid="stTabs"] > div:first-child { overflow-x:auto; flex-wrap:nowrap; scrollbar-width:thin; }
    .stApp [data-testid="stDataFrame"], .stApp [data-testid="stTable"], .stApp .stPlotlyChart, .stApp [data-testid="stVegaLiteChart"] { max-width:100%; overflow-x:auto; }
    .stApp .p-hero { padding:22px 18px; border-radius:20px; }
    .stApp .p-hero h1 { font-size:1.6rem !important; }
    .stApp .p-glass, .stApp .p-card { padding:14px !important; }
    .stApp .b-wrap { max-width:100%; }
    .stApp iframe { max-width:100%; }
    .stApp [data-testid="stChatInput"] { max-width:100vw; }
}
@media (max-width: 420px) {
    .stApp [data-testid="stMainBlockContainer"], .stApp .block-container { padding:3rem 10px 4rem 10px !important; }
    .stApp .l-hero h1 { font-size:32px; }
    .stApp [data-testid="stMetricValue"] { font-size:1.4rem; }
}

@media (max-width: 900px) {
    .stApp .l-hero { grid-template-columns:1fr; padding:30px 22px; }
    .stApp .l-hero h1 { font-size:38px; }
    .stApp .l-links { display:none; }
    .stApp .l-grid4, .stApp .l-grid3 { grid-template-columns:1fr; }
    .stApp .l-mini { display:none; }
}
</style>
"""


def _html(s: str) -> str:
    """Strip indentation and blank lines so Streamlit's markdown keeps this as raw HTML."""
    return "\n".join(line.strip() for line in s.splitlines() if line.strip())


def _hero_background() -> str:
    """Optional photo: save a picture as assets/hero.jpg and it becomes the hero background."""
    p = PROJECT_ROOT / "assets" / "hero.jpg"
    if p.exists():
        b64 = base64.b64encode(p.read_bytes()).decode()
        return (
            "linear-gradient(90deg, rgba(255,255,255,.93) 0%, rgba(255,255,255,.6) 42%, rgba(255,255,255,0) 75%), "
            f"url(data:image/jpeg;base64,{b64}) center/cover no-repeat"
        )
    return (
        "radial-gradient(circle at 85% 20%, rgba(124,58,237,.18), transparent 45%), "
        "radial-gradient(circle at 10% 90%, rgba(37,99,235,.18), transparent 45%), var(--p-card)"
    )


def render_landing() -> None:
    """Public landing page shown before login."""
    bg = _hero_background()
    st.markdown(
        _html(
            f"""
        <div class="l-nav">
            <div class="l-logo"><div class="l-logo-mark">🚗</div>AutoIntel AI</div>
            <div class="l-links">
                <a href="#features">Features</a><a href="#how">How it works</a>
                <a href="?view=login" target="_self">Sign in</a>
            </div>
            <div class="l-cta"><a class="l-login" href="?view=login" target="_self">Log in</a>
                <a class="l-btn" href="?view=login" target="_self">Get started</a></div>
        </div>
        <div class="l-hero" style="background:{bg};">
            <div>
                <div class="l-chip">✦ AI-powered predictive maintenance</div>
                <h1>Keep every vehicle ahead of failure with <span>AI</span></h1>
                <p class="l-sub">AutoIntel AI turns battery, brake, engine and service data into clear,
                confident decisions - so you can prevent breakdowns, cut repair costs and keep customers safe.</p>
                <div class="l-btn-row">
                    <a class="l-btn" href="?view=login" target="_self">Get started free →</a>
                    <a class="l-btn-ghost" href="?view=login" target="_self">Log in</a>
                </div>
                <div class="l-checks"><span>English</span><span>తెలుగు</span><span>हिन्दी</span><span>Voice assistant</span></div>
            </div>
            <div class="l-visual">
                <div class="l-float-top">⚡ Risk detected early</div>
                <div class="l-card l-vehicle">
                    <div class="l-vehicle-head"><span>BMW X5 · Vehicle #204</span><span class="p-badge p-badge-high">High Risk</span></div>
                    <div class="l-stats">
                        <div class="l-stat"><b>62%</b><small>Battery</small></div>
                        <div class="l-stat"><b>71%</b><small>Brake wear</small></div>
                        <div class="l-stat"><b>104°C</b><small>Engine</small></div>
                    </div>
                    <div class="l-reco"><b>Recommended today</b><br>
                    Brake pads are close to the limit. Book a service within 7 days and check the cooling system.</div>
                </div>
                <div class="l-card l-mini"><small>Vehicle health</small><div class="big">80.5%</div><small>avg. battery</small></div>
                <div class="l-float-bot">🔧 Smart alerts</div>
            </div>
        </div>
        <div class="l-section" id="features">
            <h2>Everything your workshop needs</h2>
            <p class="l-center">One dashboard for prediction, alerts, reports and AI help.</p>
            <div class="l-grid4">
                <div class="l-card l-feature"><div class="ico">🧠</div><h4>Risk prediction</h4><p>ML model flags the likely issue and risk level for every vehicle.</p></div>
                <div class="l-card l-feature"><div class="ico">🔔</div><h4>Instant alerts</h4><p>Notify customers by in-app message and e-mail.</p></div>
                <div class="l-card l-feature"><div class="ico">💬</div><h4>AI + voice assistant</h4><p>Ask questions in your language and hear the answer spoken.</p></div>
                <div class="l-card l-feature"><div class="ico">📄</div><h4>PDF reports</h4><p>Generate a clean vehicle report for any customer in one click.</p></div>
            </div>
        </div>
        <div class="l-section" id="how">
            <h2>How it works</h2>
            <p class="l-center">From raw vehicle data to a clear next step.</p>
            <div class="l-grid3">
                <div class="l-card l-step"><div class="num">1</div><h4>Add the vehicle</h4><p>Enter or import customer and vehicle readings.</p></div>
                <div class="l-card l-step"><div class="num">2</div><h4>AI analyses it</h4><p>The model predicts the issue, risk and confidence.</p></div>
                <div class="l-card l-step"><div class="num">3</div><h4>Act on it</h4><p>Notify the customer, book service, download the report.</p></div>
            </div>
        </div>
        <div id="login" style="padding-top:36px;"></div>
        """
        ),
        unsafe_allow_html=True,
    )


def render_page_header(customers: List[Dict[str, Any]]) -> None:
    """Compact header for the Overview page (replaces the big 'Welcome back' banner)."""
    user = st.session_state.get("current_user", {}) or {}
    name = str(user.get("username", "user"))
    hour = datetime.now().hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    today = datetime.now().strftime("%A, %d %B %Y")
    if is_admin():
        title = "Welcome to AutoIntel AI"
        sub = f"{greeting}, {html.escape(name)} · {today} · {len(customers)} vehicles monitored"
        role = "Admin"
    else:
        title = "Welcome to AutoIntel AI"
        sub = f"{greeting}, {html.escape(name)} · {today}"
        role = "Customer"
    st.markdown(
        _html(
            f"""
        <div class="p-topbar">
            <div><h1>{title}</h1><div class="p-sub">{sub}</div></div>
            <div class="p-userchip"><div class="av">{html.escape(name[:1].upper())}</div>
                <div>{html.escape(name)}<br><small>{role}</small></div></div>
        </div>
        """
        ),
        unsafe_allow_html=True,
    )


# ==========================================================
# Pages
# ==========================================================
def fetch_feedback(customer_ids: Optional[List[Any]] = None, limit: int = 200, kind: Optional[str] = None) -> List[Dict[str, Any]]:
    """Feedback this account may see (the API scopes it: admin = all, customer = own vehicles). Newest first."""
    try:
        params: Dict[str, Any] = {"limit": limit}
        if kind:
            params["kind"] = kind
        res = requests.get(f"{API_URL}/feedback", params=params, headers=_api_headers(), timeout=5)
        if res.status_code == 200:
            rows = res.json()
            # An older API (not restarted yet) ignores `kind` and `limit`; then read the database directly instead.
            if not (kind and any(r.get("kind") != kind for r in rows)) and len(rows) <= limit:
                return rows
    except requests.RequestException:
        pass
    try:
        from backend.feedback import get_feedback
        if is_admin():
            return get_feedback(None, limit, kind)
        return get_feedback([int(i) for i in (customer_ids or []) if i is not None], limit, kind)
    except Exception:
        return []


def fetch_feedback_summary() -> Optional[Dict[str, Any]]:
    """Admin: totals counted in the database (so 3,500 reviews are all counted, not just the newest 200)."""
    if not st.session_state.get("_no_feedback_summary_api"):      # an older API answers 404: do not ask it again every click
        try:
            res = requests.get(f"{API_URL}/feedback/summary", headers=_api_headers(), timeout=5)
            if res.status_code == 200:
                return res.json()
            if res.status_code == 404:
                st.session_state["_no_feedback_summary_api"] = True
        except requests.RequestException:
            pass
    try:                                     # the API has not been restarted with the new code yet: ask the database directly
        from backend.feedback import feedback_summary
        return feedback_summary()
    except Exception:
        return None


def post_feedback(payload: Dict[str, Any]) -> Any:
    """(ok, message)."""
    try:
        res = requests.post(f"{API_URL}/feedback", json={k: v for k, v in payload.items() if not k.startswith("_")},
                            headers=_api_headers(), timeout=8)
        if res.status_code == 200:
            return True, res.json().get("message", "Thank you for your feedback!")
        try:
            detail = res.json().get("detail", "")
        except ValueError:
            detail = ""
        if res.status_code == 404 and not detail:
            return False, "the API doesn't have the feedback feature yet - replace backend/main.py and restart it."
        return False, str(detail) if isinstance(detail, str) and detail else f"the server answered HTTP {res.status_code}."
    except requests.RequestException:
        pass
    try:
        from backend.feedback import add_feedback
        user = st.session_state.get("current_user", {}) or {}
        add_feedback(
            customer_id=int(payload["customer_id"]), kind=payload["kind"], rating=payload["rating"],
            comment=payload.get("comment", ""), author=user.get("full_name") or user.get("username") or "",
            customer_name=payload.get("_customer_name", ""), vehicle=payload.get("_vehicle", ""),
            booking_id=payload.get("booking_id"), service_type=payload.get("_service_type", ""),
        )
        return True, "Thank you for your feedback!"
    except ValueError as exc:
        return False, str(exc)
    except Exception as exc:
        return False, f"the API server is not running at {API_URL} (and the local fallback failed: {exc})."


def _stars(n: Any) -> str:
    try:
        n = max(0, min(5, int(n)))
    except (TypeError, ValueError):
        n = 0
    return "★" * n + "☆" * (5 - n)


def _when(iso: Any) -> str:
    try:
        return datetime.fromisoformat(str(iso)).strftime("%d %b %Y")
    except (TypeError, ValueError):
        return ""


def _feedback_cards(items: List[Dict[str, Any]], show_customer: bool = False) -> str:
    """Vehicle feedback and service feedback look different: blue card about the vehicle itself,
    green card about one service job (with the service type and booking number)."""
    e = html.escape
    out = []
    for f in items:
        is_service = f.get("kind") == "service"
        try:
            rating = int(f.get("rating") or 0)
        except (TypeError, ValueError):
            rating = 0
        mood_cls, mood_txt = ("good", "Happy") if rating >= 4 else ("ok", "Okay") if rating == 3 else ("bad", "Unhappy")
        who = f'<span class="who">{e(str(f.get("customer_name") or f.get("author") or "Customer"))}</span> · ' if show_customer else ""
        tag = "🔧 Service feedback" if is_service else "🚗 Vehicle feedback"
        if is_service:
            bid = f.get("booking_id")
            sub = (f'<div class="sub">Service: <b>{e(str(f.get("service_type") or "-"))}</b>'
                   + (f' &nbsp;·&nbsp; Booking <b>#{e(str(bid))}</b>' if bid else "")
                   + (f' &nbsp;·&nbsp; Vehicle: {e(str(f.get("vehicle")))}' if f.get("vehicle") else "") + '</div>')
        else:
            sub = f'<div class="sub">Vehicle: <b>{e(str(f.get("vehicle") or "-"))}</b></div>'
        text = e(str(f.get("comment") or "")) or '<span class="when">(no comment)</span>'
        out.append(
            f'<div class="fb-item {"fb-service" if is_service else "fb-vehicle"}"><div class="top"><div>{who}<span class="tag">{tag}</span>'
            f'<span class="mood {mood_cls}">{mood_txt}</span></div>'
            f'<div><span class="stars">{_stars(rating)}</span> <span class="when">{_when(f.get("created_at"))}</span></div></div>'
            f'{sub}<div class="txt">{text}</div></div>'
        )
    return "".join(out)


_MOODS = ["😠 Very unhappy", "🙁 Unhappy", "😐 Okay", "🙂 Happy", "😍 Delighted"]


def _feedback_section(c: Dict[str, Any], bookings: List[Dict[str, Any]], mine: List[Dict[str, Any]]) -> None:
    """Customer writes how they feel about their vehicle / a completed service."""
    cid = c.get("id")
    vehicle = _vehicle_name(c.get("company"), c.get("vehicle_model"))
    nonce = st.session_state.get("_fb_nonce", 0)       # new keys after a submit = empty form again
    st.markdown("### 💬 Your feedback")
    st.caption("Tell us how you feel about your vehicle and your services - we read every message.")
    tab_v, tab_s = st.tabs(["🚗 About my vehicle", "🔧 About a service"])

    def form(prefix: str, extra: Dict[str, Any], label: str) -> None:
        mood = st.feedback("faces", key=f"{prefix}_mood_{cid}_{nonce}")
        if mood is not None:
            st.caption(f"You chose: {_MOODS[mood]}")
        text = st.text_area("Write your feedback (optional)", max_chars=1000, height=110, key=f"{prefix}_text_{cid}_{nonce}",
                            placeholder="What do you like? Anything that worries you? How was the service?")
        if st.button(label, key=f"{prefix}_send_{cid}_{nonce}", type="primary", icon=":material/send:"):
            if mood is None:
                st.warning("Please pick a face that matches how you feel.", icon="☝️")
                return
            payload = {"customer_id": cid, "rating": mood + 1, "comment": text.strip(), "_customer_name": c.get("customer_name", ""),
                       "_vehicle": vehicle, **extra}   # keys starting with "_" stay local (used only by the offline fallback)
            ok, msg = post_feedback(payload)
            if ok:
                st.session_state["_fb_nonce"] = nonce + 1
                st.session_state["_fb_flash"] = msg
                st.rerun()
            else:
                st.error(f"Could not send your feedback: {msg}")

    with tab_v:
        form("fbv", {"kind": "vehicle"}, "Send feedback")

    with tab_s:
        reviewed = {f.get("booking_id") for f in mine if f.get("kind") == "service"}
        done = [b for b in bookings if _is_serviced(b) and b.get("id") not in reviewed]
        if not done:
            st.info("When one of your services is completed, you can tell us how it went here.", icon="🔧")
        else:
            labels = {b["id"]: f"#{b['id']} · {b.get('service_type', '')} · {b.get('booking_date', '')}" for b in done}
            pick = st.selectbox("Which service?", list(labels), format_func=lambda i: labels[i], key=f"fbs_pick_{cid}_{nonce}")
            chosen = next(b for b in done if b["id"] == pick)
            form("fbs", {"kind": "service", "booking_id": pick, "_service_type": chosen.get("service_type", "")}, "Send service feedback")

    if mine:
        st.markdown("#### Your previous feedback")
        st.markdown(_html(_feedback_cards(mine[:8])), unsafe_allow_html=True)


def _customer_overview(c: Dict[str, Any], bookings: List[Dict[str, Any]], mine_feedback: List[Dict[str, Any]]) -> None:
    """The customer's home page for ONE vehicle: hero, health tiles, next steps, bookings, feedback."""
    e = html.escape
    user = st.session_state.get("current_user", {}) or {}
    first = str(user.get("full_name") or user.get("username") or "there").split()[0]
    comps = _vehicle_components(c)
    health = _health_score(_num(c.get("battery_health")), _num(c.get("brake_wear")))
    review = _build_review(c, comps, health)
    deg = int(health * 3.6)
    vehicle = _vehicle_name(c.get("company"), c.get("vehicle_model")) or "Your vehicle"
    hour = datetime.now().hour
    greet = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    age = _num(c.get("vehicle_age"))
    km = _num(c.get("mileage"))
    line = " · ".join(x for x in (
        str(c.get("city") or ""), f"{age:.0f} yrs old" if age is not None else "", f"{km:,.0f} km driven" if km is not None else "") if x)
    say = {"Good": "Everything looks good - keep following your regular service schedule.",
           "Fair": "Your vehicle is in fair shape, but a few things need a look soon.",
           "Needs attention": "Your vehicle needs attention - please book a service soon."}.get(review["verdict"], review["verdict"])
    chips = [f'{str(c.get("risk_level", "Low")).title()} risk', f'Service: {c.get("service_history", "N/A")}']
    if c.get("insurance"):
        chips.append(f'Insurance: {c.get("insurance")}')
    if c.get("warranty"):
        chips.append(f'Warranty: {c.get("warranty")}')
    chips_html = "".join(f'<span class="ov-chip">{e(str(x))}</span>' for x in chips)
    st.markdown(
        _html(f"""
        <div class="ov-hero">
          <div>
            <div class="ov-hi">{greet}, {e(first)} 👋</div>
            <div class="ov-car">{e(vehicle)}</div>
            <div class="ov-line">{e(line)}</div>
            <div class="ov-say">{e(say)}</div>
            <div class="ov-chips">{chips_html}</div>
          </div>
          <div class="ov-ring" style="background:conic-gradient(#FFFFFF {deg}deg, rgba(255,255,255,.28) 0deg);">
            <div class="ov-ring-in">{health}%<small>health score</small></div>
          </div>
        </div>
        """),
        unsafe_allow_html=True,
    )

    tiles = []
    for x in comps:
        label, color = _STATUS_STYLE[x["status"]]
        pill = (f'<span class="r-pill" style="background:{color}26;color:{color} !important;">{label}</span>'
                if x["status"] != "info" else f'<span class="r-muted" style="font-size:12.5px;">{e(x.get("extra", ""))}</span>')
        bar = (f'<div class="r-bar"><div style="width:{x["pct"]:.0f}%;background:{color};"></div></div>'
               if x.get("pct") is not None else "")
        tiles.append(f'<div class="r-tile"><div class="r-ico">{x["icon"]}</div><div class="r-name">{x["name"]}</div>'
                     f'<div class="r-val">{e(x["value"])}</div>{pill}{bar}</div>')
    st.markdown(f'<div class="r-grid">{"".join(tiles)}</div>', unsafe_allow_html=True)

    left, right = st.columns([3, 2])
    with left:
        steps = "".join(f'<li><span class="n">{i}</span><span>{e(step)}</span></li>' for i, step in enumerate(review["steps"], 1))
        st.markdown(_html(f"""
            <div class="p-glass r-card"><h4>✅ What to do next</h4><ul class="ov-steps">{steps}</ul></div>
        """), unsafe_allow_html=True)
        st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
        st.markdown(_html(f"""
            <div class="p-glass r-card"><h4>🔍 AI diagnosis</h4>
            <p><b>Predicted issue:</b> {e(str(c.get("predicted_issue", "N/A")))}</p>
            <p><b>Recommended action:</b> {e(str(c.get("recommended_action", "N/A")))}</p></div>
        """), unsafe_allow_html=True)
    with right:
        today = date.today()
        pending = [b for b in bookings if not _is_serviced(b)]
        upcoming = [b for b in pending if (_parse_day(b.get("booking_date")) or date.min) >= today]
        if upcoming:
            nxt = min(upcoming, key=lambda b: (_parse_day(b.get("booking_date")), str(b.get("booking_time", ""))))
            d = _parse_day(nxt.get("booking_date"))
            st.markdown(_html(f"""
                <div class="b-next"><div class="b-ico">📅</div><div>
                <div class="b-big">Next service: {e(d.strftime('%a, %d %b'))} at {e(str(nxt.get('booking_time', '')))}</div>
                <div class="b-small">{e(str(nxt.get('service_type', '')))}</div></div></div>
            """), unsafe_allow_html=True)
        else:
            st.markdown(_html("""
                <div class="b-next"><div class="b-ico">📅</div><div>
                <div class="b-big">No service booked</div>
                <div class="b-small">Book one in a minute from the button below.</div></div></div>
            """), unsafe_allow_html=True)

        rows = []
        for b in sorted(bookings, key=lambda b: str((_parse_day(b.get("booking_date")) or date.min).isoformat()), reverse=True)[:5]:
            d = _parse_day(b.get("booking_date"))
            if _is_serviced(b):
                dot, tag = "#22C55E", "Serviced"
            elif d is not None and d < today:
                dot, tag = "#EF4444", "Overdue"
            else:
                dot, tag = "#F59E0B", "Upcoming"
            cost = ""
            if bill_of is not None and _is_serviced(b) and has_bill(b):
                cost = f'<span class="what" style="flex:0 0 auto;text-align:right;">{e(inr(bill_of(b)["total"]))}<small>bill total</small></span>'
            rows.append(
                f'<div class="row"><span class="dot" style="background:{dot};"></span>'
                f'<span class="what">{e(str(b.get("service_type", "")))}<small>{e(d.strftime("%d %b %Y") if d else str(b.get("booking_date", "")))}</small></span>'
                f'{cost}<span class="r-pill" style="background:{dot}26;color:{dot} !important;">{tag}</span></div>')
        body = "".join(rows) or '<p class="r-muted">No bookings yet.</p>'
        st.markdown(_html(f'<div class="p-glass r-card"><h4>🔧 My services</h4><div class="ov-tl">{body}</div></div>'), unsafe_allow_html=True)

    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
    billed = [x for x in bookings if bill_of is not None and _is_serviced(x) and has_bill(x)]
    if billed:
        total_paid = sum(float(bill_of(x)["total"]) for x in billed)
        latest = max(billed, key=lambda x: str(x.get("serviced_at") or x.get("booking_date") or ""))
        st.markdown(_html(f"""
            <div class="b-next"><div class="b-ico">🧾</div><div>
            <div class="b-big">Billed for servicing so far: {e(inr(total_paid))}</div>
            <div class="b-small">{len(billed)} bill{'s' if len(billed) != 1 else ''} · latest: {e(str(latest.get('service_type', '')))} - {e(inr(bill_of(latest)['total']))}</div></div></div>
        """), unsafe_allow_html=True)
        if st.button("🧾 View / print my latest bill", key=f"my_open_bill_{c.get('id')}", width="stretch"):
            st.session_state["bill_view"] = latest.get("id")
            st.session_state.current_page = "bookings"
            st.rerun()
        st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)
    a, b_, c_ = st.columns(3)
    cid = c.get("id")
    if a.button("💬 Ask the AI Assistant", key=f"my_open_assistant_{cid}", width="stretch"):
        st.session_state.current_page = "assistant"
        st.rerun()
    if b_.button("📅 Book a service", key=f"my_open_booking_{cid}", width="stretch"):
        st.session_state.current_page = "bookings"
        st.rerun()
    if c_.button("📄 My vehicle report", key=f"my_open_report_{cid}", width="stretch"):
        st.session_state.current_page = "reports"
        st.rerun()
    st.markdown("<div style='height:18px;'></div>", unsafe_allow_html=True)

    flash = st.session_state.pop("_fb_flash", None)
    if flash:
        st.success(flash + " 💙", icon="✅")
    _feedback_section(c, bookings, [f for f in mine_feedback if f.get("customer_id") == cid])


def _live_ws_feed() -> None:
    """Real-time push: the browser itself opens WS /ws/telemetry and shows each reading the moment it arrives
    (no waiting for the 3-second refresh below). Silently stays idle when the API / admin token is missing."""
    token = st.session_state.get("auth_token")
    if not token:
        return
    import json as _json
    ws_url = API_URL.replace("https://", "wss://").replace("http://", "ws://") + "/ws/telemetry?token=" + str(token)
    html = """
<div id="box" style="font:13px 'Segoe UI',sans-serif;color:#cbd5e1;background:#0f172a;border:1px solid #334155;border-radius:10px;padding:8px 12px">
  <b id="st" style="color:#facc15">&#9679; connecting...</b>
  <div id="feed" style="margin-top:6px;max-height:112px;overflow:hidden"></div></div>
<script>
const WS_URL=__URL__; const st=document.getElementById('st'), feed=document.getElementById('feed');
const col={High:'#f87171',Medium:'#fb923c',Low:'#4ade80'};
function connect(){
  const ws=new WebSocket(WS_URL);
  ws.onopen=()=>{st.textContent='\u25CF LIVE (WebSocket)';st.style.color='#4ade80'};
  ws.onmessage=e=>{try{const d=JSON.parse(e.data);const r=d.reading||d;
    const row=document.createElement('div');
    row.innerHTML=new Date().toLocaleTimeString()+' &nbsp;<b>'+(d.customer_name||'Vehicle #'+(r.customer_id||''))+'</b> &nbsp;battery '+r.battery_health+'% &middot; engine '+r.engine_temperature+'&deg;C &middot; brake '+r.brake_wear+'% &middot; <span style="color:'+(col[r.risk_level]||'#cbd5e1')+'">'+(r.risk_level||'')+'</span>';
    feed.prepend(row);while(feed.children.length>5)feed.removeChild(feed.lastChild);}catch(x){}};
  ws.onclose=()=>{st.textContent='\u25CF reconnecting...';st.style.color='#facc15';setTimeout(connect,2000)};
}
connect();
</script>""".replace("__URL__", _json.dumps(ws_url))
    _embed_html(html, height=150)


@st.fragment(run_every=3)
def _live_telemetry_panel() -> None:
    """Admin overview: the newest sensor readings sent to POST /telemetry, refreshed every 3 seconds."""
    st.markdown("<br>", unsafe_allow_html=True)
    head, toggle = st.columns([5, 2])
    head.markdown("#### 📡 Live vehicle telemetry")
    live = toggle.toggle("Live updates", value=True, key="live_telemetry_on", help="Refreshes this panel every 3 seconds.")
    if not live:
        st.caption("Paused. Switch 'Live updates' on to continue.")
        return
    try:
        res = requests.get(f"{API_URL}/telemetry", headers=_api_headers(), params={"limit": 40}, timeout=3)
        rows = res.json() if res.status_code == 200 else None
    except Exception:
        rows = None
    if rows is None:
        st.caption("Live telemetry needs the API server and an administrator sign-in through it.")
        return
    if not rows:
        st.caption("No readings received yet. Vehicles send readings to POST /telemetry; for a demo run "
                   "`python tools/simulate_telemetry.py --username admin --password ...`.")
        return
    icon = {"High": "🔴 High", "Medium": "🟠 Medium", "Low": "🟢 Low"}
    table = pd.DataFrame([{
        "Time": str(r.get("created_at", ""))[11:19],
        "Customer": r.get("customer_name", ""),
        "Vehicle": r.get("vehicle", ""),
        "Battery %": r.get("battery_health"),
        "Brake wear %": r.get("brake_wear"),
        "Engine °C": r.get("engine_temperature"),
        "Tyre PSI": r.get("tire_pressure"),
        "Risk": icon.get(str(r.get("risk_level")), str(r.get("risk_level"))),
        "Issue": r.get("predicted_issue", ""),
    } for r in rows[:15]])
    st.dataframe(table, hide_index=True, width="stretch")
    newest = rows[0]
    st.caption(f"Latest: {newest.get('customer_name')} - {newest.get('vehicle')} at {str(newest.get('created_at', ''))[11:19]} UTC. "
               f"{len(rows)} recent readings loaded.")
    cid = newest.get("customer_id")
    same = [r for r in reversed(rows) if r.get("customer_id") == cid]
    if len(same) >= 2:
        trend = pd.DataFrame({"Battery %": [r.get("battery_health") for r in same],
                              "Brake wear %": [r.get("brake_wear") for r in same]})
        st.caption(f"Trend for {newest.get('customer_name')}")
        st.line_chart(trend, height=170)


def _feedback_tool_panel() -> None:
    """Admin: add / remove the reviews for the past service bookings."""
    if not st.session_state.get("_fb_upgrade_checked"):        # once per login: old one-line reviews become the detailed ones
        st.session_state["_fb_upgrade_checked"] = True
        done = _call_tool(["--upgrade"], "seed_feedback.py")
        if done and done[1]:
            st.session_state["_feedback_msg"] = done
            st.rerun()
    with st.expander("Feedback"):
        st.caption("Adds star ratings and comments for the past service bookings, plus a few reviews about the cars. "
                   "Add the service history first (Bookings page).")
        msg = st.session_state.pop("_feedback_msg", None)
        if msg:
            (st.success if msg[0] == 0 else st.warning)(msg[1] or "Done.")
        c1, c2, c3 = st.columns(3)
        if c1.button("Add feedback", key="fb_seed_add", type="primary", width="stretch"):
            _run_history_tool([], "seed_feedback.py")
        if c2.button("Replace feedback", key="fb_seed_reset", width="stretch"):
            _run_history_tool(["--reset"], "seed_feedback.py")
        if c3.button("Remove feedback", key="fb_seed_remove", width="stretch"):
            _run_history_tool(["--remove"], "seed_feedback.py")


def _centre_rating_table(centres: List[Dict[str, Any]]) -> None:
    """Average service rating per service centre (counted in the database)."""
    if not centres:
        return
    table = pd.DataFrame([{"Service centre": c["centre"], "Reviews": c["reviews"], "Average rating": c["avg"],
                           "Unhappy (1-2)": c["unhappy"]} for c in centres])
    with st.expander(f"Rating by service centre ({len(table)} centres)"):
        st.caption("Best rated first. Only centres with at least one service review are listed.")
        st.dataframe(table, hide_index=True, width="stretch", height=min(420, 38 + 35 * len(table)))


def _admin_feedback_panel(customers: Optional[List[Dict[str, Any]]] = None) -> None:
    """Admin overview: what customers wrote. The numbers cover ALL feedback; the lists show the newest ones."""
    st.markdown("<br>", unsafe_allow_html=True)
    st.markdown("#### 💬 Customer feedback")
    _feedback_tool_panel()
    summ = fetch_feedback_summary()
    if summ is None:                         # no API and no database access: fall back to the newest reviews
        newest = fetch_feedback(limit=500)
        v = [f for f in newest if f.get("kind") != "service"]
        sv = [f for f in newest if f.get("kind") == "service"]
        mean = lambda rows: round(sum(int(f.get("rating") or 0) for f in rows) / len(rows), 2) if rows else 0.0  # noqa: E731
        summ = {"total": len(newest), "unhappy": sum(1 for f in newest if int(f.get("rating") or 0) <= 2),
                "vehicle": {"count": len(v), "avg": mean(v)}, "service": {"count": len(sv), "avg": mean(sv)}, "centres": []}
    if not summ.get("total"):
        st.caption("No feedback yet - customers can write it on their Overview page.")
        return
    veh, svc = summ["vehicle"], summ["service"]

    def _avg(d: Dict[str, Any]) -> str:
        return f"{d['avg']:.1f} / 5  {_stars(round(d['avg']))}" if d["count"] else "No ratings yet"

    def _count(d: Dict[str, Any]) -> str:
        return f"{d['count']:,} review{'s' if d['count'] != 1 else ''}"

    unhappy = int(summ.get("unhappy") or 0)
    tiles = (
        ("🚗 Vehicle rating", _avg(veh), _count(veh), "#3B82F6"),
        ("🔧 Service rating", _avg(svc), _count(svc), "#10B981"),
        ("Feedback received", f"{summ['total']:,}", f"{veh['count']:,} vehicle · {svc['count']:,} service", "#8B5CF6"),
        ("Unhappy (1-2 stars)", f"{unhappy:,}", "needs follow-up" if unhappy else "all good", "#EF4444"),
    )
    for col, (label, value, hint, colour) in zip(st.columns(4), tiles):
        col.markdown(
            f'<div class="p-kpi" style="border-top:5px solid {colour};"><div class="p-kpi-label">{label}</div>'
            f'<div class="p-kpi-value" style="font-size:21px;">{value}</div>'
            f'<div class="when" style="margin-top:4px;">{hint}</div></div>',
            unsafe_allow_html=True,
        )
    st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)
    show = int(st.selectbox("Show the newest", [10, 25, 50, 100, 250], index=0, key="fb_show_n",
                            help="How many reviews to list in each tab. The numbers above always count every review."))
    _centre_rating_table(summ.get("centres", []))

    def _group(kind: Optional[str], total: int, avg: float, empty: str) -> None:
        if not total:
            st.caption(empty)
            return
        rows = fetch_feedback(limit=show, kind=kind)
        if kind:
            st.markdown(f'<div class="fb-head">Average {avg:.1f} / 5 {_stars(round(avg))}'
                        f'<span class="when">{total:,} review{"s" if total != 1 else ""}</span></div>', unsafe_allow_html=True)
        st.caption(f"Showing the newest {len(rows):,} of {total:,}.")
        st.markdown(_html(_feedback_cards(rows, show_customer=True)), unsafe_allow_html=True)

    tab_all, tab_vehicle, tab_service = st.tabs(
        [f"All ({summ['total']:,})", f"🚗 Vehicle feedback ({veh['count']:,})", f"🔧 Service feedback ({svc['count']:,})"])
    with tab_all:
        _group(None, summ["total"], 0.0, "")
    with tab_vehicle:
        _group("vehicle", veh["count"], veh["avg"], "No vehicle feedback yet. Customers write it about their car on their Overview page.")
    with tab_service:
        _group("service", svc["count"], svc["avg"], "No service feedback yet. Customers can rate a service after a booking is marked Serviced.")


def _kpi_hint(label: str, flagged: int, booked: int) -> str:
    """Small line under the Service Due tile that explains the number."""
    if label != tr("kpi_service_due"):
        return ""
    return (f'<div style="font-size:.78rem;opacity:.7;margin-top:2px">'
            f'{booked} booked pending · {flagged} flagged</div>')


def page_home(customers: List[Dict[str, Any]]) -> None:
    render_page_header(customers)

    if not is_admin():
        page_home_my_vehicle(my_customer_records(customers))
        return

    total = len(customers)
    high_risk = sum(1 for c in customers if str(c.get("risk_level", "")).lower() == "high")
    battery_vals = [_safe_float(c.get("battery_health", 0)) for c in customers if c.get("battery_health") not in (None, "")]
    avg_battery = round(sum(battery_vals) / len(battery_vals), 1) if battery_vals else 0.0
    flagged_due = sum(1 for c in customers if str(c.get("service_history", "")).lower() in ("needs service", "no history"))
    try:  # bookings still waiting to be serviced count as service due too
        booked_due = sum(1 for b in fetch_bookings(customers) if not _is_serviced(b))
    except Exception:
        booked_due = 0
    service_due = flagged_due + booked_due

    kpis = [
        (tr("kpi_total"), total),
        (tr("kpi_high_risk"), high_risk),
        (tr("kpi_avg_battery"), f"{avg_battery}%"),
        (tr("kpi_service_due"), service_due),
    ]
    cols = st.columns(4)
    for col, (label, value) in zip(cols, kpis):
        with col:
            st.markdown(
                f"""<div class="p-kpi"><div class="p-kpi-label">{label}</div>
                <div class="p-kpi-value">{value}</div>{_kpi_hint(label, flagged_due, booked_due)}</div>""",
                unsafe_allow_html=True,
            )

    st.markdown("<br>", unsafe_allow_html=True)

    left, right = st.columns([2, 1])
    with left:
        st.markdown(f'<div class="p-glass">', unsafe_allow_html=True)
        st.subheader(tr("nav_alerts"))
        risky = sorted(
            [c for c in customers if str(c.get("risk_level", "")).lower() in ("high", "medium")],
            key=lambda c: 0 if str(c.get("risk_level", "")).lower() == "high" else 1,
        )[:6]
        if not risky:
            st.caption(tr("notif_none"))
        else:
            for c in risky:
                cc1, cc2, cc3 = st.columns([3, 2, 2])
                cc1.write(f"**{c.get('customer_name')}**")
                cc2.write(c.get("vehicle_model", "N/A"))
                cc3.markdown(risk_badge(c.get("risk_level")), unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)

    with right:
        st.markdown('<div class="p-glass">', unsafe_allow_html=True)
        st.subheader("⚡ " + tr("nav_assistant"))
        st.caption(tr("assistant_reply_language_note"))
        if st.button(tr("nav_assistant"), key="home_open_assistant", width="stretch"):
            st.session_state.current_page = "assistant"
            st.rerun()
        if st.button(tr("nav_add_customer"), key="home_open_add", width="stretch"):
            st.session_state.current_page = "add_customer"
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    _admin_feedback_panel(customers)
    _live_ws_feed()
    _live_telemetry_panel()


def page_home_my_vehicle(my_records: List[Dict[str, Any]]) -> None:
    """Overview page for a plain customer account: only ever shows the
    vehicle record(s) matching their own login email, never anyone else's."""
    if not my_records:
        st.markdown('<div class="p-glass">', unsafe_allow_html=True)
        mail = str((st.session_state.get("current_user", {}) or {}).get("email") or "").strip()
        st.info(
            "We don't see a vehicle linked to your account yet. "
            "Once an admin adds or imports your vehicle using the same email "
            "you registered with, it will appear here automatically."
            + (f"\n\nYour account e-mail is **{mail}** - the vehicle record must use exactly this address." if mail else
               "\n\nYour account has no e-mail saved, so no vehicle can be linked to it.")
        )
        st.markdown("</div>", unsafe_allow_html=True)
        return

    # Notifications sent to this customer (e.g. from an admin's "Notify
    # customer" button on the Alerts page) - shown newest first, with a
    # way to dismiss/mark each one read.
    all_notes: List[Dict[str, Any]] = []
    for c in my_records:
        cid = c.get("id")
        if cid is not None:
            all_notes.extend(fetch_notifications(cid))
    unread_notes = [n for n in all_notes if not n.get("is_read")]
    if unread_notes and not st.session_state.get("_notif_toast_shown"):
        st.toast(f"You have {len(unread_notes)} new notification{'s' if len(unread_notes) != 1 else ''}", icon="🔔")
        st.session_state["_notif_toast_shown"] = True

    if all_notes:
        st.markdown('<div class="p-glass">', unsafe_allow_html=True)
        st.subheader(f"🔔 {tr('notif_title')}" + (f" ({len(unread_notes)} new)" if unread_notes else ""))
        for n in all_notes[:10]:
            note_id = n.get("id")
            is_read = bool(n.get("is_read"))
            ncol1, ncol2 = st.columns([5, 1])
            with ncol1:
                if is_read:
                    st.caption(n.get("message", ""))
                else:
                    st.markdown(f"**{n.get('message', '')}**")
            with ncol2:
                if not is_read and st.button("Dismiss", key=f"dismiss_note_{note_id}"):
                    mark_notification_read_ui(note_id)
                    st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)
        st.markdown("<br>", unsafe_allow_html=True)

    bookings = fetch_bookings(my_records)
    mine_feedback = fetch_feedback([c.get("id") for c in my_records])
    for c in my_records:
        _customer_overview(c, bookings, mine_feedback)
        st.markdown("<br>", unsafe_allow_html=True)


def page_customers_wrapper() -> None:
    st.markdown('<div class="p-glass">', unsafe_allow_html=True)
    try:
        customer_page()
    finally:
        # st.rerun() inside customer_page() raises, so a plain call after it
        # never ran and the cached list stayed stale for up to 15s.
        _load_customers.clear()
    st.markdown("</div>", unsafe_allow_html=True)


def page_add_customer() -> None:
    st.subheader(tr("quick_add_title"))
    left, right = st.columns([1.2, 1])

    with left:
        # Not an st.form: widgets inside a form don't rerun on change, so the
        # "Live AI Risk Preview" on the right would never update as promised.
        with st.container():
            name = st.text_input("Customer Name *")
            email = st.text_input("Email *")
            phone = st.text_input("Phone")
            city = st.text_input("City")
            company = st.selectbox("Company", ["BMW", "Mercedes-Benz"])
            model = st.text_input("Vehicle Model", value="BMW X5")
            age = st.slider("Vehicle Age (Years)", 0, 30, 3)
            mileage = st.number_input("Mileage (km)", min_value=0, value=45000)
            battery = st.slider("Battery Health (%)", 0, 100, 85)
            temp = st.slider("Engine Temperature (°C)", 40, 140, 90)
            pressure = st.slider("Tire Pressure (PSI)", 20, 50, 32)
            brake = st.slider("Brake Wear (%)", 0, 100, 20)
            history = st.selectbox("Service History", ["Regular Service", "Needs Service", "No History"])
            submitted = st.button(tr("nav_add_customer"), key="premium_add_customer_btn", type="primary", width="stretch")

        vehicle_snapshot = {
            "company": company, "vehicle_model": model, "vehicle_age": age,
            "mileage": mileage, "battery_health": battery, "engine_temperature": temp,
            "tire_pressure": pressure, "brake_wear": brake, "fuel_efficiency": 14.0,
            "service_history": history,
        }

        if submitted:
            if not name or not email:
                st.error("Customer Name and Email are required.")
            else:
                prediction = predict_risk(vehicle_snapshot)
                new_rec = {
                    "customer_name": name, "email": email, "phone": phone, "city": city,
                    **vehicle_snapshot,
                    "risk_level": prediction.get("risk_level", "Low"),
                    "predicted_issue": prediction.get("predicted_issue", "Not Predicted"),
                    "recommended_action": prediction.get("recommended_action", "Regular maintenance recommended."),
                    "insurance": "Active", "warranty": "Available",
                }
                db_add_customer(new_rec)
                _load_customers.clear()
                st.toast(f"'{name}' added - predicted risk: {new_rec['risk_level']}", icon=":material/check_circle:")
                st.rerun()

    with right:
        st.markdown('<div class="p-glass">', unsafe_allow_html=True)
        st.markdown(f"**{tr('quick_add_preview')}**")
        preview = predict_risk(vehicle_snapshot)
        st.markdown(risk_badge(preview.get("risk_level", "Low")), unsafe_allow_html=True)
        st.write(f"**Predicted issue:** {preview.get('predicted_issue', 'N/A')}")
        st.write(f"**Recommended action:** {preview.get('recommended_action', 'N/A')}")
        conf = preview.get("confidence")
        if conf is not None:
            try:
                st.progress(min(max(float(conf) / 100.0, 0.0), 1.0), text=f"AI confidence: {float(conf):.0f}%")
            except Exception:
                pass
        st.caption("Updates live as you move the sliders on the left.")
        st.markdown("</div>", unsafe_allow_html=True)


def _alert_message(c: Dict[str, Any]) -> str:
    """The alert text: built from the vehicle's real readings (battery, engine, tyres, brakes, fuel)."""
    try:
        from backend.notify_targets import condition_message
        return condition_message(c)
    except Exception:
        return (
            f"Vehicle alert for your {c.get('vehicle_model', 'vehicle')}: "
            f"risk level is {c.get('risk_level', 'N/A')}. "
            f"Predicted issue: {c.get('predicted_issue', 'N/A')}. "
            f"Recommended action: {c.get('recommended_action', 'N/A')}."
        )


def _set_alerts_page(page: int) -> None:
    st.session_state["alerts_page"] = page


def _weekly_alert_panel() -> None:
    """Admin: the automatic weekly alert (vehicle details to each customer, once every 7 days)."""
    try:
        import booking_extras as bx  # type: ignore
    except ImportError:
        try:
            from frontend import booking_extras as bx  # type: ignore
        except ImportError:
            return
    api_get, api_post = bx.api_get, bx.api_post
    if st.session_state.get("_no_weekly_alert_api"):
        return
    ok, info = api_get("/alerts/weekly/status", timeout=15)
    if not ok or not isinstance(info, dict):
        if "not found" in str(info).lower():               # the API has not been restarted with the weekly-alert code: stop asking
            st.session_state["_no_weekly_alert_api"] = True
        return
    on = bool(info.get("enabled"))
    with st.expander(f"Weekly alert to customers - {'ON' if on else 'OFF'} - {info.get('eligible', 0)} due now"):
        st.caption(
            f"Every {info.get('every_days', 7)} days each customer gets their vehicle details (readings, risk, predicted issue, "
            f"action, next booking) as an in-app notice and an e-mail. Risk levels: {', '.join(info.get('levels', []))}. "
            "Nobody gets two inside the week, even after a restart."
        )
        if not on:
            st.info("Automatic sending is off. Add WEEKLY_ALERT_AUTO=1 to .env and restart the API to turn it on.")
        elif info.get("last_run"):
            st.caption(f"Last run: {info['last_run']}")
        if info.get("sample"):
            st.caption(f"Sample message ({info.get('sample_customer', '')}):")
            st.code(info["sample"], language=None)
        if st.button("Send weekly alerts now", key="weekly_alert_btn", icon=":material/notifications_active:"):
            ok2, out = api_post("/alerts/weekly/send", {}, timeout=120)
            if ok2:
                st.success(f"Alerted {out['alerted']} customer(s); {out['emails_sent']} e-mail(s) delivered; {out['remaining']} left for the next run.")
                for pr in out.get("problems", []):
                    st.warning(pr)
            else:
                st.error(f"Could not send: {out}")


def page_alerts(customers: List[Dict[str, Any]]) -> None:
    st.subheader(tr("nav_alerts"))

    flash = st.session_state.pop("_alerts_flash", None)
    if flash:
        flash_text, flash_level = flash if isinstance(flash, tuple) else (flash, "success")
        if flash_level == "warning":
            st.warning(flash_text, icon=":material/warning:")   # stays on screen: something was NOT delivered
        else:
            st.success(flash_text, icon=":material/mark_email_read:")

    _weekly_alert_panel()

    # What has been sent so far, and whether each customer has read it yet.
    sent = fetch_all_notifications()
    latest_by_customer: Dict[Any, Dict[str, Any]] = {}
    for n in sent:  # newest first
        latest_by_customer.setdefault(n.get("customer_id"), n)
    name_by_id = {c.get("id"): c.get("customer_name", f"#{c.get('id')}") for c in customers}
    unread_sent = sum(1 for n in sent if not n.get("is_read"))
    with st.expander(f"✉ Sent notifications ({len(sent)} sent · {unread_sent} not read yet)"):
        st.caption(
            "A customer sees these under 🔔 Notifications in the sidebar and at the top of their Overview "
            "page after signing in with the SAME email as their customer record. They are also e-mailed "
            "(if e-mail is set up in .env; otherwise the e-mail is saved in logs/sent_emails.txt)."
        )
        if not sent:
            st.caption("Nothing sent yet - use 'Notify customer' on an alert below.")
        for n in sent[:20]:
            status = "✅ read" if n.get("is_read") else "🟡 not read yet"
            st.markdown(
                f"**{name_by_id.get(n.get('customer_id'), '#' + str(n.get('customer_id')))}** · "
                f"{_when(n.get('created_at'))} · {status}  \n{n.get('message', '')}"
            )
    search = st.text_input("Filter by name, model, or company", key="alerts_search")
    severity_filter = st.multiselect("Severity", ["High", "Medium", "Low"], default=["High", "Medium"], key="alerts_severity")
    notify_email_to = os.getenv("NOTIFY_EMAIL_TO", "").strip()
    st.caption(
        "Alerts are sent by e-mail"
        + (f" to {notify_email_to}" if notify_email_to else " to the customer's own address")
        + " (set NOTIFY_EMAIL_TO in .env to change this). The customer also gets the in-app notification."
    )

    filtered = customers
    if search:
        s = search.lower()
        filtered = [
            c for c in filtered
            if s in str(c.get("customer_name", "")).lower()
            or s in str(c.get("vehicle_model", "")).lower()
            or s in str(c.get("company", "")).lower()
        ]
    filtered = [c for c in filtered if str(c.get("risk_level", "Low")).title() in severity_filter]
    filtered.sort(key=lambda c: {"High": 0, "Medium": 1, "Low": 2}.get(str(c.get("risk_level", "Low")).title(), 3))

    if not filtered:
        st.info(tr("notif_none"))
        return

    # Paged: drawing every alert at once meant ~3,000 widgets (700+ buttons) for
    # 355 customers, re-sent to the browser on EVERY click on this page.
    total = len(filtered)
    page_size = st.selectbox("Alerts per page", [10, 25, 50], index=1, key="alerts_page_size")
    pages = max(1, (total + page_size - 1) // page_size)
    signature = (search.strip().lower(), tuple(sorted(severity_filter)), page_size)
    if st.session_state.get("alerts_sig") != signature:
        st.session_state["alerts_sig"] = signature
        st.session_state["alerts_page"] = 1
    page = min(max(int(st.session_state.get("alerts_page", 1)), 1), pages)
    st.session_state["alerts_page"] = page
    start = (page - 1) * page_size
    chunk = filtered[start:start + page_size]
    st.caption(f"Showing {start + 1}-{start + len(chunk)} of {total} alerts")

    for c in chunk:
        cid = c.get("id")
        reviewed = bool(c.get("reviewed", False))
        c1, c2, c3, c4 = st.columns([3, 2, 2, 2])
        c1.markdown(f"**{c.get('customer_name')}**  \n{c.get('vehicle_model')} · {c.get('company')}")
        last_note = latest_by_customer.get(cid)
        if last_note:
            c1.caption(f"✉ Notified {_when(last_note.get('created_at'))} · {'read' if last_note.get('is_read') else 'not read yet'}")
        c2.markdown(risk_badge(c.get("risk_level")), unsafe_allow_html=True)
        c3.write(c.get("predicted_issue", "N/A"))
        with c4:
            if reviewed:
                st.caption("✅ Reviewed")
                if st.button("Undo", key=f"unreview_{cid}"):
                    db_update_customer(cid, {"reviewed": False})
                    _load_customers.clear()
                    st.rerun()
            else:
                if st.button("Mark reviewed", key=f"review_{cid}"):
                    db_update_customer(cid, {"reviewed": True})
                    _load_customers.clear()
                    st.rerun()
            if st.button("Notify customer", key=f"notify_{cid}"):
                alert_message = _alert_message(c)
                sent_ok = notify_customer(cid, alert_message)
                if sent_ok:
                    where = c.get("email") or "the customer's email"
                    lines, all_ok = _delivery_lines(st.session_state.get("notify_result") or {})
                    text = (
                        f"**Saved in the app** for {c.get('customer_name')}: they will see it under 🔔 Notifications "
                        f"after signing in with {where}."
                    )
                    if lines:
                        text += "\n\n" + "\n".join(lines)
                    else:
                        text += "\n\n- E-mail: delivery status unknown (update the backend to see it)."
                        all_ok = False
                    st.session_state["_alerts_flash"] = (text, "success" if all_ok else "warning")
                    st.rerun()  # reload so the 'Sent notifications' list above includes it
                else:
                    st.error(f"Could not send the notification: {st.session_state.get('notify_error') or 'check backend connectivity.'}")

    prev_col, mid_col, next_col = st.columns([1, 2, 1], vertical_alignment="center")
    prev_col.button("Previous", key="alerts_prev", icon=":material/chevron_left:",
                    disabled=page <= 1, on_click=_set_alerts_page, args=(page - 1,))
    mid_col.markdown(f"<div style='text-align:center;'>Page {page} of {pages}</div>", unsafe_allow_html=True)
    next_col.button("Next", key="alerts_next", icon=":material/chevron_right:",
                    disabled=page >= pages, on_click=_set_alerts_page, args=(page + 1,))


# ----------------------------------------------------------
# AI Assistant: answers that must be right are written from the app's own data, not guessed by the model.
# ----------------------------------------------------------
_PRICE_TABLE: Dict[str, Tuple[int, int]] = {      # service: (labour, typical parts) in rupees - same table as the booking estimate
    "General service": (1500, 1200), "Oil & filter change": (800, 1500), "Brake inspection / repair": (1200, 2500),
    "Battery check / replacement": (300, 4500), "Tire service & alignment": (900, 1800),
    "Engine / cooling system check": (1000, 1500), "AC service": (1200, 800), "Full vehicle inspection": (1000, 0),
}
_COST_WORDS = ("cost", "coast", "price", "pricing", "charge", "charges", "bill", "amount", "expense", "expensive", "rupee", "rupees",
               "rupes", "ruppes", "inr", "rs ", "how much", "estimate", "budget", "fees", "fee", "pay")
_PART_WORDS = {"brake": "Brake inspection / repair", "battery": "Battery check / replacement", "tyre": "Tire service & alignment",
               "tire": "Tire service & alignment", "alignment": "Tire service & alignment", "engine": "Engine / cooling system check",
               "coolant": "Engine / cooling system check", "cooling": "Engine / cooling system check", "oil": "Oil & filter change",
               "filter": "Oil & filter change", "ac ": "AC service", "air condition": "AC service"}


def _rupees(x: float) -> str:
    """Indian digit grouping: 12,34,567."""
    n = int(round(x))
    sign, digits = ("-" if n < 0 else ""), str(abs(n))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    return f"{sign}\u20b9{digits}"


def _assistant_intent(question: str) -> Optional[str]:
    """Which questions are answered from data: cost / parts / one component. None = let the AI model answer."""
    q = f" {str(question).lower()} "
    if not str(question).isascii():
        return None
    if any(w in q for w in _COST_WORDS):
        return "cost"
    if any(p in q for p in ("which part", "what part", "affected part", "effect part", "efffect part", "parts in", "parts need", "parts to")):
        return "parts"
    for word, kind in (("brake", "brake"), ("tyre", "tyre"), ("tire", "tyre"), ("engine", "engine"), ("temperature", "engine"),
                       ("battery", "battery"), ("fuel", "fuel"), ("mileage", "fuel")):
        if word in q:
            return kind
    return None


def _services_for_question(question: str, c: Dict[str, Any]) -> List[str]:
    q = f" {str(question).lower()} "
    named = []
    for word, svc in _PART_WORDS.items():
        if word in q and svc not in named:
            named.append(svc)
    if named:
        return named
    return [svc for svc, _why in _suggest_services(c)]


def _cost_answer(question: str, c: Dict[str, Any]) -> str:
    """Service cost in rupees for the vehicle's own problems (or the part the customer named), GST included."""
    name = " ".join(str(x) for x in (c.get("company"), c.get("vehicle_model")) if x) or "your vehicle"
    risk = str(c.get("risk_level") or "Low").lower()
    factor = {"low": 1.0, "medium": 1.2, "high": 1.5}.get(risk, 1.0)
    try:
        from backend.service_extras import GST_PERCENT as gst_pct  # type: ignore
    except Exception:
        gst_pct = 18
    lines, low_total, high_total = [], 0, 0
    for svc in _services_for_question(question, c):
        lab, prt = _PRICE_TABLE.get(svc, (0, 0))
        low, high = lab + round(prt * 0.6), lab + round(prt * factor)
        low_total += low
        high_total += high
        lines.append(f"- {svc}: {_rupees(low)} to {_rupees(high)}")
    if not lines:
        return "I could not find a price for that service. Please ask the service centre for a quote."
    g = 1 + float(gst_pct) / 100
    return (f"Estimated service cost for your {name} (in Indian rupees, before GST):\n" + "\n".join(lines)
            + f"\nTotal: {_rupees(low_total)} to {_rupees(high_total)}; with {float(gst_pct):g}% GST about "
              f"{_rupees(low_total * g)} to {_rupees(high_total * g)}. "
              "This is only an estimate - the final bill is made by the service centre after the work, and it can also be seen when you book.")


def _parts_answer(c: Dict[str, Any]) -> str:
    """The parts of THIS vehicle that need attention, with the real readings."""
    name = " ".join(str(x) for x in (c.get("company"), c.get("vehicle_model")) if x) or "your vehicle"
    found = _suggest_services(c)
    lines = [f"- {svc}: {why}" for svc, why in found]
    return (f"Parts of your {name} that need attention:\n" + "\n".join(lines)
            + "\nAsk 'how much will it cost' to see the price in rupees.")


def _quick_answer(kind: str, c: Dict[str, Any]) -> str:
    """Instant answer for the four quick buttons, written from the vehicle's own readings (no AI model, so no waiting)."""
    def num(key: str) -> Optional[float]:
        try:
            v = c.get(key)
            return None if v in (None, "") else float(v)
        except (TypeError, ValueError):
            return None

    name = " ".join(str(x) for x in (c.get("company"), c.get("vehicle_model")) if x) or "your vehicle"
    risk = str(c.get("risk_level") or "Low").title()
    batt, temp, tyre, brake, fuel, km = (num("battery_health"), num("engine_temperature"), num("tire_pressure"),
                                         num("brake_wear"), num("fuel_efficiency"), num("mileage"))
    if kind == "battery":
        if batt is None:
            return f"No battery reading is recorded for {name} yet. Please add one or ask the service centre to test it."
        state = ("good" if batt >= 75 else "fair - keep an eye on it" if batt >= 60 else "low - it is close to needing replacement")
        todo = ("No action needed; re-check at the next service." if batt >= 75 else
                "Have it load-tested at the next service." if batt >= 60 else
                "Book a battery test soon; avoid short trips and leaving lights or the stereo on.")
        return f"The battery health of your {name} is {batt:g}%, which is {state}. {todo}"
    if kind == "brake":
        if brake is None:
            return f"No brake-wear reading is recorded for {name} yet."
        state = ("good" if brake < 40 else "moderate - plan a check" if brake < 70 else "high - the pads are close to the limit")
        return (f"Brake wear on your {name} is {brake:g}%, which is {state}. "
                + ("Routine check at the next service." if brake < 70 else "Book a brake inspection within a week; avoid hard braking until then."))
    if kind == "tyre":
        if tyre is None:
            return f"No tyre-pressure reading is recorded for {name} yet."
        state = "in the normal range (about 30-35 PSI)" if 28 <= tyre <= 36 else "outside the normal range (about 30-35 PSI)"
        return (f"Tyre pressure on your {name} is {tyre:g} PSI, which is {state}. "
                + ("Check it monthly." if 28 <= tyre <= 36 else "Please correct it at a petrol station and check for slow leaks."))
    if kind == "engine":
        if temp is None:
            return f"No engine-temperature reading is recorded for {name} yet."
        state = "normal" if temp <= 100 else "high" if temp <= 110 else "too high"
        return (f"Engine temperature of your {name} is {temp:g} C, which is {state}. "
                + ("No action needed." if temp <= 100 else "Check the coolant level and the cooling system soon; do not drive long distances if it keeps rising."))
    if kind == "service":
        parts = []
        if brake is not None and brake >= 70:
            parts.append(f"brake pads (wear {brake:g}%)")
        if batt is not None and batt < 60:
            parts.append(f"battery ({batt:g}%)")
        if temp is not None and temp > 105:
            parts.append(f"cooling system (engine {temp:g} C)")
        if tyre is not None and not 28 <= tyre <= 36:
            parts.append(f"tyre pressure ({tyre:g} PSI)")
        when = {"High": "within 7 days", "Medium": "within the next 2-3 weeks"}.get(risk, "at your regular interval (about every 6 months or 10,000 km)")
        text = f"A service is recommended {when} for your {name}."
        if parts:
            text += " Ask the centre to check: " + ", ".join(parts) + "."
        if c.get("recommended_action"):
            text += f" Recommended action: {c.get('recommended_action')}"
        return text.strip()
    if kind == "risk":
        notes = []
        if batt is not None and batt < 70:
            notes.append(f"battery health is {batt:g}%")
        if brake is not None and brake >= 60:
            notes.append(f"brake wear is {brake:g}%")
        if temp is not None and temp > 100:
            notes.append(f"engine temperature is {temp:g} C")
        if tyre is not None and not 28 <= tyre <= 36:
            notes.append(f"tyre pressure is {tyre:g} PSI")
        if km is not None and km > 80000:
            notes.append(f"mileage is high ({km:,.0f} km)")
        why = ("because " + ", ".join(notes) + ".") if notes else "because its readings are within normal limits."
        issue = f" Predicted issue: {c.get('predicted_issue')}." if c.get("predicted_issue") else ""
        return f"Your {name} is rated {risk} risk {why}{issue}"
    tips = []
    if tyre is not None and tyre < 30:
        tips.append(f"inflate the tyres (now {tyre:g} PSI) to the recommended pressure")
    else:
        tips.append("keep tyre pressure at the recommended value")
    tips.append("drive smoothly - avoid hard acceleration and braking")
    if temp is not None and temp > 100:
        tips.append(f"have the cooling system checked (engine {temp:g} C)")
    tips.append("service the air filter and engine oil on time")
    now = f" Current fuel efficiency is {fuel:g} km/L." if fuel is not None else ""
    return f"To improve fuel efficiency of your {name}: " + "; ".join(tips) + "." + now


_PROJECT_BLURB = (
    "About AutoIntel AI: it predicts a vehicle's risk level (Low / Medium / High), the likely issue and a recommended action from "
    "sensor readings (battery health, engine temperature, tyre pressure, brake wear, fuel efficiency, mileage, age) using a Random Forest "
    "machine-learning model. Customers book services at service centres, the admin sees all bookings and bills, and customers get "
    "alerts in the app and by e-mail."
)


def _usd_rate() -> float:
    try:
        return max(1.0, float(os.getenv("USD_INR_RATE", "85")))
    except ValueError:
        return 85.0


def _assistant_facts(question: str, c: Dict[str, Any]) -> str:
    """Facts computed by the app and handed to the AI model, so it can answer ANY question without inventing numbers.
    (The model still writes the answer; it is not a canned reply.)"""
    q = f" {str(question).lower()} "
    lines = []
    try:
        found = _suggest_services(c)
        lines.append("Parts / services this vehicle needs now: " + "; ".join(f"{svc} ({why})" for svc, why in found) + ".")
    except Exception:
        pass
    if any(w in q for w in _COST_WORDS) or any(w in q for w in ("dollar", "usd", "$", "euro", "pound")):
        lines.append("Price facts (from the app's own price table):\n" + _cost_answer(question, c))
        rate = _usd_rate()
        risk = str(c.get("risk_level") or "Low").lower()
        factor = {"low": 1.0, "medium": 1.2, "high": 1.5}.get(risk, 1.0)
        low = sum(_PRICE_TABLE.get(x, (0, 0))[0] + round(_PRICE_TABLE.get(x, (0, 0))[1] * 0.6) for x in _services_for_question(question, c))
        high = sum(_PRICE_TABLE.get(x, (0, 0))[0] + round(_PRICE_TABLE.get(x, (0, 0))[1] * factor) for x in _services_for_question(question, c))
        lines.append(f"Same total in US dollars (approximate, 1 US dollar = \u20b9{rate:g}, before GST): "
                     f"${low / rate:,.0f} to ${high / rate:,.0f}. Use this only if the customer asks for dollars or another currency.")
    return "\n".join(lines)


def _recent_chat_text(turns: int = 3) -> str:
    """The last few questions and answers, so a follow-up such as 'give it in rupees' is understood."""
    hist = st.session_state.get("chat_history", [])[-turns:]
    if not hist:
        return ""
    lines = ["Earlier conversation:"]
    for t in hist:
        lines.append(f"Customer: {str(t.get('question', ''))[:200]}")
        lines.append(f"Assistant: {str(t.get('answer', ''))[:300]}")
    return "\n".join(lines) + "\n\n"


def page_assistant(customers: List[Dict[str, Any]]) -> None:
    st.subheader(tr("nav_assistant"))
    st.caption(tr("assistant_reply_language_note"))

    # A plain customer account can only ever chat in the context of its
    # own vehicle(s); an admin can pick any customer in the system.
    scoped = customers if is_admin() else my_customer_records(customers)

    if not scoped:
        if is_admin():
            st.info("Add a customer first to chat about their vehicle.")
        else:
            st.info(
                "We don't see a vehicle linked to your account yet - once an "
                "admin adds or imports it using your account email, you'll be "
                "able to ask questions about it here."
            )
        return

    options = {f"{c.get('customer_name')} · {c.get('vehicle_model')}": c for c in scoped}
    if len(options) == 1:
        picked_label = next(iter(options))
        st.caption(f"Vehicle context: **{picked_label}**")
    else:
        picked_label = st.selectbox("Vehicle context", list(options.keys()))
    active = options[picked_label]

    # The conversation lives in its own container so a NEW question and answer
    # can be drawn right into it (above the input box) without re-running the
    # whole dashboard afterwards, which used to double the wait.
    history_box = st.container()
    with history_box:
        for turn in st.session_state.chat_history[-12:]:
            st.markdown(f'<div class="p-chat-bubble-user">{_bubble_text(turn["question"])}</div>', unsafe_allow_html=True)
            st.markdown(f'<div class="p-chat-bubble-ai">{_bubble_text(turn["answer"])}</div>', unsafe_allow_html=True)
            if turn.get("meta"):
                st.caption(turn["meta"])

    quick_cols = st.columns(4)
    quick_qs = [
        ("Battery Status", f"What is the current battery health and status for {active.get('vehicle_model')}?"),
        ("Next Service", f"When is the next service recommended for {active.get('vehicle_model')}?"),
        ("Risk Explain", f"Why is {active.get('vehicle_model')} rated {active.get('risk_level')} risk?"),
        ("Fuel Advice", f"How can I improve fuel efficiency for {active.get('vehicle_model')}?"),
    ]
    quick_question = None
    quick_kind = None
    for col, (label, q), kind in zip(quick_cols, quick_qs, ("battery", "service", "risk", "fuel")):
        if col.button(label, width="stretch", key=f"quick_{label}"):
            quick_question, quick_kind = q, kind

    typed_question = st.chat_input("Ask about battery, engine, service, mileage...")
    try:
        from frontend.web_wake import render_web_wake
        render_web_wake()
    except Exception:
        pass
    mic_question = None
    if st.session_state.voice_enabled:
        # A small microphone icon; the recorder opens in a pop-over so it no longer takes a whole row of the page.
        # Record in the browser: no PyAudio needed, and it works with the browser's own microphone permission.
        mic_col, hint_col = st.columns([1, 9], vertical_alignment="center")
        with mic_col.popover("", icon=":material/mic:", help="Ask by voice"):
            st.caption("Press the microphone, speak, then press stop. The answer is read aloud.")
            clip = st.audio_input("Ask by voice", key="assistant_voice_clip", label_visibility="collapsed")
        hint_col.caption("Voice is on - click the microphone to ask by voice; the answer is spoken back.")
        if clip is not None:
            clip_bytes = clip.getvalue()
            clip_id = hash(clip_bytes)
            if st.session_state.get("_last_voice_clip") != clip_id:       # handle each recording only once
                st.session_state["_last_voice_clip"] = clip_id
                with st.spinner("Listening to your question..."):
                    heard = transcribe_recording(clip_bytes)
                if heard:
                    st.info(f"You asked: {heard}", icon=":material/mic:")
                    mic_question = heard
    else:
        st.caption("Voice is disabled - enable it in the sidebar to ask by voice.")

    question = quick_question or mic_question or typed_question
    if question:
        prompt = f"""
You are AutoIntel AI, a friendly, knowledgeable vehicle maintenance assistant. Answer ANY question the customer asks:
questions about this vehicle, servicing, costs, parts, driving, safety, and also about this project or general topics.
{_PROJECT_BLURB}

Vehicle: {active.get('company', '')} {active.get('vehicle_model')} (age {active.get('vehicle_age')} years)
Predicted Issue: {active.get('predicted_issue')}
Risk Level: {active.get('risk_level')}
Recommended Action: {active.get('recommended_action')}
Battery Health: {active.get('battery_health')} %
Engine Temperature: {active.get('engine_temperature')} C
Tyre Pressure: {active.get('tire_pressure')} PSI
Brake Wear: {active.get('brake_wear')} %
Fuel Efficiency: {active.get('fuel_efficiency')} km/L
Mileage: {active.get('mileage')} km
{_assistant_facts(question, active)}

{_recent_chat_text()}Rules: prices are in Indian rupees (\u20b9) unless the customer asks for another currency. Take any numbers about this
vehicle only from the data above and never invent prices or readings. Answer exactly what was asked (do not repeat an earlier
answer), use the earlier conversation to understand follow-ups, and be honest when you do not know.

Customer Question:
{question}
"""
        # Show the user's question immediately, then stream the answer into a
        # live placeholder as it is generated.
        with history_box:
            st.markdown(f'<div class="p-chat-bubble-user">{_bubble_text(question)}</div>', unsafe_allow_html=True)
            answer_placeholder = st.empty()
            answer_placeholder.markdown('<div class="p-chat-bubble-ai">Thinking…</div>', unsafe_allow_html=True)

            def _on_stream_update(partial_text: str) -> None:
                answer_placeholder.markdown(f'<div class="p-chat-bubble-ai">{_bubble_text(partial_text)}▌</div>', unsafe_allow_html=True)

            english = str(get_current_language()).lower().startswith("en")
            if quick_kind and question == quick_question and english:
                t0 = time.perf_counter()          # the four buttons: instant, written from the vehicle's readings
                answer = _quick_answer(quick_kind, active)
                st.session_state["last_ai_meta"] = {"via": "your vehicle's readings (instant)", "seconds": round(time.perf_counter() - t0, 2)}
            else:
                answer = ask_ai(prompt, model_label=st.session_state.selected_model, stream_callback=_on_stream_update)
                if (st.session_state.get("last_ai_meta") or {}).get("via") == "offline mode":
                    # no AI model is running: still give a real answer from the app's own data instead of a fixed message
                    kind = _assistant_intent(question)
                    answer = (_cost_answer(question, active) if kind == "cost" else _parts_answer(active) if kind == "parts"
                              else _quick_answer(kind or "risk", active))
                    st.session_state["last_ai_meta"] = {"via": "your vehicle's data (AI model not running)", "seconds": 0.0}

            answer_placeholder.markdown(f'<div class="p-chat-bubble-ai">{_bubble_text(answer)}</div>', unsafe_allow_html=True)

            info = st.session_state.get("last_ai_meta") or {}
            meta = f"Answered by {info.get('via', 'AI')} in {info.get('seconds', '?')} s" if info else ""
            if meta:
                st.caption(meta)

        st.session_state.chat_history.append({"question": question, "answer": answer, "meta": meta})
        st.session_state.last_ai_response = answer
        if st.session_state.get("voice_enabled"):
            render_browser_tts(answer, key="assistant_auto_tts")   # the answer is read aloud as soon as it appears

    if st.session_state.get("last_ai_response") and st.session_state.voice_enabled:
        cta1, cta2, _gap = st.columns([1, 1, 8])
        if cta1.button("", key="assistant_replay", icon=":material/volume_up:", help="Replay the answer aloud"):
            render_browser_tts(st.session_state.last_ai_response, key="assistant_tts")
        if cta2.button("", key="assistant_stop_voice", icon=":material/stop_circle:", help="Stop the voice"):
            _embed_html("<script>(window.parent.speechSynthesis || window.speechSynthesis).cancel();</script>", height=0)

    if st.session_state.chat_history:
        transcript = "\n\n".join(
            f"You: {t['question']}\nAutoIntel AI: {t['answer']}" for t in st.session_state.chat_history
        )
        st.download_button(
            "⬇ Export conversation (.txt)",
            data=transcript,
            file_name=f"autointel_chat_{datetime.now().strftime('%Y%m%d_%H%M')}.txt",
            key="export_chat",
        )


def page_analytics(customers: List[Dict[str, Any]]) -> None:
    st.subheader(tr("analytics_title"))
    if not customers:
        st.info("No customer data yet - add customers to see analytics.")
        return

    df = pd.DataFrame(customers)

    col1, col2 = st.columns(2)
    with col1:
        st.markdown(f"**{tr('analytics_risk_dist')}**")
        if "risk_level" in df.columns:
            counts = df["risk_level"].fillna("Low").value_counts().reset_index()
            counts.columns = ["Risk Level", "Count"]
            if px is not None:
                fig = px.pie(
                    counts, names="Risk Level", values="Count", hole=0.55,
                    color="Risk Level",
                    color_discrete_map={"High": "#EF4444", "Medium": "#F59E0B", "Low": "#22C55E"},
                )
                fig.update_layout(margin=dict(t=20, b=50, l=20, r=20), height=360)
                _style_fig(fig)
                st.plotly_chart(fig, width="stretch", theme=None)
            else:
                st.bar_chart(counts.set_index("Risk Level"))

    with col2:
        st.markdown(f"**{tr('analytics_top_makes')}**")
        if "company" in df.columns:
            make_counts = df["company"].fillna("Unknown").value_counts().reset_index()
            make_counts.columns = ["Company", "Count"]
            if px is not None:
                fig2 = px.bar(make_counts, x="Company", y="Count", color="Company")
                fig2.update_layout(margin=dict(t=20, b=70, l=70, r=20), height=360, showlegend=False)
                _style_fig(fig2)
                st.plotly_chart(fig2, width="stretch", theme=None)
            else:
                st.bar_chart(make_counts.set_index("Company"))

    st.markdown(f"**{tr('analytics_battery_vs_brake')}**")
    if {"battery_health", "brake_wear"}.issubset(df.columns):
        plot_df = df.copy()
        plot_df["battery_health"] = pd.to_numeric(plot_df["battery_health"], errors="coerce")
        plot_df["brake_wear"] = pd.to_numeric(plot_df["brake_wear"], errors="coerce")
        plot_df = plot_df.dropna(subset=["battery_health", "brake_wear"])
        if not plot_df.empty and px is not None:
            fig3 = px.scatter(
                plot_df, x="battery_health", y="brake_wear",
                color=plot_df.get("risk_level", None),
                color_discrete_map={"High": "#EF4444", "Medium": "#F59E0B", "Low": "#22C55E"},
                hover_data=["customer_name", "vehicle_model"] if "customer_name" in plot_df.columns else None,
                labels={"battery_health": "Battery Health (%)", "brake_wear": "Brake Wear (%)"},
            )
            fig3.update_layout(margin=dict(t=20, b=70, l=70, r=20), height=400)
            _style_fig(fig3)
            st.plotly_chart(fig3, width="stretch", theme=None)
        elif not plot_df.empty:
            st.scatter_chart(plot_df, x="battery_health", y="brake_wear")

    if is_admin() and bx is not None and hasattr(bx, "mlops_panel"):
        bx.mlops_panel()


# ==========================================================
# Service booking
# ==========================================================
SERVICE_TYPES = [
    "General service",
    "Oil & filter change",
    "Brake inspection / repair",
    "Battery check / replacement",
    "Tire service & alignment",
    "Engine / cooling system check",
    "AC service",
    "Full vehicle inspection",
    "Other",
]
BOOKING_SLOTS = ["09:00 AM", "10:00 AM", "11:00 AM", "12:00 PM", "02:00 PM", "03:00 PM", "04:00 PM", "05:00 PM"]


@st.cache_data(show_spinner=False, ttl=30)
def _service_centers_cached(_v: int = 0) -> List[Dict[str, Any]]:
    """Centres a customer can choose. API first, the in-process module when the API is down."""
    try:
        res = requests.get(f"{API_URL}/service-centers", timeout=3)
        if res.status_code == 200:
            return res.json()
    except requests.RequestException:
        pass
    try:
        from backend.service_centers import list_centers
        return list_centers()
    except Exception:
        return []


def _service_centers_now() -> List[Dict[str, Any]]:
    """Cached list, but an EMPTY answer is never kept (it usually means the API was still starting)."""
    rows = _service_centers_cached(st.session_state.get("_centers_v", 0))
    if not rows:
        _service_centers_cached.clear()
    return rows


def _centers_for(city: Any, company: Any) -> List[Dict[str, Any]]:
    """All active centres that service this brand, the customer's own city first."""
    want = str(company or "").strip().lower()
    rows = [c for c in _service_centers_now()
            if not c.get("brands") or not want or want in str(c.get("brands")).lower()]
    home = str(city or "").strip().lower()
    return sorted(rows, key=lambda c: (str(c.get("city", "")).lower() != home, str(c.get("city", "")), str(c.get("name", ""))))


def _center_cell(b: Dict[str, Any]) -> str:
    """HTML for the 'Service centre' column of the bookings table: name, place and a map link."""
    e = html.escape
    name = str(b.get("center_name") or b.get("dealer_name") or "")
    if not name:
        return "-"
    place = ", ".join(x for x in (str(b.get("center_address") or ""),) if x)
    link = (f' &middot; <a href="{e(str(b.get("center_map_url")))}" target="_blank" rel="noopener">map</a>'
            if b.get("center_map_url") else "")
    sub = f"<br><small>{e(place)}{link}</small>" if place else ""
    return f"{e(name)}{sub}"


def _vehicle_name(company: Any, model: Any) -> str:
    """'BMW' + 'BMW X5' -> 'BMW X5' (the model often already starts with the make)."""
    import re
    company, model = str(company or "").strip(), str(model or "").strip()
    first = re.split(r"[\s\-]+", company.lower())[0] if company else ""
    if first and model.lower().startswith(first):   # also 'Mercedes-Benz' + 'Mercedes S-Class'
        return model
    return f"{company} {model}".strip()


def _phone_digits(phone: Any) -> str:
    return "".join(ch for ch in str(phone or "") if ch.isdigit())


@st.cache_data(show_spinner=False, ttl=8, max_entries=6)
def _bookings_from_api(auth: str) -> List[Dict[str, Any]]:
    """GET /bookings, kept for 8 s per login: one page used to download ALL bookings (~3 MB for 4,700) several times on
    every click. A failed call raises, so a failure is never cached."""
    res = requests.get(f"{API_URL}/bookings", headers={"Authorization": auth} if auth else {}, timeout=5)
    if res.status_code != 200:
        raise RuntimeError(f"HTTP {res.status_code}")
    return res.json()


def fetch_bookings(customers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Bookings this account may see. The API applies the access rules (admin: all,
    customer: only bookings made with the phone of their own record); if the API
    can't be used, the same rules are applied here to the in-process data."""
    try:
        return _bookings_from_api(_api_headers().get("Authorization", ""))
    except (requests.RequestException, RuntimeError, ValueError):
        pass
    try:
        from backend.booking import get_bookings as _get_bookings
        rows = _get_bookings()
    except Exception:
        return []
    if is_admin():
        return rows
    if _filter_bookings is None or _local_user is None:
        return []  # fail closed
    return _filter_bookings(_local_user(), rows, customers)


try:
    import booking_extras as bx  # type: ignore
except ImportError:  # pragma: no cover - run from the project root
    try:
        from frontend import booking_extras as bx  # type: ignore
    except ImportError:
        bx = None  # the extra booking features are simply switched off if frontend/booking_extras.py is missing


try:
    from invoice import (  # type: ignore
        DEFAULT_GST_PERCENT, bill_of, compute_bill, has_bill, inr, invoice_filename,
        invoice_html, invoice_number, invoice_pdf, suggested_labour,
    )
except ImportError:  # pragma: no cover - run from the project root
    try:
        from frontend.invoice import (  # type: ignore
            DEFAULT_GST_PERCENT, bill_of, compute_bill, has_bill, inr, invoice_filename,
            invoice_html, invoice_number, invoice_pdf, suggested_labour,
        )
    except ImportError:
        bill_of = None  # billing is switched off if frontend/invoice.py is missing


def set_booking_status(booking_id: Any, status: str, bill: Optional[Dict[str, Any]] = None) -> Any:
    """(ok, error_text). Admin only (the API enforces it). The in-process backend is used only when the API is unreachable.

    `bill` (labour_charge, parts_charge, discount, gst_percent, notes) is saved together with a "Serviced" status.
    """
    reason = ""
    payload: Dict[str, Any] = {"status": status}
    if bill and status == "Serviced":
        payload.update(bill)
    try:
        res = requests.put(
            f"{API_URL}/bookings/{booking_id}/status", json=payload, headers=_api_headers(), timeout=8,
        )
        if res.status_code == 200:
            try:
                notice = res.json().get("customer_notice")
            except ValueError:
                notice = None
            if notice:
                st.session_state["_service_notice"] = notice      # shown on the Bookings page after the rerun
            _bookings_from_api.clear()
            return True, ""
        if res.status_code == 422:
            return False, "please check the amounts - no negative numbers, and the discount can't be more than labour + parts."
        if res.status_code in (401, 403):
            return False, "only an administrator can change a booking's status - sign out, then sign in as admin."
        if res.status_code == 404:
            return False, "that booking no longer exists, or the backend doesn't have the status update yet (replace backend/main.py and booking.py)."
        return False, f"the server answered HTTP {res.status_code}."
    except requests.RequestException:
        reason = f"the API server is not running at {API_URL}"

    if not is_admin():
        return False, reason
    try:
        from backend.booking import update_booking_status
        if status == "Serviced" and bill and "bill" not in inspect.signature(update_booking_status).parameters:
            return False, (f"{reason}, and backend/booking.py is the OLD version - replace backend/booking.py, models.py, "
                           "database.py and main.py with the new ones, then restart the API.")
        if update_booking_status(int(booking_id), status, bill if status == "Serviced" else None) is None:
            return False, "that booking no longer exists."
        return True, ""
    except Exception as exc:
        return False, f"{reason}; the local fallback also failed: {exc}"


def _is_serviced(b: Dict[str, Any]) -> bool:
    return str(b.get("status", "")).strip().lower() == "serviced"


def create_booking(payload: Dict[str, Any]) -> Any:
    """(ok, error_text, saved_booking). API first; the in-process backend only when the API is unreachable."""
    reason = ""
    try:
        res = requests.post(f"{API_URL}/booking", json=payload, headers=_api_headers(), timeout=8)
        if res.status_code == 200:
            _bookings_from_api.clear()
            return True, "", (res.json().get("result") or {})
        if res.status_code == 422:
            return False, "Please check the details - name, phone, vehicle, date and time are all required.", {}
        if res.status_code in (400, 409):   # e.g. "That time slot is full at this centre"
            try:
                return False, str(res.json().get("detail") or f"the server answered HTTP {res.status_code}."), {}
            except ValueError:
                pass
        return False, f"the server answered HTTP {res.status_code}.", {}
    except requests.ConnectionError:
        reason = f"the API server is not running at {API_URL}"
    except requests.Timeout:
        return False, "the server did not answer in time. Open the bookings tab to check whether it was saved before trying again.", {}
    except requests.RequestException as exc:
        return False, f"{type(exc).__name__}: {exc}", {}

    try:
        from backend.booking import book_service
        result = book_service(
            payload["customer_name"], payload["phone"], payload["vehicle_model"], payload.get("company", ""),
            payload["booking_date"], payload["booking_time"], payload["service_type"],
            payload.get("dealer_name") or "Authorized Service Center", payload.get("center_id"),
        )
        return True, "", result
    except Exception as exc:
        return False, f"{reason}; the local fallback also failed: {exc}", {}


def _suggest_services(c: Dict[str, Any]) -> List[Any]:
    """[(service type, reason), ...] - EVERY problem found on the vehicle (AI diagnosis + component status), at most 4."""
    found: Dict[str, str] = {}
    issue = str(c.get("predicted_issue") or "").lower()
    for keywords, service in (
        (("brake",), "Brake inspection / repair"),
        (("battery",), "Battery check / replacement"),
        (("overheat", "engine", "coolant"), "Engine / cooling system check"),
        (("tire", "tyre"), "Tire service & alignment"),
    ):
        if any(k in issue for k in keywords):
            found.setdefault(service, f"AI predicted issue: {c.get('predicted_issue')}")

    comps = {x["name"]: x for x in _vehicle_components(c)}
    order = (("Brake wear", "Brake inspection / repair"), ("Battery", "Battery check / replacement"),
             ("Engine temp", "Engine / cooling system check"), ("Tire pressure", "Tire service & alignment"),
             ("Service", "General service"))
    for wanted in ("critical", "watch"):
        for name, service in order:
            comp = comps.get(name)
            if comp and comp["status"] == wanted:
                label = _STATUS_STYLE[wanted][0].lower()
                found.setdefault(service, f"{name} is at '{label}' level ({comp['value']})")
    out = list(found.items())[:4]
    return out or [("General service", "No problems detected - a routine service is a good idea")]


def _suggest_service(c: Dict[str, Any]) -> Any:
    """(service type, reason) - the most important suggestion."""
    return _suggest_services(c)[0]


def _parse_day(value: Any) -> Optional[date]:
    try:
        return datetime.strptime(str(value or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _available_slots(day: date) -> List[str]:
    """All slots, minus the ones that have already passed (or are < 1 hour away) when booking for today."""
    if day != date.today():
        return list(BOOKING_SLOTS)
    limit = datetime.now() + timedelta(hours=1)
    return [s_ for s_ in BOOKING_SLOTS if datetime.combine(day, datetime.strptime(s_, "%I:%M %p").time()) > limit]


def _booking_form(customers: List[Dict[str, Any]]) -> None:
    if is_admin():   # booking a service is the customer's own choice; the admin only sees the bookings
        st.info("Booking a service is done by the customer from their own login. Use All bookings to see every booking.")
        return
    scoped = visible_customers(customers)
    if not scoped:
        if is_admin():
            st.info("Add a customer first to book a service for their vehicle.")
        else:
            st.info(
                "We don't see a vehicle linked to your account yet. Once an admin adds or imports your vehicle "
                "using the same email you registered with, you'll be able to book a service here."
            )
        return

    options = {f"{c.get('customer_name')} · {c.get('vehicle_model')}": c for c in scoped}

    # "Book a service" buttons elsewhere pre-select the vehicle through this key.
    wanted_id = st.session_state.pop("book_customer_id", None)
    if wanted_id is not None:
        for lab, rec in options.items():
            if rec.get("id") == wanted_id:
                st.session_state["book_vehicle"] = lab
    if st.session_state.get("book_vehicle") not in options:
        st.session_state.pop("book_vehicle", None)

    if len(options) == 1:
        label = next(iter(options))
        st.caption(f"Vehicle: **{label}**")
    else:
        label = st.selectbox("Vehicle", list(options.keys()), key="book_vehicle")
    rec = options[label]
    rid = rec.get("id", label)

    suggestions = _suggest_services(rec)
    if len(suggestions) == 1:
        st.info(f"Suggested service: **{suggestions[0][0]}** - {suggestions[0][1]}.", icon="💡")
    else:
        lines = "\n".join(f"- **{svc}** - {why}" for svc, why in suggestions)
        st.info(f"We found {len(suggestions)} things to look at on this vehicle:\n{lines}", icon="💡")

    c1, c2 = st.columns(2)
    with c1:
        chosen = st.multiselect(
            "Services needed", SERVICE_TYPES, default=[svc for svc, _ in suggestions if svc in SERVICE_TYPES],
            key=f"book_services_{rid}", help="Pick every job you want done - they are all handled in ONE visit and ONE booking.",
        )
        service = " + ".join(s for s in SERVICE_TYPES if s in chosen)   # keeps the list order stable
        day = st.date_input(
            "Preferred date", value=date.today() + timedelta(days=1),
            min_value=date.today(), max_value=date.today() + timedelta(days=90), key="book_date",
        )
    with c2:
        slots = _available_slots(day)
        slot = st.selectbox("Preferred time", slots, key="book_slot") if slots else None
        if not slots:
            st.warning("No time slots left today - please pick another date.")
        raw_phone = str(rec.get("phone") or "").strip()
        phone = st.text_input(
            "Contact phone", value="" if raw_phone.upper() == "N/A" else raw_phone, key=f"book_phone_{rid}",
            help="Bookings are linked to the customer by this phone number, so keep the number from the customer record.",
        )

    if bx is not None and service:
        bx.cost_estimate_box(service, rec.get("risk_level"))

    if raw_phone and _phone_digits(phone)[-10:] != _phone_digits(raw_phone)[-10:] and not is_admin():
        st.caption("Note: this number differs from the one on your vehicle record, so the booking may not appear under 'My bookings'.")

    # ---- where to service the vehicle ----
    centers = _centers_for(rec.get("city"), rec.get("company"))
    center = None
    slot_full = False
    st.markdown("##### 📍 Service centre")
    if not centers:
        st.warning("No service centres are set up yet. An administrator can add them under Bookings → Service centres.")
    else:
        home_city = str(rec.get("city") or "").strip()
        st.caption(f"{len(centers)} service centres in {len({c.get('city') for c in centers})} cities"
                   + (f" - centres in {home_city} are listed first." if home_city else "."))
        cities = list(dict.fromkeys(str(c.get("city", "")) for c in centers))
        city_pick = st.selectbox("Filter the list by city (the map always shows every centre)", ["All cities"] + cities,
                                 key=f"book_city_{rid}")
        pool = centers if city_pick == "All cities" else [c for c in centers if str(c.get("city", "")) == city_pick]
        if bx is not None:
            sort_from = st.selectbox(
                "Sort the centres by distance from", ["My city (as listed)"] + cities, index=0, key=f"book_sort_{rid}",
                help="Pick a city to see every centre with its distance in km, nearest first.")
            if sort_from != "My city (as listed)":
                pool = bx.sorted_by_distance(pool, sort_from)
        labels = {(bx.center_label(c) if bx is not None else f"{c['name']} · {c.get('area') or c.get('city')}, {c.get('city')}"): c
                  for c in pool}
        pick = st.selectbox("Choose the centre where the vehicle will be serviced", list(labels.keys()), key=f"book_center_{rid}")
        center = labels[pick]
        info = f"**{center['name']}**  \n📍 {center.get('address') or center.get('city')}"
        if center.get("phone"):
            info += f"  \n📞 {center['phone']}"
        st.info(info)
        if center.get("rating"):
            st.caption(f"Customer rating: ★ {center['rating']:g} from {center.get('rating_count', 0)} review(s)")
        if bx is not None:
            slot_info = bx.slot_status(center.get("id"), day)
            bx.slots_caption(slot_info, day)
            if slot is not None and slot in slot_info and slot_info[slot]["left"] == 0:
                slot_full = True
                st.error(f"{slot} is full at this centre on {day.strftime('%d %b %Y')}. Please pick another time, date or centre.")
        _centres_map(centers, center.get("id"))
        if center.get("map_url"):
            st.link_button("Open this centre in OpenStreetMap", center["map_url"], icon=":material/map:")

    if st.button("Confirm booking", key="confirm_booking_btn", type="primary", icon=":material/event_available:", width="stretch"):
        if not chosen:
            st.error("Please choose at least one service.")
        elif slot is None:
            st.error("Please choose a date that still has free time slots.")
        elif len(_phone_digits(phone)) < 7:
            st.error("Please enter a valid contact phone number.")
        elif center is None:
            st.error("Please choose a service centre.")
        elif slot_full:
            st.error("That time slot is full at this centre - please pick another time, date or centre.")
        else:
            day_text = day.isoformat()
            clash = [
                b for b in fetch_bookings(customers)
                if str(b.get("booking_date", ""))[:10] == day_text
                and str(b.get("vehicle_model", "")) == str(rec.get("vehicle_model", ""))
                and str(b.get("customer_name", "")) == str(rec.get("customer_name", ""))
                and not _is_serviced(b)
            ]
            if clash:
                st.error(f"This vehicle already has a booking on {day.strftime('%d %B %Y')} ({clash[0].get('booking_time', '')}).")
            else:
                ok, error, saved = create_booking({
                    "customer_name": str(rec.get("customer_name", "")),
                    "phone": phone.strip(),
                    "vehicle_model": str(rec.get("vehicle_model", "")),
                    "company": str(rec.get("company", "")),
                    "booking_date": day_text,
                    "booking_time": slot,
                    "service_type": service,
                    "center_id": center.get("id"),
                    "dealer_name": center.get("label"),
                })
                if ok:
                    st.session_state["_booking_flash"] = (
                        f"Booked: **{', '.join(chosen)}** for {_vehicle_name(rec.get('company'), rec.get('vehicle_model'))} on "
                        f"{day.strftime('%A, %d %B %Y')} at {slot} at **{center.get('name')}**, {center.get('city')} "
                        f"(booking #{saved.get('id', '?')})."
                    )
                    st.rerun()
                else:
                    st.error(f"Could not create the booking: {error}")


def _bill_form(b: Dict[str, Any], editing: bool) -> None:
    """Admin: enter the charges, see the live total, then mark the booking Serviced (or save the edited bill)."""
    bid = b.get("id")
    first_time = not has_bill(b)
    with st.container(border=True):
        st.markdown(f"**🧾 Bill for #{bid} · {b.get('customer_name', '')}** · {b.get('service_type', '')}")
        c1, c2, c3, c4 = st.columns(4)
        labour_default = float(b.get("labour_charge") or 0) if not first_time else float(suggested_labour(b.get("service_type")))
        labour = c1.number_input("Labour (₹)", min_value=0.0, max_value=10_000_000.0, value=labour_default, step=100.0, key=f"bf_labour_{bid}")
        parts = c2.number_input("Parts (₹)", min_value=0.0, max_value=10_000_000.0, value=float(b.get("parts_charge") or 0), step=100.0, key=f"bf_parts_{bid}")
        discount = c3.number_input("Discount (₹)", min_value=0.0, max_value=10_000_000.0, value=float(b.get("discount") or 0), step=50.0, key=f"bf_disc_{bid}")
        gst_default = float(b.get("gst_percent")) if (not first_time and b.get("gst_percent") is not None) else float(DEFAULT_GST_PERCENT)
        gst = c4.number_input("GST (%)", min_value=0.0, max_value=100.0, value=gst_default, step=1.0, key=f"bf_gst_{bid}")
        notes = st.text_area("Notes on the bill (optional)", value=str(b.get("bill_notes") or ""), max_chars=500, key=f"bf_notes_{bid}", height=70)
        t = compute_bill(labour, parts, discount, gst)
        st.markdown(
            f"Subtotal **{inr(t['subtotal'])}** · GST **{inr(t['gst_amount'])}** · Total **{inr(t['total'])}**"
        )
        if discount > labour + parts:
            st.warning("The discount is more than labour + parts - lower it before saving.", icon="⚠️")
        a, c = st.columns([2, 1])
        label = "Save bill" if editing else "Mark serviced & create bill"
        if a.button(label, key=f"bf_save_{bid}", type="primary", icon=":material/receipt_long:", width="stretch",
                    disabled=discount > labour + parts):
            bill = {"labour_charge": labour, "parts_charge": parts, "discount": discount, "gst_percent": gst, "notes": notes.strip()}
            ok, error = set_booking_status(bid, "Serviced", bill)
            if ok:
                st.session_state.pop("bill_form", None)
                st.session_state["bill_view"] = bid
                st.session_state["_booking_flash"] = f"Booking #{bid} is **Serviced** - the bill is ready to print below."
                st.rerun()
            else:
                st.error(f"Could not save the bill: {error}")
        if c.button("Cancel", key=f"bf_cancel_{bid}", width="stretch"):
            st.session_state.pop("bill_form", None)
            st.rerun()


def _show_html(markup: str, height: int) -> None:
    """Render the (fully escaped) invoice page in an iframe. Print works from inside it."""
    if hasattr(st, "iframe"):
        st.iframe(markup, height=height)
    else:  # older Streamlit
        import streamlit.components.v1 as components
        components.html(markup, height=height, scrolling=True)


def _bill_panel(rows: List[Dict[str, Any]]) -> None:
    """The bill the user asked to see (admins: any booking; customers: only their own - `rows` is already filtered)."""
    bid = st.session_state.get("bill_view")
    if bid is None:
        return
    b = next((r for r in rows if str(r.get("id")) == str(bid)), None)
    if b is None or not has_bill(b):
        st.session_state.pop("bill_view", None)
        return
    with st.container(border=True):
        h, x = st.columns([5, 1], vertical_alignment="center")
        h.markdown(f"#### 🧾 Bill {invoice_number(b)} · total {inr(bill_of(b)['total'])}")
        if x.button("Close", key="bill_close", width="stretch"):
            st.session_state.pop("bill_view", None)
            st.rerun()
        _show_html(invoice_html(b), height=760)
        pdf = invoice_pdf(b)
        if pdf:
            st.download_button("Download PDF", data=pdf, file_name=invoice_filename(b), mime="application/pdf",
                               icon=":material/download:", key=f"bill_pdf_{bid}")
        st.caption("Press **Print bill** on the invoice above, then choose your printer (or 'Save as PDF').")


def _bookings_page(rows: List[Dict[str, Any]], order: str, page: int, per_page: int) -> Any:
    """One page of the bookings table: (rows of that page, index of the first one, page number, number of pages).
    order: "Booking number" (#1, #2 ...), "Newest first" or "Oldest first" (by booking date)."""
    def day_key(b: Dict[str, Any]) -> Any:
        return ((_parse_day(b.get("booking_date")) or date.min).toordinal(), int(b.get("id") or 0))

    if order == "Newest first":
        ordered = sorted(rows, key=day_key, reverse=True)
    elif order == "Oldest first":
        ordered = sorted(rows, key=day_key)
    else:
        ordered = sorted(rows, key=lambda b: int(b.get("id") or 0))
    per_page = max(1, int(per_page))
    pages = max(1, (len(ordered) + per_page - 1) // per_page)
    page = min(max(int(page), 1), pages)
    first = (page - 1) * per_page
    return ordered[first:first + per_page], first, page, pages


def _call_tool(args: List[str], script: str = "seed_service_history.py") -> Optional[Tuple[int, str]]:
    """Run tools/<script> inside the app, on the SAME database the dashboard and the API use. (exit code, printed text) or None."""
    import contextlib
    import importlib.util
    import io

    path = Path(__file__).resolve().parents[1] / "tools" / script
    if not path.exists():
        st.error(f"tools/{script} is missing - copy it into the project's tools folder.")
        return None
    root = str(path.parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    buffer = io.StringIO()
    try:
        spec = importlib.util.spec_from_file_location("autointel_tool_" + path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with contextlib.redirect_stdout(buffer):
            code = module.main(args)
    except Exception as exc:  # never crash the page
        st.error(f"Could not run tools/{script}: {exc}")
        return None
    _bookings_from_api.clear()
    return code, buffer.getvalue().strip()


def _run_history_tool(args: List[str], script: str = "seed_service_history.py") -> None:
    """Button handler: run the tool, remember what it printed, redraw."""
    out = _call_tool(args, script)
    if out is None:
        return
    st.session_state["_feedback_msg" if script == "seed_feedback.py" else "_history_msg"] = out
    st.rerun()


def _history_panel() -> None:
    """Admin: add / remove the past service history (other customers, every service centre, with bills)."""
    with st.expander("Service history and waiting cars - other vehicles, with bills", expanded=False):
        flash = st.session_state.pop("_history_msg", None)
        if flash:
            (st.success if flash[0] == 0 else st.warning)(flash[1] or "Done.")
        st.caption(
            "Adds past, already-serviced bookings for every service centre, with other customers' names and a full "
            "bill each. They can be removed again with the button on the right. Real bookings are never touched."
        )
        c1, c2, c3, c4 = st.columns([1.1, 1.3, 1.2, 1.4], vertical_alignment="bottom")
        per = int(c1.number_input("Per centre", min_value=1, max_value=50, value=8, step=1, key="hist_per_centre"))
        redo = c2.checkbox("Replace existing", key="hist_replace", help="Delete the earlier history first")
        if c3.button("Add history", key="hist_add", type="primary", width="stretch"):
            _run_history_tool(["--per-centre", str(per)] + (["--reset"] if redo else []))
        if c4.button("Remove history", key="hist_remove", width="stretch"):
            _run_history_tool(["--remove"])
        st.markdown("**Cars waiting for service** - bookings that are not serviced yet (some are already overdue)")
        w1, w2, w3, w4 = st.columns([1.1, 1.3, 1.2, 1.4], vertical_alignment="bottom")
        waiting = int(w1.number_input("How many", min_value=1, max_value=1000, value=200, step=10, key="pend_count"))
        redo_w = w2.checkbox("Replace existing", key="pend_replace", help="Delete the earlier waiting cars first")
        if w3.button("Add waiting cars", key="pend_add", type="primary", width="stretch"):
            _run_history_tool(["--pending", str(waiting)] + (["--reset"] if redo_w else []))
        if w4.button("Remove waiting cars", key="pend_remove", width="stretch"):
            _run_history_tool(["--remove-pending"])
        st.caption("They appear under **Mark services as done** below: click **Serviced** to enter a bill and finish one.")


def _booking_list(customers: List[Dict[str, Any]]) -> None:
    e = html.escape
    admin = is_admin()
    rows = fetch_bookings(customers)
    today = date.today()

    def is_overdue(b: Dict[str, Any]) -> bool:
        d = _parse_day(b.get("booking_date"))
        return (not _is_serviced(b)) and d is not None and d < today

    if admin:
        f1, f1b, f2 = st.columns([3, 2, 1])
        query = f1.text_input("Filter by customer, vehicle or service", key="booking_search").strip().lower()
        centre_names = sorted({str(b.get("center_name") or b.get("dealer_name") or "") for b in rows} - {""})
        centre_filter = f1b.selectbox("Service centre", ["All centres"] + centre_names, key="booking_center_filter")
        only_pending = f2.checkbox("Pending only", key="booking_pending_only")
        if centre_filter != "All centres":
            rows = [b for b in rows if str(b.get("center_name") or b.get("dealer_name") or "") == centre_filter]
        if query:
            rows = [b for b in rows if query in " ".join(
                str(b.get(k, "")) for k in ("customer_name", "vehicle_model", "company", "service_type", "center_name", "center_city")).lower()]
        if only_pending:
            rows = [b for b in rows if not _is_serviced(b)]

    pending = [b for b in rows if not _is_serviced(b)]
    serviced = [b for b in rows if _is_serviced(b)]
    upcoming = [b for b in pending if (_parse_day(b.get("booking_date")) or date.min) >= today]

    k1, k2, k3 = st.columns(3)
    for col, (label, value) in zip(
        (k1, k2, k3), (("Total bookings", len(rows)), ("Pending", len(pending)), ("Serviced", len(serviced)))
    ):
        col.markdown(f'<div class="p-kpi"><div class="p-kpi-label">{label}</div><div class="p-kpi-value">{value}</div></div>', unsafe_allow_html=True)
    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)

    if admin:
        _history_panel()

    if not rows:
        st.info("No bookings yet - use the 'Book a service' tab to create one." if not admin else "No bookings yet - customers book from their own login.")
        return

    billing = bill_of is not None   # admins create/edit bills; a customer can only view their own
    if billing:
        _bill_panel(rows)

    if upcoming:
        nxt = min(upcoming, key=lambda b: (_parse_day(b.get("booking_date")), str(b.get("booking_time", ""))))
        d = _parse_day(nxt.get("booking_date"))
        st.markdown(
            _html(
                f"""
            <div class="b-next"><div class="b-ico">📅</div><div>
                <div class="b-big">Next appointment: {e(d.strftime('%A, %d %B %Y'))} at {e(str(nxt.get('booking_time', '')))}</div>
                <div class="b-small">{e(str(nxt.get('service_type', '')))} · {e(_vehicle_name(nxt.get('company'), nxt.get('vehicle_model')))} · {e(str(nxt.get('center_name') or nxt.get('dealer_name') or ''))}{(' · ' + e(str(nxt.get('center_city')))) if nxt.get('center_city') else ''}</div>
            </div></div>
            """
            ),
            unsafe_allow_html=True,
        )

    def sort_key(b: Dict[str, Any]) -> Any:
        d = _parse_day(b.get("booking_date"))
        ordinal = d.toordinal() if d else 0
        if _is_serviced(b):
            return (1, 0, -ordinal)               # finished work last, newest first
        if d is None:
            return (0, 2, 0)
        return (0, 0 if d < today else 1, ordinal)  # overdue first (oldest first), then upcoming

    # numbered order: #1, #2, #3 ... (status is shown by the coloured pill, not by the row position)
    # Paged, so a long history (older services of other vehicles) is never cut off. Default: numbered order.
    order, per_page = "Booking number", 50
    sig = (len(rows), str(st.session_state.get("booking_search", "")), str(st.session_state.get("booking_center_filter", "")),
           bool(st.session_state.get("booking_pending_only", False)))
    if len(rows) > 25:
        o1, o2, o3 = st.columns([2, 1.4, 1.4])
        order = o1.selectbox("Order", ["Booking number", "Newest first", "Oldest first"], key="booking_order")
        per_page = int(o2.selectbox("Rows per page", [25, 50, 100, 200], index=1, key="booking_page_size"))
        sig += (order, per_page)
    pages = max(1, (len(rows) + per_page - 1) // per_page)
    if st.session_state.get("booking_sig") != sig:      # a new filter / order -> back to page 1
        st.session_state["booking_sig"] = sig
        st.session_state["booking_page"] = 1
    page = min(max(int(st.session_state.get("booking_page", 1)), 1), pages)
    st.session_state["booking_page"] = page             # set BEFORE the widget (a stale page > pages would raise)
    if len(rows) > 25:
        page = int(o3.number_input("Page", min_value=1, max_value=pages, step=1, key="booking_page"))

    shown, first, page, pages = _bookings_page(rows, order, page, per_page)
    body = []
    for b in shown:
        d = _parse_day(b.get("booking_date"))
        if _is_serviced(b):
            pill = '<span class="r-pill" style="background:#22C55E26;color:#22C55E !important;">Serviced</span>'
            note = "Completed"
        else:
            pill = '<span class="r-pill" style="background:#F59E0B26;color:#F59E0B !important;">Pending</span>'
            note = "Overdue - not serviced yet" if is_overdue(b) else "Upcoming"
        when = f"{d.strftime('%d %b %Y')}<br><small>{e(str(b.get('booking_time', '')))}</small>" if d else e(str(b.get("booking_date", "")))
        who = f"<td>{e(str(b.get('customer_name', '')))}</td>" if admin else ""
        amount = inr(bill_of(b)["total"]) if (billing and _is_serviced(b) and has_bill(b)) else "-"
        body.append(
            f"<tr><td>#{b.get('id', '')}</td><td>{when}</td>{who}"
            f"<td>{e(_vehicle_name(b.get('company'), b.get('vehicle_model')))}</td>"
            f"<td>{e(str(b.get('service_type', '')))}</td><td>{_center_cell(b)}</td>"
            f"<td>{pill}<br><small>{note}</small></td><td><b>{amount}</b></td></tr>"
        )
    head = "<tr><th>ID</th><th>Date &amp; time</th>" + ("<th>Customer</th>" if admin else "") + \
           "<th>Vehicle</th><th>Service</th><th>Service centre</th><th>Status</th><th>Bill</th></tr>"
    st.markdown(f'<div class="b-wrap"><table class="b-table">{head}{"".join(body)}</table></div>', unsafe_allow_html=True)
    if len(rows) > len(shown):
        st.caption(f"Showing {first + 1}-{first + len(shown)} of {len(rows)} bookings (page {page} of {pages}) - "
                   "use the page box, the order, or the filters above to see the others.")

    if not admin:
        if billing:
            mine = [b for b in serviced if has_bill(b)]
            if mine:
                st.markdown("#### 🧾 Your bills")
                for b in sorted(mine, key=sort_key)[:20]:
                    info, btn = st.columns([5, 1.4], vertical_alignment="center")
                    info.markdown(
                        f"**{invoice_number(b)}** · {_vehicle_name(b.get('company'), b.get('vehicle_model'))} · "
                        f"{b.get('service_type', '')} · **{inr(bill_of(b)['total'])}**"
                    )
                    if btn.button("View bill", key=f"viewbill_{b.get('id')}", icon=":material/receipt_long:", width="stretch"):
                        st.session_state["bill_view"] = b.get("id")
                        st.rerun()
        return

    # ---- admin: close the loop once the vehicle has actually been serviced ----
    st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)
    st.markdown("#### 🔧 Mark services as done")
    todo_limit = 30
    if len(pending) > 30:
        todo_limit = int(st.selectbox("Show up to", [30, 60, 100, 200], key="todo_limit",
                                      help=f"{len(pending)} bookings are waiting; the oldest overdue ones come first"))
    to_do = sorted(pending, key=sort_key)[:todo_limit]
    if len(pending) > len(to_do):
        st.caption(f"Showing {len(to_do)} of {len(pending)} waiting bookings - raise \"Show up to\", or use the filters above.")
    if not to_do:
        st.success("Nothing pending - every booking has been serviced.", icon="✅")
    for b in to_do:
        info, btn = st.columns([5, 1.4], vertical_alignment="center")
        d = _parse_day(b.get("booking_date"))
        when = f"{d.strftime('%d %b %Y')} {b.get('booking_time', '')}" if d else str(b.get("booking_date", ""))
        flag = " · ⚠️ overdue" if is_overdue(b) else ""
        info.markdown(
            f"**#{b.get('id')} · {b.get('customer_name', '')}** · "
            f"{_vehicle_name(b.get('company'), b.get('vehicle_model'))} · {b.get('service_type', '')} · {when}{flag}"
        )
        if btn.button("Serviced", key=f"serviced_{b.get('id')}", icon=":material/check_circle:", width="stretch"):
            if billing:
                st.session_state["bill_form"] = b.get("id")  # ask for the charges first
                st.rerun()
            ok, error = set_booking_status(b.get("id"), "Serviced")
            if ok:
                st.session_state["_booking_flash"] = (
                    f"Booking #{b.get('id')} for {b.get('customer_name', '')} is marked **Serviced**."
                )
                st.rerun()
            else:
                st.error(f"Could not update the booking: {error}")
        if billing and str(st.session_state.get("bill_form")) == str(b.get("id")):
            _bill_form(b, editing=False)

    if serviced:
        open_form = billing and any(str(st.session_state.get("bill_form")) == str(x.get("id")) for x in serviced)
        with st.expander(f"Serviced ({len(serviced)}) - bills & undo", expanded=open_form):
            if len(serviced) > 15:
                st.caption(f"Showing the newest 15 of {len(serviced)} serviced bookings - filter by customer or "
                           "service centre above to find an older one.")
            for b in sorted(serviced, key=sort_key)[:15]:
                info, bill_btn, edit_btn, btn = st.columns([4, 1.4, 1.2, 1.1], vertical_alignment="center")
                total = f" · **{inr(bill_of(b)['total'])}**" if billing and has_bill(b) else ""
                info.markdown(
                    f"#{b.get('id')} · {b.get('customer_name', '')} · "
                    f"{_vehicle_name(b.get('company'), b.get('vehicle_model'))} · {b.get('service_type', '')}{total}"
                )
                if billing:
                    if has_bill(b):
                        if bill_btn.button("View bill", key=f"viewbill_{b.get('id')}", icon=":material/print:", width="stretch"):
                            st.session_state["bill_view"] = b.get("id")
                            st.rerun()
                        if edit_btn.button("Edit", key=f"editbill_{b.get('id')}", width="stretch"):
                            st.session_state["bill_form"] = b.get("id")
                            st.rerun()
                    elif bill_btn.button("Create bill", key=f"newbill_{b.get('id')}", icon=":material/receipt_long:", width="stretch"):
                        st.session_state["bill_form"] = b.get("id")
                        st.rerun()
                if btn.button("Undo", key=f"unserviced_{b.get('id')}", width="stretch"):
                    ok, error = set_booking_status(b.get("id"), "Booked")
                    if ok:
                        st.session_state["_booking_flash"] = f"Booking #{b.get('id')} is pending again."
                        st.rerun()
                    else:
                        st.error(f"Could not update the booking: {error}")
                if billing and str(st.session_state.get("bill_form")) == str(b.get("id")):
                    _bill_form(b, editing=has_bill(b))


def _centres_map(centers: List[Dict[str, Any]], selected_id: Any = None) -> None:
    """One map with every service centre as a point; the chosen one is large and red."""
    rows = []
    for c in centers:
        try:
            lat, lon = float(c.get("latitude")), float(c.get("longitude"))
        except (TypeError, ValueError):
            continue
        chosen = selected_id is not None and c.get("id") == selected_id
        rows.append({"lat": lat, "lon": lon,
                     "color": "#e5231b" if chosen else "#1f6feb",
                     "size": 14000 if chosen else 6000})
    if rows:
        st.map(pd.DataFrame(rows), latitude="lat", longitude="lon", color="color", size="size", zoom=4)
        st.caption("Red = the centre you picked; blue = all other centres." if selected_id is not None
                   else f"All {len(rows)} service centres.")


def _geocode(query: str) -> Optional[Tuple[float, float]]:
    """Best-effort address -> (lat, lon) through OpenStreetMap Nominatim; None when offline / not found."""
    try:
        res = requests.get("https://nominatim.openstreetmap.org/search",
                           params={"q": query, "format": "json", "limit": 1, "countrycodes": "in"},
                           headers={"User-Agent": "AutoIntelAI-dashboard"}, timeout=6)
        data = res.json() if res.status_code == 200 else []
        if data:
            return float(data[0]["lat"]), float(data[0]["lon"])
    except Exception:
        pass
    return None


def _find_location(prefix: str, parts: List[str]) -> None:
    """Button callback: fill <prefix>_lat / <prefix>_lon from the address fields (runs before the widgets redraw)."""
    query = ", ".join(str(st.session_state.get(k, "")).strip() for k in parts if str(st.session_state.get(k, "")).strip())
    found = _geocode(query) if query else None
    if found:
        st.session_state[f"{prefix}_lat"], st.session_state[f"{prefix}_lon"] = found
        st.session_state[f"{prefix}_geo_msg"] = ("ok", f"Found: {found[0]:.5f}, {found[1]:.5f}. Check the map, then save.")
    else:
        st.session_state[f"{prefix}_geo_msg"] = ("err", "Could not find that place (or no internet). Type the latitude and longitude by hand.")


def _point_preview(prefix: str) -> None:
    msg = st.session_state.pop(f"{prefix}_geo_msg", None)
    if msg:
        (st.success if msg[0] == "ok" else st.warning)(msg[1])
    lat, lon = st.session_state.get(f"{prefix}_lat", 0.0), st.session_state.get(f"{prefix}_lon", 0.0)
    if lat or lon:
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            st.map(pd.DataFrame([{"lat": lat, "lon": lon}]), latitude="lat", longitude="lon", zoom=10)
        else:
            st.error("Latitude must be -90..90 and longitude -180..180.")


def _centers_admin() -> None:
    """Admin: where are vehicles being booked, and add / switch off service centres."""
    rows: List[Dict[str, Any]] = []
    try:
        res = requests.get(f"{API_URL}/service-centers/summary", headers=_api_headers(), timeout=4)
        if res.status_code == 200:
            rows = res.json()
    except requests.RequestException:
        pass
    if not rows:
        try:
            from backend.service_centers import bookings_per_center
            rows = bookings_per_center()
        except Exception:
            rows = []
    st.markdown("#### \U0001f4cd Bookings per service centre")
    _centres_map(_service_centers_now() or [])
    if rows:
        df = pd.DataFrame([{"Centre": r["name"], "City": r["city"], "Area": r.get("area", ""), "Bookings": r["bookings"],
                            "Pending": r["pending"], "Active": "Yes" if r["active"] else "No"} for r in rows])
        st.dataframe(df, hide_index=True, width="stretch")
    else:
        st.info("No service centres yet.")

    def _save(payload: Dict[str, Any], cid: Any = None) -> bool:
        try:
            url = f"{API_URL}/service-centers" + (f"/{cid}" if cid else "")
            res = (requests.put if cid else requests.post)(url, json=payload, headers=_api_headers(), timeout=6)
            if res.status_code == 200:
                _service_centers_cached.clear()
                return True
            st.error(f"The server answered HTTP {res.status_code}: {res.text[:160]}")
        except requests.RequestException as exc:
            st.error(f"Could not reach the API: {exc}")
        return False

    with st.expander("Add a service centre"):
        a, b = st.columns(2)
        name = a.text_input("Centre name", key="sc_name")
        city = b.text_input("City", key="sc_city")
        c, d = st.columns(2)
        area = c.text_input("Area / locality", key="sc_area")
        phone = d.text_input("Phone", key="sc_phone")
        address = st.text_input("Address (optional)", key="sc_addr")
        brands = st.text_input("Brands serviced (comma separated; empty = all)", key="sc_brands")
        st.button("Find location from the address", key="sc_geo", icon=":material/my_location:",
                  on_click=_find_location, args=("sc", ["sc_name", "sc_addr", "sc_area", "sc_city"]))
        st.session_state.setdefault("sc_lat", 0.0)
        st.session_state.setdefault("sc_lon", 0.0)
        e1, e2 = st.columns(2)
        lat = e1.number_input("Latitude (shows the centre on the map)", format="%.5f", key="sc_lat")
        lon = e2.number_input("Longitude", format="%.5f", key="sc_lon")
        _point_preview("sc")
        if st.button("Add centre", key="sc_add", type="primary"):
            if not name.strip() or not city.strip():
                st.error("Please enter the centre name and the city.")
            else:
                payload = {"name": name.strip(), "city": city.strip(), "area": area.strip(), "address": address.strip(),
                           "phone": phone.strip(), "brands": brands.strip()}
                if lat or lon:
                    payload.update({"latitude": lat, "longitude": lon})
                if _save(payload):
                    st.success(f"Added {name.strip()} ({city.strip()}).")
    full = {c.get("id"): c for c in (_service_centers_now() or [])}
    if rows:
        with st.expander("Edit a centre - address and map location"):
            labels_e = {f"{r['name']} \u00b7 {r['city']}": r for r in rows}
            pick_e = st.selectbox("Centre", list(labels_e.keys()), key="sce_pick")
            cid = labels_e[pick_e]["center_id"]
            cur_c = full.get(cid, {})
            k = f"sce{cid}"
            for fld, val in (("name", cur_c.get("name", "")), ("city", cur_c.get("city", "")), ("area", cur_c.get("area", "")),
                             ("addr", cur_c.get("address", "")), ("phone", cur_c.get("phone", "")),
                             ("lat", float(cur_c.get("latitude") or 0.0)), ("lon", float(cur_c.get("longitude") or 0.0))):
                st.session_state.setdefault(f"{k}_{fld}", val)
            g1, g2 = st.columns(2)
            g1.text_input("Centre name", key=f"{k}_name")
            g2.text_input("City", key=f"{k}_city")
            g3, g4 = st.columns(2)
            g3.text_input("Area / locality", key=f"{k}_area")
            g4.text_input("Phone", key=f"{k}_phone")
            st.text_input("Address", key=f"{k}_addr")
            st.button("Find location from the address", key=f"{k}_geo", icon=":material/my_location:", on_click=_find_location,
                      args=(k, [f"{k}_name", f"{k}_addr", f"{k}_area", f"{k}_city"]))
            h1, h2 = st.columns(2)
            h1.number_input("Latitude", format="%.5f", key=f"{k}_lat")
            h2.number_input("Longitude", format="%.5f", key=f"{k}_lon")
            _point_preview(k)
            if st.button("Save centre details", key=f"{k}_save", type="primary"):
                ss = st.session_state
                if not str(ss[f"{k}_name"]).strip() or not str(ss[f"{k}_city"]).strip():
                    st.error("The centre name and the city cannot be empty.")
                elif not (-90 <= ss[f"{k}_lat"] <= 90 and -180 <= ss[f"{k}_lon"] <= 180):
                    st.error("Latitude must be -90..90 and longitude -180..180.")
                else:
                    payload = {"name": ss[f"{k}_name"].strip(), "city": ss[f"{k}_city"].strip(), "area": ss[f"{k}_area"].strip(),
                               "address": ss[f"{k}_addr"].strip(), "phone": ss[f"{k}_phone"].strip()}
                    if ss[f"{k}_lat"] or ss[f"{k}_lon"]:
                        payload.update({"latitude": ss[f"{k}_lat"], "longitude": ss[f"{k}_lon"]})
                    if _save(payload, cid):
                        st.success("Centre saved.")
        with st.expander("Switch a centre on or off / set its capacity"):
            labels = {f"{r['name']} \u00b7 {r['city']}": r for r in rows}
            pick = st.selectbox("Centre", list(labels.keys()), key="sc_pick")
            cur = labels[pick]
            active = st.checkbox("Customers can choose this centre", value=cur["active"], key=f"sc_active_{cur['center_id']}")
            capacity = st.number_input(
                "Vehicles this centre can take in ONE time slot", min_value=1, max_value=50, value=int(cur.get("capacity") or 3),
                step=1, key=f"sc_cap_{cur['center_id']}", help="When a slot reaches this number, customers can no longer book it.")
            if st.button("Save", key="sc_save"):
                if _save({"active": active, "capacity": int(capacity)}, cur["center_id"]):
                    st.success("Saved.")
                    st.rerun()
    if bx is not None:
        bx.import_panel()
        bx.managers_panel(_service_centers_now() or [])


def page_centre_manager() -> None:
    """The workshop manager's page: only the bookings of their own service centre, with the same bill form as the admin."""
    st.subheader("Service centre")
    flash = st.session_state.pop("_booking_flash", None)
    if flash:
        st.success(flash, icon="\u2705")
    ok, me = bx.api_get("/centre/me") if bx is not None else (False, "")
    if not ok:
        st.error(f"Your service centre could not be loaded: {me}")
        return
    centre = me["center"]
    st.markdown(f"#### \U0001f4cd {centre['name']}")
    st.caption(f"{centre.get('address') or centre.get('city')} \u00b7 capacity {centre.get('capacity', 3)} vehicle(s) per time slot")
    rows = fetch_bookings([])
    today = date.today()
    pending = [b for b in rows if not _is_serviced(b)]
    serviced = [b for b in rows if _is_serviced(b)]
    k1, k2, k3 = st.columns(3)
    for col, (label, value) in zip((k1, k2, k3), (("Bookings", len(rows)), ("Pending", len(pending)), ("Serviced", len(serviced)))):
        col.markdown(f'<div class="p-kpi"><div class="p-kpi-label">{label}</div><div class="p-kpi-value">{value}</div></div>', unsafe_allow_html=True)
    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
    billing = bill_of is not None
    if billing:
        _bill_panel(rows)

    def day_of(b: Dict[str, Any]) -> Any:
        return _parse_day(b.get("booking_date")) or date.max

    soon = [b for b in pending if today <= day_of(b) <= today + timedelta(days=1)]
    if soon:
        st.info("**Today & tomorrow:** " + " \u00b7 ".join(
            f"#{b['id']} {b.get('customer_name', '')} ({b.get('vehicle_model', '')}) {b.get('booking_date', '')} {b.get('booking_time', '')}"
            for b in soon[:8]), icon="\u23f0")

    st.markdown("#### \U0001f527 Vehicles to service")
    if not pending:
        st.success("Nothing pending - every booking at this centre has been serviced.", icon="\u2705")
    for b in sorted(pending, key=lambda x: (day_of(x), str(x.get("booking_time", ""))))[:40]:
        info, btn = st.columns([5, 1.4], vertical_alignment="center")
        flag = " \u00b7 \u26a0\ufe0f overdue" if day_of(b) < today else ""
        info.markdown(f"**#{b.get('id')} \u00b7 {b.get('customer_name', '')}** \u00b7 {_vehicle_name(b.get('company'), b.get('vehicle_model'))} \u00b7 "
                      f"{b.get('service_type', '')} \u00b7 {b.get('booking_date', '')} {b.get('booking_time', '')}{flag}")
        if btn.button("Serviced", key=f"mgr_serviced_{b.get('id')}", icon=":material/check_circle:", width="stretch"):
            if billing:
                st.session_state["bill_form"] = b.get("id")
                st.rerun()
            done, error = set_booking_status(b.get("id"), "Serviced")
            if done:
                st.session_state["_booking_flash"] = f"Booking #{b.get('id')} is marked **Serviced**."
                st.rerun()
            else:
                st.error(f"Could not update the booking: {error}")
        if billing and str(st.session_state.get("bill_form")) == str(b.get("id")):
            _bill_form(b, editing=False)

    if serviced:
        with st.expander(f"Serviced ({len(serviced)}) - bills", expanded=False):
            for b in sorted(serviced, key=lambda x: -int(x.get("id") or 0))[:20]:
                info, bill_btn = st.columns([5, 1.4], vertical_alignment="center")
                total = f" \u00b7 **{inr(bill_of(b)['total'])}**" if billing and has_bill(b) else ""
                info.markdown(f"#{b.get('id')} \u00b7 {b.get('customer_name', '')} \u00b7 {b.get('service_type', '')}{total}")
                if billing and has_bill(b) and bill_btn.button("View bill", key=f"mgr_viewbill_{b.get('id')}", width="stretch"):
                    st.session_state["bill_view"] = b.get("id")
                    st.rerun()


def page_bookings(customers: List[Dict[str, Any]]) -> None:
    st.subheader(tr("nav_bookings"))
    flash = st.session_state.pop("_booking_flash", None)
    if flash:
        st.success(flash, icon="\u2705")
    notice = st.session_state.pop("_service_notice", None)
    if notice and is_admin():
        sent = [e["to"] for e in notice.get("emails", []) if e.get("sent")]
        how = ["in-app notice saved"] if notice.get("notified") else []
        if sent:
            how.append("e-mailed " + ", ".join(sent))
        st.success("Customer informed: " + ("; ".join(how) if how else "no automatic message could be delivered") + ".", icon="\U0001f514")
        if notice.get("whatsapp"):
            st.link_button("Also send on WhatsApp", notice["whatsapp"], icon=":material/chat:")
    if bx is not None:
        try:
            bx.reminders_panel(is_admin())
            bx.suggestions_panel(is_admin())
        except Exception as exc:  # the extras must never take the page down
            st.caption(f"(Reminders are unavailable right now: {type(exc).__name__})")
    admin_view = is_admin()
    names = [] if admin_view else ["\U0001f4c5 Book a service"]      # booking is the customer's choice, not the admin's
    names.append("\U0001f4cb All bookings" if admin_view else "\U0001f4cb My bookings")
    if bx is not None:
        names.append("\U0001f558 Vehicle history")
    if admin_view:
        names.append("\U0001f4cd Service centres")
    # Only the chosen section is drawn. Streamlit tabs run the code of EVERY tab on every click (history, map, centres...),
    # which is what made this page slow.
    if st.session_state.get("bookings_section") not in names:
        st.session_state["bookings_section"] = names[0]
    section = st.radio("Section", names, horizontal=True, key="bookings_section", label_visibility="collapsed")
    if section == names[0] and not admin_view:
        _booking_form(customers)
    elif section == names[1 if not admin_view else 0]:
        if bx is not None and admin_view:
            try:
                bx.export_panel({str(c.get("name")): c.get("id") for c in _service_centers_now()})
            except Exception as exc:
                st.caption(f"(Export is unavailable right now: {type(exc).__name__})")
        if bx is not None and not admin_view:
            try:
                bx.calendar_panel()
            except Exception as exc:
                st.caption(f"(Calendar export is unavailable right now: {type(exc).__name__})")
        _booking_list(customers)
    elif section.endswith("Vehicle history") and bx is not None:
        bx.history_tab(visible_customers(customers))
    elif admin_view and section.endswith("Service centres"):
        _centers_admin()


_STATUS_STYLE = {
    "good": ("Good", "#22C55E"),
    "watch": ("Watch", "#F59E0B"),
    "critical": ("Critical", "#EF4444"),
    "nodata": ("No data", "#94A3B8"),
    "info": ("Info", "#64748B"),
}


def _num(v: Any) -> Optional[float]:
    try:
        if v is None or str(v).strip() == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _clamp(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


def _health_score(battery: Optional[float], brake: Optional[float]) -> int:
    """Same formula as the Profile page (60% battery, 40% brake condition), so both pages agree."""
    b = _clamp(battery or 0.0)
    w = _clamp(brake or 0.0)
    return int(round(_clamp(b * 0.6 + (100.0 - w) * 0.4)))


def _vehicle_components(c: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Turn the raw readings of one vehicle into status tiles + advice."""
    out: List[Dict[str, Any]] = []

    def add(name: str, icon: str, value: str, status: str, pct: Optional[float] = None, advice: str = "") -> None:
        out.append({"name": name, "icon": icon, "value": value, "status": status, "pct": pct, "advice": advice})

    b = _num(c.get("battery_health"))
    if b is None:
        add("Battery", "🔋", "N/A", "nodata")
    else:
        st_ = "good" if b >= 75 else "watch" if b >= 50 else "critical"
        advice = {"good": "", "watch": "Have the battery load-tested at the next visit.",
                  "critical": "Battery is weak - test and replace it soon to avoid a breakdown."}[st_]
        add("Battery", "🔋", f"{b:.0f}%", st_, _clamp(b), advice)

    w = _num(c.get("brake_wear"))
    if w is None:
        add("Brakes", "🛑", "N/A", "nodata")
    else:
        st_ = "good" if w <= 40 else "watch" if w <= 70 else "critical"
        advice = {"good": "", "watch": "Brake pads are wearing - inspect them within the next month.",
                  "critical": "Brake wear is high - book a brake service immediately."}[st_]
        add("Brake wear", "🛑", f"{w:.0f}%", st_, _clamp(100.0 - w), advice)

    t = _num(c.get("engine_temperature"))
    if t is None:
        add("Engine temp", "🌡️", "N/A", "nodata")
    else:
        st_ = "good" if t <= 100 else "watch" if t <= 110 else "critical"
        advice = {"good": "", "watch": "Engine runs warm - check coolant level and the cooling system.",
                  "critical": "Engine temperature is too high - stop driving hard and get the cooling system checked."}[st_]
        add("Engine temp", "🌡️", f"{t:.0f}°C", st_, None, advice)

    p = _num(c.get("tire_pressure"))
    if p is None:
        add("Tire pressure", "🛞", "N/A", "nodata")
    else:
        st_ = "good" if 30 <= p <= 36 else "watch" if 26 <= p <= 40 else "critical"
        advice = "" if st_ == "good" else "Set tire pressure to the manufacturer's recommended value (see the door-jamb label)."
        add("Tire pressure", "🛞", f"{p:.0f} PSI", st_, None, advice)

    hist = str(c.get("service_history") or "N/A")
    hl = hist.lower()
    if "regular" in hl:
        add("Service", "🔧", hist, "good")
    elif "need" in hl:
        add("Service", "🔧", hist, "critical", None, "A service is due - book an appointment.")
    elif "no history" in hl:
        add("Service", "🔧", hist, "watch", None, "No service record found - schedule a full inspection.")
    else:
        add("Service", "🔧", hist, "nodata")

    m = _num(c.get("mileage"))
    age = _num(c.get("vehicle_age"))
    mtxt = f"{m:,.0f} km" if m is not None else "N/A"
    out.append({"name": "Mileage", "icon": "🛣️", "value": mtxt, "status": "info", "pct": None, "advice": "",
                "extra": f"{age:.0f} yrs old" if age is not None else ""})
    return out


def _build_review(c: Dict[str, Any], comps: List[Dict[str, Any]], health: int) -> Dict[str, Any]:
    """Plain-language review of the vehicle + the list of next steps."""
    name = _vehicle_name(c.get('company'), c.get('vehicle_model')) or "This vehicle"
    risk = str(c.get("risk_level", "Low")).strip().title()
    if risk == "High" or health < 45:
        verdict, color = "Needs attention", "#EF4444"
        phrase = "needs attention soon"
    elif health < 75 or risk == "Medium":
        verdict, color = "Fair", "#F59E0B"
        phrase = "is in fair condition and needs some attention"
    else:
        verdict, color = "Good", "#22C55E"
        phrase = "is in good overall condition"

    graded = [x for x in comps if x["status"] in ("good", "watch", "critical")]
    crit = [x["name"].lower() for x in graded if x["status"] == "critical"]
    watch = [x["name"].lower() for x in graded if x["status"] == "watch"]
    good = [x["name"].lower() for x in graded if x["status"] == "good"]

    text = f"{name} {phrase} (health score {health}%, {risk} risk). "
    if crit:
        text += f"Needs urgent attention: {', '.join(crit)}. "
    if watch:
        text += f"Worth monitoring: {', '.join(watch)}. "
    if good:
        text += f"Performing well: {', '.join(good)}."

    steps: List[str] = []
    ai_action = str(c.get("recommended_action") or "").strip()
    if ai_action and ai_action.upper() != "N/A":
        steps.append(f"AI recommendation: {ai_action}")
    steps += [x["advice"] for x in comps if x["advice"] and x["status"] == "critical"]
    steps += [x["advice"] for x in comps if x["advice"] and x["status"] == "watch"]
    if not steps:
        steps.append("No action needed right now - keep following the regular service schedule.")
    return {"verdict": verdict, "color": color, "text": text.strip(), "steps": steps}


def render_vehicle_report(c: Dict[str, Any]) -> None:
    """On-screen report / review of ONE customer's vehicle."""
    e = html.escape
    comps = _vehicle_components(c)
    health = _health_score(_num(c.get("battery_health")), _num(c.get("brake_wear")))
    review = _build_review(c, comps, health)
    deg = int(health * 3.6)
    vehicle = _vehicle_name(c.get('company'), c.get('vehicle_model')) or "Vehicle"
    where = f" · {e(str(c.get('city')))}" if c.get("city") else ""

    st.markdown(
        _html(
            f"""
        <div class="r-head">
            <div>
                <div class="r-label">Vehicle report</div>
                <div class="r-title">{e(str(c.get('customer_name', 'N/A')))}</div>
                <div class="r-sub">{e(vehicle)}{where}</div>
                <span class="r-verdict" style="color:{review['color']} !important;">{review['verdict']} · {e(str(c.get('risk_level', 'Low')).title())} risk</span>
                <div class="r-meta">Report generated {datetime.now().strftime('%d %B %Y, %H:%M')}</div>
            </div>
            <div class="r-ring" style="background:conic-gradient(#FFFFFF {deg}deg, rgba(255,255,255,.28) 0deg);">
                <div class="r-ring-in">{health}%<small>health</small></div>
            </div>
        </div>
        """
        ),
        unsafe_allow_html=True,
    )

    tiles = []
    for x in comps:
        label, color = _STATUS_STYLE[x["status"]]
        pill = (
            f'<span class="r-pill" style="background:{color}26;color:{color} !important;">{label}</span>'
            if x["status"] != "info"
            else f'<span class="r-muted" style="font-size:12.5px;">{e(x.get("extra", ""))}</span>'
        )
        bar = (
            f'<div class="r-bar"><div style="width:{x["pct"]:.0f}%;background:{color};"></div></div>'
            if x.get("pct") is not None else ""
        )
        tiles.append(
            f'<div class="r-tile"><div class="r-ico">{x["icon"]}</div><div class="r-name">{x["name"]}</div>'
            f'<div class="r-val">{e(x["value"])}</div>{pill}{bar}</div>'
        )
    st.markdown(f'<div class="r-grid">{"".join(tiles)}</div>', unsafe_allow_html=True)

    left, right = st.columns([3, 2])
    with left:
        st.markdown(
            _html(
                f"""
            <div class="p-glass r-card">
                <h4>📝 Vehicle review</h4>
                <p>{e(review['text'])}</p>
                <p class="r-muted">Based on the latest readings stored for this vehicle.</p>
            </div>
            """
            ),
            unsafe_allow_html=True,
        )
    with right:
        steps_html = "".join(f"<li>{e(step)}</li>" for step in review["steps"])
        st.markdown(
            _html(
                f"""
            <div class="p-glass r-card">
                <h4>✅ Recommended next steps</h4>
                <ul>{steps_html}</ul>
            </div>
            """
            ),
            unsafe_allow_html=True,
        )

    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
    st.markdown(
        _html(
            f"""
        <div class="p-glass r-card">
            <h4>🔍 AI diagnosis</h4>
            <p><b>Predicted issue:</b> {e(str(c.get('predicted_issue', 'N/A')))}</p>
            <p><b>Risk level:</b> {e(str(c.get('risk_level', 'Low')).title())}</p>
            <p><b>Insurance:</b> {e(str(c.get('insurance', 'N/A')))} &nbsp;·&nbsp; <b>Warranty:</b> {e(str(c.get('warranty', 'N/A')))}</p>
        </div>
        """
        ),
        unsafe_allow_html=True,
    )


def page_reports(customers: List[Dict[str, Any]]) -> None:
    st.subheader(tr("reports_title"))
    if not _FPDF_AVAILABLE:
        st.warning(tr("reports_no_fpdf"))

    # Admins see every customer; a customer account only ever sees its own vehicle(s).
    scoped = visible_customers(customers)
    if not scoped:
        if is_admin():
            st.info("No customers to report on yet.")
        else:
            st.info(
                "We don't see a vehicle linked to your account yet. Once an admin adds or imports "
                "your vehicle using the same email you registered with, your report will appear here."
            )
        return

    options = {f"{c.get('customer_name')} · {c.get('vehicle_model')}": c for c in scoped}
    if len(options) == 1:
        label = next(iter(options))
    else:
        label = st.selectbox(tr("reports_pick_customer"), list(options.keys()))
    customer = options[label]

    render_vehicle_report(customer)

    prediction = {
        "predicted_issue": customer.get("predicted_issue", "N/A"),
        "risk_level": customer.get("risk_level", "Low"),
        "recommended_action": customer.get("recommended_action", "N/A"),
        "confidence": 0.0,
    }
    # The stored record has no confidence value, so run the model on the vehicle's current readings.
    try:
        _fields = ("company", "vehicle_model", "vehicle_age", "mileage", "battery_health",
                   "engine_temperature", "tire_pressure", "brake_wear", "fuel_efficiency", "service_history")
        _live = predict_risk({k: customer.get(k) for k in _fields})
        if _live and float(_live.get("confidence") or 0) > 0:
            prediction.update({
                "predicted_issue": _live.get("predicted_issue", prediction["predicted_issue"]),
                "risk_level": _live.get("risk_level", prediction["risk_level"]),
                "recommended_action": _live.get("recommended_action", prediction["recommended_action"]),
                "confidence": float(_live["confidence"]),
            })
    except Exception:
        pass

    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
    if not is_admin() and st.button("📅 Book a service for this vehicle", key="report_book_btn"):
        st.session_state["book_customer_id"] = customer.get("id")
        st.session_state.current_page = "bookings"
        st.rerun()
    if st.button(tr("reports_generate"), icon=":material/picture_as_pdf:"):
        pdf_bytes = _shared_generate_pdf(
            _to_report_user(customer),
            prediction["predicted_issue"],
            prediction["risk_level"],
            prediction["recommended_action"],
            prediction["confidence"],
        )
        if pdf_bytes:
            st.download_button(
                "⬇ Download PDF",
                data=pdf_bytes,
                file_name=f"{customer.get('customer_name', 'report')}_vehicle_report.pdf",
                mime="application/pdf",
            )
        else:
            import frontend.shared_logic as _sl
            _why = getattr(_sl, "LAST_PDF_ERROR", "")
            st.error(f"Could not generate the PDF: {_why}" if _why else
                     "Could not generate the PDF - the 'fpdf2' package may be missing on the server.")


def page_profile_wrapper() -> None:
    st.markdown('<div class="p-glass">', unsafe_allow_html=True)
    profile_page()
    st.markdown("</div>", unsafe_allow_html=True)


def page_settings_wrapper() -> None:
    st.markdown('<div class="p-glass">', unsafe_allow_html=True)
    settings_page()
    st.markdown("</div>", unsafe_allow_html=True)
    st.markdown("---")
    st.caption("Premium appearance and language are controlled from the sidebar.")


# ==========================================================
# Main
# ==========================================================
# ----------------------------------------------------------
# Speed check (off by default): set AUTOINTEL_PROFILE=1 in .env to see, in the sidebar, how long each click took and
# which server calls were the slowest.
# ----------------------------------------------------------
_PROFILE = os.getenv("AUTOINTEL_PROFILE", "0").strip() == "1"
_PROFILE_LOG: List[Tuple[float, str]] = []
if _PROFILE and not getattr(requests.sessions.Session.request, "_autointel_timed", False):
    _orig_request = requests.sessions.Session.request

    def _timed_request(self, method, url, *args, **kwargs):  # type: ignore[no-untyped-def]
        t0 = time.perf_counter()
        try:
            return _orig_request(self, method, url, *args, **kwargs)
        finally:
            _PROFILE_LOG.append(((time.perf_counter() - t0) * 1000, f"{str(method).upper()} {str(url).replace(API_URL, '')[:60]}"))

    _timed_request._autointel_timed = True  # type: ignore[attr-defined]
    requests.sessions.Session.request = _timed_request  # type: ignore[method-assign]


def _profile_footer(started: float) -> None:
    if not _PROFILE:
        return
    total = (time.perf_counter() - started) * 1000
    waiting = sum(ms for ms, _ in _PROFILE_LOG)
    with st.sidebar.expander(f"Speed check: {total:.0f} ms"):
        st.caption(f"This click took {total:.0f} ms. {waiting:.0f} ms of it was waiting for {len(_PROFILE_LOG)} server call(s); "
                   f"the other {max(0, total - waiting):.0f} ms was the dashboard drawing the page.")
        for ms, what in sorted(_PROFILE_LOG, reverse=True)[:8]:
            st.text(f"{ms:7.0f} ms  {what}")
    _PROFILE_LOG.clear()


def dashboard_premium_main() -> None:
    _started = time.perf_counter()
    _PROFILE_LOG.clear()
    try:
        st.set_page_config(
            page_title="AutoIntel AI - Premium Dashboard",
            page_icon=":material/directions_car:",
            layout="wide",
        )
    except Exception:
        pass

    init_state()

    theme = PREMIUM_THEMES.get(st.session_state.premium_theme, PREMIUM_THEMES["Light"])
    inject_premium_css(theme)
    st.markdown(UI_CSS, unsafe_allow_html=True)

    if not st.session_state.logged_in:
        if st.query_params.get("view") != "login":
            render_landing()
            return
        _, login_mid, _ = st.columns([1, 1.6, 1])
        with login_mid:
            st.markdown('<a href="?" target="_self" style="text-decoration:none;font-weight:600;">&larr; Back to home</a>', unsafe_allow_html=True)
            login_page()
        if st.session_state.get("logged_in"):
            st.rerun()
        return

    _u = st.session_state.get("current_user", {}) or {}
    customers = _load_customers(f"{_u.get('username', '')}|{_u.get('role', '')}|{st.session_state.get('auth_token', '')}")
    if ollama_available():
        _warm_up_ollama(_ollama_model(st.session_state.get("selected_model", "Qwen 2.5")))
    render_sidebar(customers)
    _close_sidebar_on_phone()

    # NOTE: "jump_customer_id" is left in session_state on purpose - profile.py
    # reads it (and clears it) to pre-select the customer the admin searched for.

    page = st.session_state.current_page
    if is_manager() and page not in MANAGER_PAGES:
        st.session_state.current_page = "bookings"
        page = "bookings"
    if page in ADMIN_ONLY_PAGES and not is_admin():
        # Defense in depth: even if current_page ever ends up set to an
        # admin-only page some other way, never actually render it for a
        # non-admin account.
        st.session_state.current_page = "home"
        page = "home"

    if page == "home":
        page_home(customers)
    elif page == "customers":
        page_customers_wrapper()
    elif page == "add_customer":
        page_add_customer()
    elif page == "bookings":
        if is_manager():
            page_centre_manager()
        else:
            page_bookings(customers)
    elif page == "alerts":
        page_alerts(customers)
    elif page == "assistant":
        page_assistant(customers)
    elif page == "analytics":
        page_analytics(customers)
    elif page == "reports":
        page_reports(customers)
    elif page == "profile":
        page_profile_wrapper()
    elif page == "settings":
        page_settings_wrapper()
    else:
        page_home(customers)
    _profile_footer(_started)


if __name__ == "__main__":
    dashboard_premium_main()