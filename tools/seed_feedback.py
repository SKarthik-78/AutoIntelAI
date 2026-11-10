"""
tools/seed_feedback.py - add sample customer FEEDBACK for the past service bookings.

For the "[HIST]" bookings made by tools/seed_service_history.py (and for any other booking that is already marked
Serviced and has no review yet) this adds:
  * service feedback  - a 1-5 star rating + a comment about how the servicing went and what changed afterwards,
                        for about 65% of the bookings;
  * vehicle feedback  - reviews about the car itself: its parts and condition (battery, brakes, tyres, engine ...).
Each service centre gets its own "quality" so the ratings differ from centre to centre (good for the per-centre table).

All of it is generated sample data. It is marked by customer_id = 0 (real feedback always belongs to a customer record),
so it never shows on a customer's own page and can be removed without touching real feedback.

  python tools/seed_feedback.py                 add (nothing happens if sample feedback already exists)
  python tools/seed_feedback.py --reset         remove the sample feedback and add it again
  python tools/seed_feedback.py --remove        remove the sample feedback only
  python tools/seed_feedback.py --share 0.8     share of serviced bookings that get a review (default 0.65)
  python tools/seed_feedback.py --dry-run       show what would happen; change nothing
"""
import argparse
import random
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OLD_STYLE_MAX = 110              # the old one-line reviews were shorter than this; the new ones are not
SAMPLE_ID = 0                    # customer_id of every sample feedback row
RATING_WEIGHTS = [5, 8, 17, 34, 36]   # share of 1,2,3,4,5 stars before the centre's own quality is applied

