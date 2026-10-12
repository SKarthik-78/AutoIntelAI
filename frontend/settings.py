import streamlit as st
import json
from pathlib import Path

try:
    from i18n import set_language as _i18n_set_language, get_current_language as _i18n_get_current_language
except ImportError:
    try:
        from frontend.i18n import set_language as _i18n_set_language, get_current_language as _i18n_get_current_language
    except ImportError:
        _i18n_set_language = None
        _i18n_get_current_language = None

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_FILE = PROJECT_ROOT / "settings.json"


# ==========================================================
# Translations for every label used on this page.
# ==========================================================
_TRANSLATIONS = {
    "English": {
        "title": "Settings",
        "language": "Language",
        "notifications": "Notifications",
        "voice_ai": "Voice AI",
        "auto_voice": "Auto Voice Output (Read AI Answers Aloud)",
        "auto_voice_help": "Automatically speak out AI responses out loud when asking questions.",
        "voice_speed": "Voice Speed",
        "ai_model": "AI Model",
        "dark_mode": "Dark Mode",
        "save_button": "Save Settings",
        "save_success": "Settings saved successfully!",
    },
    "Hindi": {
        "title": "सेटिंग्स",
        "language": "भाषा",
        "notifications": "सूचनाएं",
        "voice_ai": "वॉइस AI",
        "auto_voice": "ऑटो वॉइस आउटपुट (AI उत्तर ज़ोर से पढ़ें)",
        "auto_voice_help": "प्रश्न पूछते समय AI के उत्तर स्वतः बोलकर सुनाएं।",
        "voice_speed": "वॉइस स्पीड",
        "ai_model": "AI मॉडल",
        "dark_mode": "डार्क मोड",
        "save_button": "सेटिंग्स सहेजें",
        "save_success": "सेटिंग्स सफलतापूर्वक सहेजी गईं!",
    },
    "Telugu": {
        "title": "సెట్టింగ్‌లు",
        "language": "భాష",
        "notifications": "నోటిఫికేషన్‌లు",
        "voice_ai": "వాయిస్ AI",
        "auto_voice": "ఆటో వాయిస్ అవుట్‌పుట్ (AI సమాధానాలను బిగ్గరగా చదవండి)",
        "auto_voice_help": "ప్రశ్నలు అడిగేటప్పుడు AI సమాధానాలను స్వయంచాలకంగా బిగ్గరగా చదివి వినిపిస్తుంది.",
        "voice_speed": "వాయిస్ వేగం",
        "ai_model": "AI మోడల్",
        "dark_mode": "డార్క్ మోడ్",
        "save_button": "సెట్టింగ్‌లను సేవ్ చేయండి",
        "save_success": "సెట్టింగ్‌లు విజయవంతంగా సేవ్ చేయబడ్డాయి!",
    },
    "Spanish": {
        "title": "Configuración",
        "language": "Idioma",
        "notifications": "Notificaciones",
        "voice_ai": "IA de Voz",
        "auto_voice": "Salida de Voz Automática (Leer Respuestas en Voz Alta)",
        "auto_voice_help": "Lee automáticamente en voz alta las respuestas de la IA al hacer preguntas.",
        "voice_speed": "Velocidad de Voz",
        "ai_model": "Modelo de IA",
        "dark_mode": "Modo Oscuro",
        "save_button": "Guardar Configuración",
        "save_success": "¡Configuración guardada correctamente!",
    },
    "French": {
        "title": "Paramètres",
        "language": "Langue",
        "notifications": "Notifications",
        "voice_ai": "IA Vocale",
        "auto_voice": "Sortie Vocale Automatique (Lire les Réponses à Voix Haute)",
        "auto_voice_help": "Lit automatiquement les réponses de l'IA à voix haute lors des questions.",
        "voice_speed": "Vitesse Vocale",
        "ai_model": "Modèle d'IA",
        "dark_mode": "Mode Sombre",
        "save_button": "Enregistrer les Paramètres",
        "save_success": "Paramètres enregistrés avec succès !",
    },
    "German": {
        "title": "Einstellungen",
        "language": "Sprache",
        "notifications": "Benachrichtigungen",
        "voice_ai": "Sprach-KI",
        "auto_voice": "Automatische Sprachausgabe (KI-Antworten Vorlesen)",
        "auto_voice_help": "Liest KI-Antworten beim Stellen von Fragen automatisch laut vor.",
        "voice_speed": "Sprachgeschwindigkeit",
        "ai_model": "KI-Modell",
        "dark_mode": "Dunkelmodus",
        "save_button": "Einstellungen Speichern",
        "save_success": "Einstellungen erfolgreich gespeichert!",
    },
}


