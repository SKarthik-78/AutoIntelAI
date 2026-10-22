"""
backend/chatbot.py
AutoIntel AI - Multi-Tier Generative AI & Knowledge Chatbot Engine
"""

import os
import re
import sys
import requests
from typing import Optional, Dict, Any
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Configuration
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
# Model names change over time - keep them configurable instead of hard-coded.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Comprehensive Automotive Generative Knowledge Base
AUTOMOTIVE_KNOWLEDGE = {
    "battery": (
        "🔋 **Battery Health & Maintenance Advice**:\n"
        "• Common Degradation Factors: Extreme weather, frequent short drives preventing full charging cycles, and parasitic electrical load.\n"
        "• Recommended Actions: Test terminal voltage (healthy is 12.6V+ engine off, 13.7V-14.7V running), clean corrosion with baking soda solution, and replace batteries older than 4 years."
    ),
    "engine": (
        "🌡️ **Engine Diagnostics & Overheating Advice**:\n"
        "• Overheating Triggers: Coolant leaks, failing thermostat, blocked radiator fins, or damaged water pump impeller.\n"
        "• Safety Protocol: Immediately pull over, turn off the engine, and allow it to cool for 30 minutes before opening the reservoir cap to prevent high-pressure scalding."
    ),
    "brake": (
        "🛑 **Brake System Maintenance**:\n"
        "• Wear Indicators: High-pitched squealing (wear sensor contact), pedal vibration, or metallic grinding (worn pads damaging rotors).\n"
        "• Service Limit: Brake pad friction material below 3mm requires urgent replacement along with rotor inspection and fluid flush every 2 years."
    ),
    "tire": (
        "🛞 **Tire Pressure & Tread Health**:\n"
        "• Recommended Inflation: Maintain factory PSI (typically 32–35 PSI cold) printed on the driver-side door jamb placard.\n"
        "• Tread Safety: Inspect tread depth (minimum 2/32 inch). Uneven wear suggests alignment misalignment or improper suspension dampening."
    ),
    "oil": (
        "🛢️ **Engine Oil & Lubrication**:\n"
        "• Service Interval: Synthetic oil should be changed every 10,000 km or 12 months (5,000 km for conventional oil).\n"
        "• Viscosity Check: Ensure correct grade (e.g., 0W-20, 5W-30) to prevent timing chain and variable valve timing (VVT) wear."
    ),
    "service": (
        "📅 **Preventive Maintenance Schedule**:\n"
        "• Minor Service (Every 10k km): Oil & filter change, tire rotation, brake inspection, fluid top-up.\n"
        "• Major Service (Every 40k km): Air & cabin filters, spark plugs, transmission fluid check, battery load test."
    ),
    "transmission": (
        "⚙️ **Transmission & Drivetrain**:\n"
        "• Symptoms: Delayed gear engagement, harsh shifting, fluid discoloration (dark brown/burnt smell instead of bright red).\n"
        "• Recommendation: Inspect fluid level immediately and avoid towing heavy loads until checked by a certified technician."
    )
}


def _try_gemini_api(question: str, api_key: Optional[str] = None) -> Optional[str]:
    """Generative AI API via Google Gemini if an API key is available.

    The key is passed per call (never stored in a module global, so one
    caller's key can't leak into other requests) and sent in a header
    instead of the URL so it can't show up in logged exceptions.
    """
    key = api_key or GEMINI_API_KEY
    if not key:
        return None
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
        headers = {"Content-Type": "application/json", "x-goog-api-key": key}
        prompt_text = (
            "You are AutoIntel AI, an expert automotive predictive maintenance assistant.\n"
            "Answer the following user question concisely with clear technical details:\n\n"
            f"Question: {question}\n\n"
            "AutoIntel AI Response:"
        )
        payload = {"contents": [{"parts": [{"text": prompt_text}]}]}
        res = requests.post(url, headers=headers, json=payload, timeout=10)
        if res.status_code == 200:
            data = res.json()
            candidates = data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts:
                    return str(parts[0].get("text", "")).strip()
    except Exception as exc:
        print(f"[Chatbot] Gemini API notice: {type(exc).__name__}")
    return None


def _try_openai_api(question: str) -> Optional[str]:
    """Generative AI API via OpenAI if API key is set."""
    if not OPENAI_API_KEY:
        return None
    try:
        url = "https://api.openai.com/v1/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {OPENAI_API_KEY}"
        }
        payload = {
            "model": OPENAI_MODEL,
            "messages": [
                {"role": "system", "content": "You are AutoIntel AI, an expert assistant for vehicle predictive maintenance."},
                {"role": "user", "content": question}
            ],
            "max_tokens": 300
        }
        res = requests.post(url, headers=headers, json=payload, timeout=10)
        if res.status_code == 200:
            data = res.json()
            choices = data.get("choices", [])
            if choices:
                return str(choices[0].get("message", {}).get("content", "")).strip()
    except Exception as exc:
        print(f"[Chatbot] OpenAI API notice: {type(exc).__name__}")
    return None