# =====================================================================================================================
# The review text is built from many parts with real-looking details (km driven, bill amount, readings before/after...),
# and every review is checked against the ones already written, so no two reviews are the same.
# =====================================================================================================================
OPENERS = {
    "good": ["I have been driving my {model} for {tenure} and have covered about {km} km.",
             "My {model} has done around {km} km in the last {tenure}, mostly city driving with a few highway trips.",
             "After {tenure} and roughly {km} km with my {model}, I can give a fair opinion.",
             "I use my {model} every day for the office commute, about {km} km so far in {tenure}.",
             "This {model} has been with me for {tenure} now, and the odometer shows close to {km} km.",
             "We bought the {model} {tenure} ago and it has run about {km} km, including a couple of long family trips."],
    "ok": ["I have had my {model} for {tenure} and it has run about {km} km.",
           "My {model} is {tenure} old in my hands, with roughly {km} km on the clock.",
           "After {km} km and {tenure} of regular use, here is my honest view of the {model}.",
           "I mainly use the {model} for daily city driving, about {km} km in {tenure}.",
           "The {model} has covered around {km} km in {tenure}; I have mixed feelings so far."],
    "bad": ["I have owned the {model} for {tenure} and it has only done about {km} km, yet I keep having trouble.",
            "My {model} has run just {km} km in {tenure}, and I am not happy with how it is holding up.",
            "After {tenure} with the {model} (about {km} km), I have more complaints than I expected.",
            "The {model} is {tenure} into my ownership with {km} km on it, and the problems are adding up."],
}
VEHICLE_PARTS: Dict[str, Dict[str, Dict[str, List[str]]]] = {
    "Battery": {
        "good": {"lead": ["The battery has been very dependable.", "Battery health is excellent.", "I have never had a starting problem.", "The battery is clearly in good shape."],
                 "detail": ["The car starts on the first try even after sitting for {days} days.", "The app shows battery health at {batt}% and it holds the charge on short trips.",
                            "Cold mornings are no problem, the engine fires up instantly.", "Lights and the infotainment stay bright even with the engine off."]},
        "ok": {"lead": ["The battery is acceptable.", "Battery performance is average.", "The battery is fine for now.", "I have no big complaint about the battery."],
               "detail": ["Health reads {batt}%, which is fine but not great for this age.", "It loses some charge if the car is parked for more than {days} days.",
                          "On short trips the charge drops a little, so I plan to have it tested soon.", "It starts well, though sometimes the first crank feels slow."]},
        "bad": {"lead": ["The battery is my biggest worry.", "Battery trouble keeps coming back.", "The battery drains far too quickly.", "Starting the car has become unreliable."],
                "detail": ["Health has fallen to {batt}% and I had to jump-start the car {times} times.", "After {days} days of parking it will not start without help.",
                           "The dashboard shows a battery warning every few days.", "Headlights dim at idle, which tells me the battery is weak."]}},
    "Brakes": {
        "good": {"lead": ["The brakes are excellent.", "Braking confidence is very high.", "I am impressed with the brakes.", "The braking feels strong and precise."],
                 "detail": ["The pedal is firm and the car stops straight even from highway speed.", "Wear is only {wear}% so the pads should last a long time.",
                            "There is no noise or vibration, even in heavy stop-and-go traffic.", "Emergency stops are controlled and the car never pulls to one side."]},
        "ok": {"lead": ["The brakes work well enough.", "Braking is acceptable.", "The brakes are mostly fine.", "Brake performance is average."],
               "detail": ["Pad wear is already at {wear}%, faster than I expected for this mileage.", "There is a slight squeak at low speed in the morning.",
                          "The pedal feels a little soft after a long downhill drive.", "I think the pads will need replacing sooner than planned."]},
        "bad": {"lead": ["The brakes are a real concern.", "I do not feel safe with the brakes.", "Brake wear is much too high.", "Braking has deteriorated badly."],
                "detail": ["Wear reads {wear}% and the pedal feels spongy.", "There is a loud grinding noise when I brake at speed.",
                           "The stopping distance has clearly grown and the steering shakes under hard braking.", "The pads needed attention at only {km} km, which is not acceptable."]}},
    "Tyres": {
        "good": {"lead": ["The tyres are in great condition.", "Tyre performance has been very good.", "I am happy with how the tyres hold up.", "Grip and stability are excellent."],
                 "detail": ["Pressure stays steady at around {psi} PSI for weeks.", "Wear is even across all four tyres after {km} km.",
                            "The car feels planted in the rain and on wet corners.", "Road noise is low and there is no vibration at highway speed."]},
        "ok": {"lead": ["The tyres are decent.", "Tyres are okay so far.", "Tyre condition is average.", "I have a minor point about the tyres."],
               "detail": ["The front pair wears a little faster than the rear.", "Pressure needs topping up to {psi} PSI roughly every three weeks.",
                          "There is some road noise on rough surfaces.", "Grip is fine but not great in heavy rain."]},
        "bad": {"lead": ["The tyres are giving me trouble.", "Tyre wear is a problem.", "I keep losing tyre pressure.", "The tyres do not inspire confidence."],
                "detail": ["Pressure dropped to {low_psi} PSI twice this month, probably a slow leak.", "The wear is uneven and the car vibrates above 80 km/h.",
                           "The sidewall shows early cracks at {km} km.", "The steering feels vague and the car drifts on the highway."]}},
    "Engine": {
        "good": {"lead": ["The engine is smooth and strong.", "Engine performance is excellent.", "The engine feels healthy.", "Power delivery is impressive."],
                 "detail": ["Temperature stays around {temp} C even in heavy traffic.", "Pick-up is quick and overtaking on the highway is effortless.",
                            "It idles quietly and I hear almost nothing in the cabin.", "There is no hesitation or rough running, even on steep slopes."]},
        "ok": {"lead": ["The engine is good overall.", "Engine behaviour is mostly fine.", "I have one small remark about the engine.", "The engine is acceptable."],
               "detail": ["It is a little noisy for the first minute on cold mornings.", "Temperature touches {hot} C in slow traffic on hot days.",
                          "Pick-up is slightly lazy when the AC is on.", "I notice a faint vibration at idle."]},
        "bad": {"lead": ["The engine worries me.", "Engine trouble keeps coming back.", "The car overheats too easily.", "The engine does not feel healthy."],
                "detail": ["The temperature climbs to {hot} C in traffic and the warning light comes on.", "It runs rough and loses power on slopes.",
                           "There is a knocking sound when the engine is cold.", "I smell coolant after a long drive."]}},
    "Fuel efficiency": {
        "good": {"lead": ["Fuel efficiency is very good.", "I am pleased with the mileage.", "Running cost is lower than I expected.", "The fuel economy is impressive for this size."],
                 "detail": ["I get about {fuel} km/L in the city and a bit more on the highway.", "Efficiency has stayed at {fuel} km/L for months.",
                            "A full tank lasts me nearly two weeks of commuting.", "It beats the figure I was quoted by a clear margin."]},
        "ok": {"lead": ["Fuel efficiency is average.", "Mileage is acceptable.", "The fuel economy is okay.", "Running cost is reasonable."],
               "detail": ["I average around {fuel} km/L, dropping in heavy traffic.", "It is fine on the highway but thirsty in stop-and-go driving.",
                          "AC use takes about one km/L off the figure.", "Not bad, though I expected a little more."]},
        "bad": {"lead": ["Fuel efficiency is disappointing.", "The car drinks far too much fuel.", "Mileage has dropped a lot recently.", "Running cost has become a burden."],
                "detail": ["It has fallen to about {low_fuel} km/L from {fuel} earlier.", "I refill every {days} days for the same driving as before.",
                           "Even on the highway it never crosses {low_fuel} km/L.", "The drop started around {km} km and has not recovered."]}},
    "Suspension & ride": {
        "good": {"lead": ["The ride quality is superb.", "Suspension and handling are great.", "The car is very comfortable.", "I love how composed the car feels."],
                 "detail": ["Bad roads and speed breakers are absorbed without any harshness.", "Steering is light in the city and stable at speed.",
                            "The cabin is quiet and my parents travel in it without any back pain.", "It stays flat through corners and feels safe on ghat roads."]},
        "ok": {"lead": ["Ride comfort is good.", "Suspension is mostly fine.", "Handling is decent.", "The car rides well in general."],
               "detail": ["There is a small rattle over sharp bumps.", "The steering is a bit heavy at parking speeds.",
                          "The ride turns firm on broken roads.", "Body roll is noticeable on tight curves."]},
        "bad": {"lead": ["Suspension is a problem.", "The ride quality is poor.", "The car feels unstable.", "I keep hearing noises from underneath."],
                "detail": ["There is a clunk over every speed breaker.", "The steering pulls to the left and the car vibrates above 90 km/h.",
                           "The ride is stiff and the cabin shakes on average roads.", "I feel every pothole, which is unacceptable for this price."]}},
    "AC & electricals": {
        "good": {"lead": ["The AC and electronics work flawlessly.", "Cabin comfort is excellent.", "All the electronics behave well.", "The AC is powerful."],
                 "detail": ["It cools the cabin within two minutes even at noon.", "The display, sensors and lights have never given a fault.",
                            "The touchscreen is quick and the reverse camera is clear.", "Cooling stays strong even with five people on board."]},
        "ok": {"lead": ["The AC is fine.", "Electricals are mostly good.", "Cabin features work as expected.", "I have a small remark about the electronics."],
               "detail": ["Cooling is slower on very hot afternoons.", "One dashboard light flickers once in a while.",
                          "The touchscreen occasionally hangs for a few seconds.", "The AC makes a soft hum at the highest fan speed."]},
        "bad": {"lead": ["The AC is weak.", "Electrical problems keep appearing.", "The warning lights come on too often.", "The electronics are unreliable."],
                "detail": ["The cabin barely cools in the afternoon heat.", "The dashboard throws random warnings that disappear after a restart.",
                           "The power windows and central locking fail now and then.", "The touchscreen reboots by itself while I drive."]}},
}
VERDICTS = {
    "good": {5: ["Overall it is a fantastic car and I would buy it again.", "I am delighted and recommend it without hesitation.", "Easily the best car I have owned so far.",
                 "Every rupee spent on it feels worth it."],
             4: ["Overall I am very happy with it.", "A really good car, with only tiny things to improve.", "I would recommend it to friends and family.",
                 "A reliable companion and I am glad I chose it."]},
    "ok": {3: ["Overall it is a decent car, but it needs a bit more care than I expected.", "It does the job, though I hope the small issues do not grow.",
               "A fair car with some room to improve.", "I will keep watching these points over the next months."]},
    "bad": {2: ["I hope these issues are fixed soon, because they affect my confidence in the car.", "It needs urgent attention, and I expected better from this brand.",
                "Right now I would hesitate to recommend it."],
            1: ["This has been a frustrating experience and I want a proper solution.", "I am very disappointed and the car needs a full check-up at once.",
                "I would not recommend this car in its current condition."]},
}

