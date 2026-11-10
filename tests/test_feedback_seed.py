import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "tools" / "seed_feedback.py"
NOW = datetime(2026, 11, 7, 12, 0)


def _mod():
    spec = importlib.util.spec_from_file_location("seed_fb", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _bookings(n=600):
    return [{"id": i, "customer_name": f"Cust {i}", "company": "BMW", "vehicle_model": "BMW X5",
             "service_type": "Brake inspection / repair + AC service" if i % 2 else "General service",
             "center_id": i % 12 + 1, "serviced_at": NOW - timedelta(days=5 + i % 300)} for i in range(1, n + 1)]


def test_shape_share_and_ranges():
    m = _mod()
    rows = m.make_feedback(_bookings(), 0.65, 1, NOW)
    svc = [r for r in rows if r["kind"] == "service"]
    assert 0.55 * 600 < len(svc) < 0.75 * 600 and any(r["kind"] == "vehicle" for r in rows)
    assert all(1 <= r["rating"] <= 5 and r["customer_id"] == 0 and r["created_at"] <= NOW for r in rows)
    assert all(r["booking_id"] for r in svc) and len({r["booking_id"] for r in svc}) == len(svc)   # one review per booking
    assert all(r["booking_id"] is None for r in rows if r["kind"] == "vehicle")


def test_centres_differ_and_comments_fit_rating():
    m = _mod()
    rows = [r for r in m.make_feedback(_bookings(1200), 1.0, 7, NOW) if r["kind"] == "service"]
    by = {}
    for r in rows:
        by.setdefault(int(r["booking_id"]) % 12 + 1, []).append(r["rating"])
    avgs = [sum(v) / len(v) for v in by.values()]
    assert max(avgs) - min(avgs) > 0.4                                   # some centres are clearly better than others
    overall = sum(r["rating"] for r in rows) / len(rows)
    assert 3.4 < overall < 4.6                                           # mostly happy, a few unhappy
    assert any("Brake" in str(r["service_type"]) and r["comment"] for r in rows if r["rating"] >= 4)


def test_same_seed_same_data():
    m = _mod()
    a = m.make_feedback(_bookings(50), 0.7, 3, NOW)
    assert a == m.make_feedback(_bookings(50), 0.7, 3, NOW)
    assert a != m.make_feedback(_bookings(50), 0.7, 4, NOW)


def test_admin_panel_has_tools_and_centre_table():
    src = (Path(__file__).resolve().parents[1] / "frontend" / "dashboard.py").read_text(encoding="utf-8")
    assert 'st.expander("Feedback")' in src and "Add feedback" in src and "Remove feedback" in src and "Rating by service centre" in src
    assert "_admin_feedback_panel(customers)" in src and 'key="fb_show_n"' in src
    assert "fetch_feedback_summary" in src and "Showing the newest" in src


def test_every_review_is_unique_and_detailed():
    m = _mod()
    rows = m.make_feedback(_bookings(4000), 0.9, 5, NOW)
    texts = [r["comment"] for r in rows if r["comment"]]
    assert len(texts) > 3000 and len(set(texts)) == len(texts)                       # nothing repeats, even across 3,000+ reviews
    assert not any("(Ref" in t for t in texts)                                        # no need for the "make it unique" fallback
    veh = [r["comment"] for r in rows if r["kind"] == "vehicle"]
    svc = [r["comment"] for r in rows if r["kind"] == "service" and r["comment"]]
    sentences = lambda t: t.count(". ") + 1                                           # noqa: E731
    assert sum(map(sentences, veh)) / len(veh) >= 3.5 and sum(map(sentences, svc)) / len(svc) >= 3   # real paragraphs, not one line
    assert min(len(t) for t in veh) > 120 and min(len(t) for t in svc) > 100


def test_vehicle_feedback_is_about_the_car_and_service_feedback_about_the_visit():
    m = _mod()
    rows = m.make_feedback(_bookings(1500), 1.0, 5, NOW)
    veh = [r["comment"] for r in rows if r["kind"] == "vehicle"]
    svc = [r["comment"] for r in rows if r["kind"] == "service" and r["comment"]]
    parts = ("battery", "brak", "light", "start", "tyre", "engine", "fuel", "mileage", "suspension", "ride", "ac ", "electr", "dashboard",
             "steer", "cooling", "cabin", "touchscreen", "efficiency", "temperature", "pick-up", "grip", "pressure", "running cost",
             "speed breaker", "handling", "overheat", "unstable", "body roll", "clunk")
    assert all(any(w in c.lower() for w in parts) for c in veh)                       # always about the car's parts / condition
    assert not any(w in c.lower() for c in veh for w in ("workshop", "staff", "advisor", "my bill", "the bill", "promised"))   # never about a visit
    assert all("km" in c for c in veh)                                                # owner background: distance driven
    assert sum("\u20b9" in c for c in svc) / len(svc) > 0.2                          # many service reviews quote the bill
    afters = {x for v in m.AFTER["good"].values() for x in v} | set(m.AFTER["ok"]) | {x for v in m.AFTER["bad"].values() for x in v}
    import re
    rx = [re.compile(re.sub(r"\\\{\w+\\\}", r".+?", re.escape(a))) for a in afters]     # templates with their numbers filled in
    assert all(any(r.search(c) for r in rx) for c in svc)                              # every one says what changed (or not) afterwards
    assert not ({r["comment"] for r in rows if r["kind"] == "vehicle"} & {r["comment"] for r in rows if r["kind"] == "service"})


def test_owner_details_are_believable():
    m = _mod()
    import random
    for seed in range(200):
        sl = m._slots(random.Random(seed), "BMW X5")
        months = {"4 months": 4, "5 months": 5, "6 months": 6, "8 months": 8, "10 months": 10, "1 year": 12, "14 months": 14,
                  "18 months": 18, "2 years": 24, "30 months": 30, "3 years": 36}[sl["tenure"]]
        km = int(sl["km"].replace(",", ""))
        assert 450 * months <= km <= 1300 * months and sl["less"] < sl["hours"] and sl["f1"] > sl["f0"] and sl["b1"] > sl["b0"]


def test_old_api_mixing_kinds_falls_back_to_database():
    import ast
    src = (Path(__file__).resolve().parents[1] / "frontend" / "dashboard.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "fetch_feedback")
    from typing import Any, Dict, List, Optional

    class Resp:
        status_code = 200
        def json(self):                                   # what an old API returns: everything, newest first, kind ignored
            return [{"kind": "service", "id": 3}, {"kind": "vehicle", "id": 2}]

    class Req:
        RequestException = Exception
        @staticmethod
        def get(*a, **k):
            return Resp()

    import sys
    import types
    fake = types.ModuleType("backend.feedback")
    fake.get_feedback = lambda ids, limit, kind: [{"kind": kind, "id": 99}]
    sys.modules["backend.feedback"] = fake
    sys.modules.setdefault("backend", types.ModuleType("backend"))
    ns = {"requests": Req, "API_URL": "x", "_api_headers": lambda: {}, "is_admin": lambda: True,
          "Any": Any, "Dict": Dict, "List": List, "Optional": Optional}
    exec(compile(ast.Module([fn], []), "d", "exec"), ns)
    out = ns["fetch_feedback"](limit=10, kind="vehicle")
    assert out == [{"kind": "vehicle", "id": 99}]            # not the service rows the old API sent
    assert ns["fetch_feedback"](limit=10) == [{"kind": "service", "id": 3}, {"kind": "vehicle", "id": 2}]