def _try_ollama_llm(question: str) -> Optional[str]:
    """Generative AI via local Ollama LLM if running."""
    try:
        payload = {
            "model": OLLAMA_MODEL,
            "prompt": (
                "You are AutoIntel AI, an expert assistant for vehicle predictive maintenance and telemetry.\n"
                "Give clear, concise, and helpful answers.\n\n"
                f"User Question: {question}\n"
                "AutoIntel AI:"
            ),
            "stream": False,
        }
        res = requests.post(OLLAMA_URL, json=payload, timeout=8)
        if res.status_code == 200:
            ans = res.json().get("response", "")
            if ans and ans.strip():
                return str(ans).strip()
    except Exception:
        pass
    return None


def _try_rag_pipeline(question: str) -> Optional[str]:
    """Retrieval-Augmented Generation from PDF Service Manuals."""
    try:
        from rag.AutoIntel_RAG_Files.rag_pipeline import ask_question as rag_ask
        ans = rag_ask(question)
        if ans and ans.strip() and "please refer to" not in ans.lower():
            # If the question names a topic (battery, brake, ...), the passage must be about it too;
            # a weak match on a general word ("status") would give an unrelated answer.
            q = question.lower()
            topics = [k for k in AUTOMOTIVE_KNOWLEDGE if k in q]
            body = [ln for ln in ans.splitlines()[1:] if ln.strip()]
            heading = (body[0] if body else "").lower()          # title of the best-matching passage
            if topics and not any(k in heading or (k == "tire" and "tyre" in heading) for k in topics):
                return None
            return ans.strip()
    except Exception:
        pass
    return None


def _split_prompt(text: str):
    """The dashboard sends one prompt: vehicle details + 'Customer Question: ...' + instructions.
    The offline tiers (manual search, built-in knowledge) must look only at the QUESTION - otherwise
    the vehicle details in every prompt ('Predicted Issue: Brake ...') decide the answer and every
    question gets the same reply. Returns (question, {"Vehicle": ..., "Battery Health": ..., ...})."""
    text = text or ""
    marker = "Customer Question:"
    if marker not in text:
        return text.strip(), {}
    head, _, tail = text.partition(marker)
    core = re.split(r"\n\s*Answer clearly|\n\s*Respond in |\n\s*Keep the answer concise", tail)[0].strip()
    context = {}
    for line in head.splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            if k.strip() and v.strip() and len(k) < 40:
                context[k.strip()] = v.strip()
    return core or text.strip(), context


_TOPIC_READINGS = (
    (("battery", "voltage", "charge"), "Battery Health", "battery health"),
    (("engine", "overheat", "temperature", "coolant", "heat"), "Engine Temperature", "engine temperature"),
    (("tire", "tyre", "pressure", "puncture"), "Tyre Pressure", "tyre pressure"),
    (("brake", "braking", "squeal"), "Brake Wear", "brake wear"),
    (("mileage", "fuel", "efficiency", "km/l"), "Fuel Efficiency", "fuel efficiency"),
)


def _vehicle_note(question: str, context: dict) -> str:
    """A short line about THIS vehicle that fits the question (its own reading, or its risk and action)."""
    if not context:
        return ""
    q = question.lower()
    vehicle = context.get("Vehicle", "your vehicle")
    if "oil" in q:                      # no oil reading is recorded, so do not quote an unrelated one
        return ""
    for words, key, label in _TOPIC_READINGS:
        if any(w in q for w in words) and context.get(key):
            return f"\n\n**For your {vehicle}:** the recorded {label} is {context[key]}."
    if any(w in q for w in ("risk", "why", "rated", "status", "condition", "problem", "issue", "next service", "when")):
        bits = []
        if context.get("Predicted Issue"):
            bits.append(f"predicted issue: {context['Predicted Issue']}")
        if context.get("Risk Level"):
            bits.append(f"risk level: {context['Risk Level']}")
        note = f"\n\n**For your {vehicle}:** " + ", ".join(bits) + "." if bits else ""
        if context.get("Recommended Action"):
            note += f" Recommended action: {context['Recommended Action']}."
        return note
    return ""


def _domain_knowledge_ai(question: str, context: Optional[dict] = None) -> str:
    """Expert Generative Automotive Knowledge Fallback Engine."""
    q_lower = question.lower()
    matched_sections = []

    for key, content in AUTOMOTIVE_KNOWLEDGE.items():
        pos = q_lower.find(key)
        if pos != -1:
            matched_sections.append((pos, content))
    matched_sections = [c for _, c in sorted(matched_sections)][:2]      # the topics the user mentioned, at most two
    note = _vehicle_note(question, context or {})

    if matched_sections:
        header = "🤖 **AutoIntel AI Assistant Response**:\n\n"
        return header + "\n\n".join(matched_sections) + note

    # General Automotive Generative Response
    return (
        f"🤖 **AutoIntel AI Assistant**:\n\n"
        f"Thank you for asking about **'{question}'**.\n\n"
        "• **General Vehicle Maintenance Guidance**: For optimal performance and telemetry health, ensure regular inspection "
        "of engine oil level, coolant density, brake pad thickness, and battery voltage.\n"
        "• **System Recommendation**: Run a full diagnostic telemetry scan using the AutoIntel AI Dashboard to check real-time "
        "risk scores and schedule preventive service bookings."
        + note
    )