# ---- SERVICE reviews: the visit itself, the bill, and what changed in the car afterwards ----------------------------
VISIT = ["I took my {model} to {centre} for {jobs}{when}.", "I booked my {model} in at {centre} for {jobs}{when}.",
         "My {model} went to {centre} for {jobs}{when}.", "I brought my {model} to {centre} for {jobs}{when}, after the app flagged it.",
         "On my {model}, {centre} carried out {jobs}{when}.", "{centre} did {jobs} on my {model}{when}."]
EXPERIENCE = {
    "good": ["The advisor explained each step clearly and the car was ready in about {hours} hours.", "Staff were polite, the workshop was clean and I got regular updates on my phone.",
             "The final bill was {bill}, in line with the estimate, and they walked me through every line.", "They showed me the old parts and explained exactly what was replaced.",
             "Pick-up and drop were well organised and nothing was pushed on me that I did not need.", "The job was finished before the promised time and the car came back washed.",
             "I paid {bill} in total, which felt fair for the work done."],
    "ok": ["The work was done properly, but the car took about {hours} hours against the {less} hours promised.", "The final bill was {bill}, a little higher than I expected.",
           "Staff were helpful, but I had to ask twice for an update.", "The workshop was crowded and the waiting area could be more comfortable.",
           "The estimate was clear, though the bill of {bill} included a few extras I had not asked about."],
    "bad": ["The car was not ready at the promised time and I waited about {hours} hours with no update.", "The bill came to {bill}, much higher than the estimate, and nobody explained why.",
            "Staff did not listen to my complaint and the work felt rushed.", "I had to call three times to find out the status of my car.",
            "They charged extra for parts I never agreed to, taking the bill to {bill}."],
}
AFTER = {
    "good": {
        "General service": ["Since the service the car runs noticeably smoother and the vibration at idle is gone.", "Pick-up is sharper and fuel efficiency went from {f0} to {f1} km/L over the next {days} days.",
                            "In the {days} days since, the car feels almost new and the cabin is quieter."],
        "Oil & filter change": ["After the oil change the engine is quieter and the pick-up is better.", "Mileage improved from {f0} to {f1} km/L in the first {days} days.",
                                "The rough idle I had before is gone and the engine feels smoother."],
        "Brake inspection / repair": ["After the repair the pedal is firm, the squeal is gone and the car stops straight.", "Braking distance is clearly shorter, especially on the highway.",
                                      "Wear is back to a healthy level and the steering no longer shakes when I brake."],
        "Battery check / replacement": ["With the new battery the car starts on the first try, even in the morning, and the warning light is gone.", "Battery health went from {b0}% to {b1}% and the headlights are brighter.",
                                        "In the {days} days since, there has not been a single starting problem."],
        "Tire service & alignment": ["After the alignment the car runs straight and the steering stays centred.", "The vibration at 90 km/h is gone after balancing.",
                                     "Pressure is steady at {psi} PSI and the ride feels smoother and quieter."],
        "Engine / cooling system check": ["After the cooling check the temperature stays around {temp} C even in traffic.", "The overheating warning has not come back in {days} days.",
                                          "The coolant smell is gone and the engine runs cooler and quieter."],
        "AC service": ["After the AC service the cabin cools within two minutes and the musty smell is gone.", "Cooling is far stronger and the fan runs much quieter.",
                       "Even at noon the AC now keeps the cabin comfortable."],
        "Full vehicle inspection": ["The inspection report helped me fix two small issues early and the car feels more reliable.", "After acting on the report the car drives better and the warning lights went off.",
                                    "I now know exactly what to watch next, and the car feels safer."],
    },
    "ok": ["I cannot see a big difference after the service yet.", "The car runs about the same as before, maybe slightly better.",
           "There is a small improvement, but I will wait a few weeks before judging.", "Only a minor change so far; I expected more for the money.",
           "The main problem is better, but a small noise remains."],
    "bad": {
        "default": ["The same problem came back after {days} days and I had to return.", "I saw no improvement at all after the service.", "The issue was not fixed and I had to come back again."],
        "Brake inspection / repair": ["The brake noise is still there after the repair."],
        "Battery check / replacement": ["The car still struggles to start after the battery work."],
        "Engine / cooling system check": ["The engine temperature still rises in traffic after the check."],
        "AC service": ["The AC is still not cooling properly."],
        "Tire service & alignment": ["The steering still pulls to one side after the alignment."],
    },
}
CLOSING = {"good": ["I will definitely return for my next service.", "I would recommend this centre to friends.", "Thank you to the whole team.",
                    "Good work, I will book here again."],
           "ok": ["I hope the next visit goes more smoothly.", "Fair overall, with room to improve.", "I will give them one more chance."],
           "bad": ["I expect a proper response from the centre.", "I am not happy with this visit.", "I will think twice before booking here again."]}
