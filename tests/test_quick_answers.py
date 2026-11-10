"""The four AI Assistant quick buttons are answered instantly from the vehicle's readings (no model, no waiting)."""
import ast
from pathlib import Path
from typing import Any, Dict, Optional

SRC = (Path(__file__).resolve().parents[1] / "frontend" / "dashboard.py").read_text(encoding="utf-8")


def _quick():
    fn = next(n for n in ast.parse(SRC).body if isinstance(n, ast.FunctionDef) and n.name == "_quick_answer")
    import os
    ns = {"os": os, "Any": Any, "Dict": Dict, "Optional": Optional}
    exec(compile(ast.Module([fn], []), "d", "exec"), ns)
    return ns["_quick_answer"]


CAR = {"company": "BMW", "vehicle_model": "X5", "battery_health": 58.9, "engine_temperature": 104, "tire_pressure": 27,
       "brake_wear": 78, "fuel_efficiency": 11.5, "mileage": 91000, "risk_level": "High", "predicted_issue": "Brake wear",
       "recommended_action": "Replace brake pads."}


def test_battery_answer_uses_the_real_reading():
    a = _quick()("battery", CAR)
    assert "58.9%" in a and "low" in a and "BMW X5" in a


def test_service_risk_and_fuel_answers():
    q = _quick()
    assert "within 7 days" in q("service", CAR) and "brake pads" in q("service", CAR)
    r = q("risk", CAR)
    assert "High risk" in r and "brake wear is 78%" in r and "mileage is high" in r
    assert "27 PSI" in q("fuel", CAR) and "11.5 km/L" in q("fuel", CAR)


def test_missing_readings_never_crash():
    q = _quick()
    for kind in ("battery", "service", "risk", "fuel"):
        assert q(kind, {}) and q(kind, {"battery_health": "n/a", "risk_level": None})


def test_buttons_are_wired_to_the_instant_path():
    assert "_assistant_facts(question, active)" in SRC and "_recent_chat_text()" in SRC and "Answer ANY question" in SRC and "Reply in the language of the Customer Question" in SRC


def _ns():
    tree = ast.parse(SRC)
    names = {"_PRICE_TABLE", "_COST_WORDS", "_PART_WORDS", "_PROJECT_BLURB"}
    fns = {"_usd_rate", "_assistant_facts", "_rupees", "_assistant_intent", "_services_for_question", "_cost_answer", "_parts_answer", "_quick_answer", "_suggest_services"}
    body = []
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name in fns:
            body.append(n)
        elif isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") in names:
            body.append(n)
        elif isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in names:
            body.append(n)
    from typing import List, Tuple
    import os
    ns = {"os": os, "Any": Any, "Dict": Dict, "Optional": Optional, "List": List, "Tuple": Tuple}
    # _suggest_services needs the app's component logic; replace it with the brake / battery pair of the test car
    exec(compile(ast.Module([b for b in body if getattr(b, "name", "") != "_suggest_services"], []), "d", "exec"), ns)
    ns["_suggest_services"] = lambda c: [("Brake inspection / repair", "Brake wear is at 'critical' level (78%)"),
                                         ("Battery check / replacement", "Battery is at 'watch' level (58.9%)")]
    return ns


def test_cost_questions_are_answered_in_rupees_not_dollars():
    ns = _ns()
    for q in ("what the efffect parts in the car how much coast take for sevicesing the car", "give in the ruppes not in dollar", "price?"):
        assert ns["_assistant_intent"](q) == "cost"
    a = ns["_cost_answer"]("how much will servicing cost", CAR)
    assert "₹" in a and "$" not in a and "Brake inspection / repair" in a and "Battery check" in a and "GST" in a
    # High risk: brake = 1200 + 2500*0.6 .. 1200 + 2500*1.5 ; battery = 300 + 4500*0.6 .. 300 + 4500*1.5
    assert "₹2,700 to ₹4,950" in a                                  # brake only line
    only_battery = ns["_cost_answer"]("battery cost", CAR)
    assert "Brake" not in only_battery and "₹3,000 to ₹7,050" in only_battery


def test_indian_grouping():
    r = _ns()["_rupees"]
    assert (r(950), r(12345), r(1234567)) == ("₹950", "​12,345".replace("​", "₹"), "₹12,34,567")


def test_parts_and_component_questions_use_real_data():
    ns = _ns()
    assert ns["_assistant_intent"]("which parts need service") == "parts"
    assert "Brake" in ns["_parts_answer"](CAR)
    assert ns["_assistant_intent"]("how is my brake") == "brake" and "78%" in ns["_quick_answer"]("brake", CAR)
    assert "27 PSI" in ns["_quick_answer"]("tyre", CAR) and "104 C" in ns["_quick_answer"]("engine", CAR)
    assert ns["_assistant_intent"]("tell me a joke") is None and ns["_assistant_intent"]("இது என்ன செலவு") is None


def test_facts_differ_per_question_and_carry_dollar_conversion():
    ns = _ns()
    cost = ns["_assistant_facts"]("how much will servicing cost", CAR)
    usd = ns["_assistant_facts"]("give in the dollars", CAR)
    other = ns["_assistant_facts"]("how does your prediction work", CAR)
    assert "Price facts" in cost and "US dollars" in usd and "$" in usd
    assert "Price facts" not in other                       # an unrelated question gets no price block -> the model answers it freely
    assert "Brake inspection" in other
