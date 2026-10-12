"""
tools/simulate_telemetry.py - pretend to be vehicles sending live sensor readings (for the demo).

Start the API, sign in as the admin, then run (from the project root):

    python tools/simulate_telemetry.py --username admin --password YOURPASSWORD --customers 1,2,3

or, with a device key set as DEVICE_API_KEY in .env:

    python tools/simulate_telemetry.py --device-key YOURKEY --customers 1,2,3 --rounds 20 --interval 2

Every round each vehicle's battery / brakes / temperature drift a little; open the admin dashboard
(Overview -> Live vehicle telemetry) and watch the readings and risk levels change by themselves.
"""
import argparse
import random
import time

import requests


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--username")
    ap.add_argument("--password")
    ap.add_argument("--otp", default="", help="6-digit code if the admin account uses two-step login")
    ap.add_argument("--device-key", help="the DEVICE_API_KEY from .env (instead of a login)")
    ap.add_argument("--customers", default="1,2,3", help="comma-separated customer ids")
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--interval", type=float, default=2.0, help="seconds between rounds")
    args = ap.parse_args()

    headers = {}
    if args.device_key:
        headers["X-Device-Key"] = args.device_key
    elif args.username and args.password:
        r = requests.post(f"{args.api}/login", json={"username": args.username, "password": args.password,
                                                       **({"otp": args.otp} if args.otp else {})}, timeout=10)
        if r.status_code != 200:
            print("Login failed:", r.json().get("detail", r.text))
            return 1
        headers["Authorization"] = f"Bearer {r.json()['token']}"
    else:
        print("Give --device-key, or --username and --password.")
        return 1

    ids = [int(x) for x in args.customers.split(",") if x.strip()]
    state = {i: {"battery_health": random.uniform(70, 95), "brake_wear": random.uniform(10, 40),
                 "engine_temperature": random.uniform(80, 95), "tire_pressure": random.uniform(30, 34)} for i in ids}
    for n in range(1, args.rounds + 1):
        for cid in ids:
            s = state[cid]
            s["battery_health"] = max(0.0, s["battery_health"] - random.uniform(0, 6))
            s["brake_wear"] = min(100.0, s["brake_wear"] + random.uniform(0, 5))
            s["engine_temperature"] = max(60.0, min(130.0, s["engine_temperature"] + random.uniform(-3, 5)))
            s["tire_pressure"] = max(18.0, s["tire_pressure"] + random.uniform(-1.2, 0.4))
            r = requests.post(f"{args.api}/telemetry", headers=headers, json={"customer_id": cid, **{k: round(v, 1) for k, v in s.items()}}, timeout=15)
            if r.status_code == 200:
                body = r.json()
                print(f"round {n:>2}  #{cid:<4} {body.get('customer_name', '')[:18]:<18} risk={body['prediction']['risk_level']:<6} "
                      f"battery={s['battery_health']:.0f}% brake={s['brake_wear']:.0f}% temp={s['engine_temperature']:.0f}C"
                      + ("   <- alert sent" if body.get("alert_created") else ""))
            else:
                print(f"round {n:>2}  #{cid}: {r.status_code} {r.text[:120]}")
        time.sleep(args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