TENURE_MONTHS = [4, 5, 6, 8, 10, 12, 14, 18, 24, 30, 36]


def _tenure_text(months: int) -> str:
    if months < 12:
        return f"{months} months"
    if months % 12 == 0:
        return f"{months // 12} year{'s' if months > 12 else ''}"
    return f"{months} months"


def _pick_rating(rng: random.Random, bias: float) -> int:
    """1-5 stars; `bias` (-0.8 .. +0.8) moves a whole centre up or down."""
    weights = [w * (1.0 + bias * (i - 2) * 0.35) for i, w in enumerate(RATING_WEIGHTS)]
    return rng.choices([1, 2, 3, 4, 5], weights=[max(0.5, w) for w in weights])[0]


def _mood(rating: int) -> str:
    return "good" if rating >= 4 else "ok" if rating == 3 else "bad"


def _slots(rng: random.Random, model: str) -> Dict[str, Any]:
    f0 = round(rng.uniform(9.5, 14.0), 1)
    months = rng.choice(TENURE_MONTHS)
    hours = rng.randint(3, 9)
    return {"model": model, "km": f"{months * rng.randrange(450, 1300, 10):,}", "tenure": _tenure_text(months), "days": rng.randint(3, 21),
            "times": rng.randint(2, 4), "batt": rng.randint(56, 92), "b0": rng.randint(52, 68), "b1": rng.randint(88, 97),
            "wear": rng.randint(18, 88), "psi": rng.randint(31, 35), "low_psi": rng.randint(22, 27), "temp": rng.randint(88, 97),
            "hot": rng.randint(104, 112), "fuel": round(rng.uniform(10.5, 16.5), 1), "low_fuel": round(rng.uniform(6.5, 9.5), 1),
            "f0": f0, "f1": round(f0 + rng.uniform(0.8, 2.4), 1), "hours": hours, "less": max(1, hours - rng.randint(1, 2))}