def ask_ai(question: str, provider: str = "multi_tier", model_label: Optional[str] = None, gemini_key: Optional[str] = None) -> str:
    """
    Multi-Tier & Provider-Specific Generative AI Engine:
    Supports Gemini, OpenAI, Ollama LLMs, PDF Manual RAG, and Automotive Domain Engine.
    Models are configurable via GEMINI_MODEL / OPENAI_MODEL / OLLAMA_MODEL.
    """

    question = (question or "").strip()
    if not question:
        return "Please enter a valid automotive question."

    provider_lower = (provider or "multi_tier").lower()
    core_question, vehicle_context = _split_prompt(question)   # offline tiers answer the question itself

    # Direct Provider Selection
    if "gemini" in provider_lower:
        resp = _try_gemini_api(question, gemini_key)
        if resp:
            return resp
    elif "openai" in provider_lower:
        resp = _try_openai_api(question)
        if resp:
            return resp
    elif "ollama" in provider_lower or "qwen" in provider_lower or "llama" in provider_lower or "gemma" in provider_lower:
        resp = _try_ollama_llm(question)
        if resp:
            return resp
    elif "rag" in provider_lower:
        resp = _try_rag_pipeline(core_question)
        if resp:
            return resp

    # Multi-Tier Fallback Execution Flow
    # Tier 1: Cloud API (Gemini or OpenAI)
    gemini_resp = _try_gemini_api(question, gemini_key)
    if gemini_resp:
        return gemini_resp

    openai_resp = _try_openai_api(question)
    if openai_resp:
        return openai_resp

    # Tier 2: Ollama LLM
    ollama_resp = _try_ollama_llm(question)
    if ollama_resp:
        return ollama_resp

    # Tier 3: RAG Pipeline
    rag_resp = _try_rag_pipeline(core_question)
    if rag_resp:
        return rag_resp + _vehicle_note(core_question, vehicle_context)

    # Tier 4: Automotive Domain Knowledge Engine
    return _domain_knowledge_ai(core_question, vehicle_context)


def generate_vehicle_diagnostic_report(vehicle: Dict[str, Any], provider: str = "multi_tier") -> str:
    """
    Generates a comprehensive Generative AI Diagnostic Report for a specific vehicle based on sensor telemetry.
    """
    model = vehicle.get("Vehicle Model", "Unknown Vehicle")
    company = vehicle.get("Company", "")
    age = vehicle.get("Vehicle Age (Years)", "N/A")
    mileage = vehicle.get("Mileage (km)", "N/A")
    battery = vehicle.get("Battery Health (%)", "N/A")
    temp = vehicle.get("Engine Temperature (°C)", "N/A")
    tire = vehicle.get("Tire Pressure (PSI)", "N/A")
    brake = vehicle.get("Brake Wear (%)", "N/A")
    issue = vehicle.get("Predicted Issue", "Normal")
    risk = vehicle.get("Risk Level", "Low")
    action = vehicle.get("Recommended Action", "Routine Inspection")

    prompt = (
        f"You are AutoIntel AI, an advanced generative automotive diagnostic engineer.\n"
        f"Analyze the following vehicle sensor telemetry and provide a detailed diagnostic report:\n\n"
        f"• Vehicle: {company} {model} ({age} years old, {mileage} km)\n"
        f"• Battery Health: {battery}%\n"
        f"• Engine Temperature: {temp}°C\n"
        f"• Tire Pressure: {tire} PSI\n"
        f"• Brake Wear: {brake}%\n"
        f"• ML Diagnostic Issue: {issue}\n"
        f"• ML Risk Assessment: {risk}\n"
        f"• System Recommendation: {action}\n\n"
        f"Format your response into 3 sections:\n"
        f"1. 🔍 Telemetry & Component Analysis\n"
        f"2. ⚠️ Risk Assessment & Failure Prevention\n"
        f"3. 🛠️ Step-by-Step Maintenance Action Plan"
    )

    return ask_ai(prompt, provider=provider)


def ask_llm(question: str) -> str:
    return ask_ai(question)


if __name__ == "__main__":
    test_questions = [
        "What causes engine overheating?",
        "How often should I change my synthetic oil?",
        "Why is my brake pedal squealing?"
    ]
    for q in test_questions:
        print(f"\nQ: {q}")
        print(ask_ai(q))