def _tr(key: str) -> str:
    lang = "English"
    if _i18n_get_current_language is not None:
        try:
            lang = _i18n_get_current_language() or "English"
        except Exception:
            pass
    table = _TRANSLATIONS.get(lang, _TRANSLATIONS["English"])
    return table.get(key, _TRANSLATIONS["English"].get(key, key))


# -----------------------------
# Load Settings
# -----------------------------
def load_settings():
    if SETTINGS_FILE.exists():
        with open(SETTINGS_FILE, "r") as f:
            data = json.load(f)
            if "Auto Voice Output" not in data:
                data["Auto Voice Output"] = True
            if "Voice Speed" not in data:
                data["Voice Speed"] = "1.0x"
            return data

    return {
        "Language": "English",
        "Notifications": True,
        "Voice AI": True,
        "Auto Voice Output": True,
        "Voice Speed": "1.0x",
        "AI Model": "Qwen2.5:3B",
        "Dark Mode": False
    }


# -----------------------------
# Save Settings
# -----------------------------
def save_settings(settings):
    with open(SETTINGS_FILE, "w") as f:
        json.dump(settings, f, indent=4)


# -----------------------------
# UI
# -----------------------------
def settings_page():

    st.title(_tr("title"))

    settings = load_settings()

    current_language_default = settings.get("Language", "English")
    if _i18n_get_current_language is not None:
        try:
            current_language_default = _i18n_get_current_language() or current_language_default
        except Exception:
            pass

    language_options = ["English", "Hindi", "Telugu", "Spanish", "French", "German"]
    language = st.selectbox(
        f"🌐 {_tr('language')}",
        language_options,
        index=language_options.index(current_language_default)
        if current_language_default in language_options else 0,
    )

    notifications = st.toggle(
        f"🔔 {_tr('notifications')}",
        value=settings.get("Notifications", True)
    )

    voice = st.toggle(
        f"🎤 {_tr('voice_ai')}",
        value=settings.get("Voice AI", True)
    )

    auto_voice = st.toggle(
        f"🔊 {_tr('auto_voice')}",
        value=settings.get("Auto Voice Output", True),
        disabled=not voice,
        help=_tr("auto_voice_help"),
    )

    voice_speed = st.selectbox(
        f"⚡ {_tr('voice_speed')}",
        ["0.8x", "1.0x", "1.25x", "1.5x"],
        index=["0.8x", "1.0x", "1.25x", "1.5x"].index(settings.get("Voice Speed", "1.0x"))
        if settings.get("Voice Speed", "1.0x") in ["0.8x", "1.0x", "1.25x", "1.5x"] else 1,
        disabled=not voice
    )

    model = st.selectbox(
        f"🤖 {_tr('ai_model')}",
        [
            "Qwen2.5:3B",
            "Llama3.2:3B",
            "Mistral",
            "Gemma"
        ],
        index=[
            "Qwen2.5:3B",
            "Llama3.2:3B",
            "Mistral",
            "Gemma"
        ].index(settings.get("AI Model", "Qwen2.5:3B"))
        if settings.get("AI Model", "Qwen2.5:3B") in ["Qwen2.5:3B", "Llama3.2:3B", "Mistral", "Gemma"] else 0
    )

    current_dark_default = settings.get("Dark Mode", False)
    premium_theme = st.session_state.get("premium_theme")
    if premium_theme:
        current_dark_default = premium_theme == "Dark"

    dark = st.toggle(
        f"🌙 {_tr('dark_mode')}",
        value=current_dark_default
    )

    new_theme = "Dark" if dark else "Light"
    if new_theme != st.session_state.get("theme"):
        st.session_state.theme = new_theme
        st.rerun()

    st.divider()

    if st.button(_tr("save_button"), icon=":material/save:", width="stretch"):
        st.session_state.theme = new_theme
        # NOTE: voice_enabled is intentionally NOT set here. It's owned
        # by the sidebar's own voice toggle widget (key="voice_enabled"
        # in dashboard.py's render_sidebar) - Streamlit raises
        # StreamlitAPIException if you assign to a session_state key
        # that a widget with that same key already instantiated earlier
        # in the same run. The sidebar toggle already keeps that value
        # in sync on its own; this page doesn't need to.
        st.session_state.auto_voice = auto_voice
        st.session_state.voice_language = language
        st.session_state.voice_speed = voice_speed

        st.session_state.premium_theme = new_theme
        if _i18n_set_language is not None:
            try:
                _i18n_set_language(language)
            except Exception:
                pass

        save_settings({
            "Language": language,
            "Notifications": notifications,
            "Voice AI": voice,
            "Auto Voice Output": auto_voice,
            "Voice Speed": voice_speed,
            "AI Model": model,
            "Dark Mode": dark
        })
        # st.success() + st.rerun() showed the message for a split second (the
        # rerun wipes it); a toast survives the rerun.
        st.toast(_tr("save_success"), icon=":material/check_circle:")
        st.rerun()


if __name__ == "__main__":
    settings_page()