def _jobs_phrase(service_type: str) -> str:
    names = [(x.strip() if x.strip()[:2].isupper() else x.strip()[:1].lower() + x.strip()[1:])
             for x in str(service_type).split("+") if x.strip()]
    return " and ".join(names) if names else "a service"


def _service_comment(rng: random.Random, rating: int, b: Dict[str, Any]) -> str:
    """Visit, bill/experience, what changed afterwards (for every job) and a closing line. Unique per review."""
    if rng.random() < 0.08:
        return ""                                    # some people only leave stars
    mood = _mood(rating)
    sl = _slots(rng, str(b.get("vehicle_model") or "car"))
    sl["bill"] = f"₹{int(b.get('bill_total') or rng.randrange(2500, 18000, 50)):,}"
    day = b.get("serviced_at")
    when = f" on {day.day} {day.strftime('%B')}" if day is not None and rng.random() < 0.6 else ""
    centre = str(b.get("centre") or "the service centre").split(" - ")[0]
    jobs = [x.strip() for x in str(b.get("service_type", "")).split("+") if x.strip()]
    first = jobs[0] if jobs else ""
    parts = [rng.choice(VISIT).format(jobs=_jobs_phrase(b.get("service_type", "")), when=when, centre=centre, **sl),
             rng.choice(EXPERIENCE[mood]).format(**sl)]
    if mood == "good":
        for j in (jobs[:2] or [""]):
            parts.append(rng.choice(AFTER["good"].get(j) or sum(AFTER["good"].values(), [])).format(**sl))
    elif mood == "ok":
        parts.append(rng.choice(AFTER["ok"]))
    else:
        parts.append(rng.choice(AFTER["bad"].get(first) or AFTER["bad"]["default"]).format(**sl))
    if rng.random() < 0.7:
        parts.append(rng.choice(CLOSING[mood]))
    return " ".join(parts)


def _vehicle_comment(rng: random.Random, rating: int, model: str) -> str:
    """The car's parts and condition: owner background, one or two parts in detail, then an overall verdict."""
    mood = _mood(rating)
    sl = _slots(rng, model)
    sentences = [rng.choice(OPENERS[mood]).format(**sl)]
    for part in rng.sample(list(VEHICLE_PARTS), rng.choice([1, 2])):
        cell = VEHICLE_PARTS[part][mood]
        sentences.append(f"{rng.choice(cell['lead'])} {rng.choice(cell['detail'])}".format(**sl))
    sentences.append(rng.choice(VERDICTS[mood][rating]))
    return " ".join(sentences)


def _unique(make, used: set, rng: random.Random) -> str:
    """Re-roll until the text has not been used by an earlier review (empty comments are always allowed)."""
    for _ in range(60):
        text = make()
        if not text or text not in used:
            used.add(text)
            return text
    text = make() + f" (Ref {rng.randint(1000, 9999)})"
    used.add(text)
    return text


def make_feedback(bookings: List[Dict[str, Any]], share: float, seed: int, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Sample feedback rows (plain dicts) for already-serviced bookings; pure, so it is easy to test.
    Each booking dict needs: id, customer_name, company, vehicle_model, service_type, center_id, serviced_at."""
    rng = random.Random(seed)
    used: set = set()
    now = now or datetime.now()
    bias: Dict[Any, float] = {}
    rows: List[Dict[str, Any]] = []
    for b in bookings:
        cid = b.get("center_id")
        if cid not in bias:
            bias[cid] = rng.uniform(-0.8, 0.8)
        if rng.random() > share:
            continue
        done = b.get("serviced_at") or now - timedelta(days=30)
        when = min(now, done + timedelta(days=rng.randint(0, 6), hours=rng.randint(1, 20)))
        vehicle = f"{b.get('vehicle_model') or ''}".strip() or "Vehicle"
        rating = _pick_rating(rng, bias[cid])
        rows.append({"customer_id": SAMPLE_ID, "booking_id": b["id"], "kind": "service", "rating": rating,
                     "comment": _unique(lambda: _service_comment(rng, rating, b), used, rng), "author": b["customer_name"],
                     "customer_name": b["customer_name"], "vehicle": vehicle, "service_type": b.get("service_type", ""),
                     "created_at": when})
        if rng.random() < 0.18:                      # some of them also review the car itself
            vr = _pick_rating(rng, bias[cid] * 0.5)
            rows.append({"customer_id": SAMPLE_ID, "booking_id": None, "kind": "vehicle", "rating": vr, "comment": _unique(lambda: _vehicle_comment(rng, vr, vehicle), used, rng),
                         "author": b["customer_name"], "customer_name": b["customer_name"], "vehicle": vehicle,
                         "service_type": "", "created_at": min(now, when + timedelta(hours=rng.randint(1, 48)))})
    return rows


def _bill_total(b: Any) -> int:
    """What the customer paid: (labour + parts - discount) plus GST."""
    base = max(0.0, float(b.labour_charge or 0) + float(b.parts_charge or 0) - float(b.discount or 0))
    return int(round(base * (1 + float(b.gst_percent if b.gst_percent is not None else 18) / 100)))


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--share", type=float, default=0.65, help="share of serviced bookings that get a review (default 0.65)")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--upgrade", action="store_true", help="replace OLD one-line feedback by the new detailed reviews (does nothing if already new)")
    args = ap.parse_args(argv)

    from backend.database import SessionLocal, init_db
    from backend.models import Booking, Feedback

    init_db()
    db = SessionLocal()
    try:
        sample = db.query(Feedback).filter(Feedback.customer_id == SAMPLE_ID)
        existing = sample.count()
        if args.upgrade:
            longest = max((len(c or "") for (c,) in db.query(Feedback.comment).filter(Feedback.customer_id == SAMPLE_ID)), default=0)
            if not existing or longest >= OLD_STYLE_MAX:        # nothing there, or already the detailed reviews
                return 0
            args.reset = True
            print("The feedback was in the old one-line style - it has been replaced by the new detailed reviews.")
        if args.remove or args.reset:
            if existing and not args.dry_run:
                sample.delete(synchronize_session=False)
                db.commit()
            print(f"Removed {existing} feedback entr{'y' if existing == 1 else 'ies'}.")
            existing = 0
            if args.remove:
                return 0
        if existing:
            print(f"{existing} feedback entries are already in the database - nothing added. Use --reset to redo them.")
            return 0

        reviewed = {bid for (bid,) in db.query(Feedback.booking_id).filter(Feedback.kind == "service", Feedback.booking_id.isnot(None))}
        todo = [{"id": b.id, "customer_name": b.customer_name, "company": b.company, "vehicle_model": b.vehicle_model,
                 "service_type": b.service_type, "center_id": b.center_id, "serviced_at": b.serviced_at,
                 "centre": b.dealer_name, "bill_total": _bill_total(b)}
                for b in db.query(Booking).filter(Booking.status == "Serviced", Booking.bill_notes.like("[HIST]%")).order_by(Booking.id)
                if b.id not in reviewed]
        if not todo:
            print("No past service bookings found to review. Add the service history first (Bookings > Service history).")
            return 1
        rows = make_feedback(todo, max(0.0, min(1.0, args.share)), args.seed)
        if not args.dry_run:
            for r in rows:
                db.add(Feedback(**r))
            db.commit()
    finally:
        db.close()

    svc = [r for r in rows if r["kind"] == "service"]
    veh = [r for r in rows if r["kind"] == "vehicle"]
    by_star: Dict[int, int] = defaultdict(int)
    for r in svc:
        by_star[r["rating"]] += 1
    avg = sum(r["rating"] for r in svc) / max(1, len(svc))
    print(f"{'Would add' if args.dry_run else 'Added'} {len(svc)} service reviews and {len(veh)} vehicle reviews "
          f"(average service rating {avg:.1f} / 5).")
    print("Stars:  " + "   ".join(f"{s}: {by_star[s]}" for s in (5, 4, 3, 2, 1)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
