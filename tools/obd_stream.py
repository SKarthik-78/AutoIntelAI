"""
tools/obd_stream.py - stream REAL vehicle readings from an OBD-II adapter (ELM327 USB / Bluetooth) into AutoIntel AI.

It reads the car's computer and posts to  POST /telemetry  (the same endpoint the simulator uses), so the live
dashboard, anomaly detection and risk model react to the real vehicle.

What a standard OBD-II adapter can give (and what it cannot):
  coolant temperature (PID 05)      -> engine_temperature   (exact)
  control-module voltage (PID 42)   -> battery_health       (ESTIMATE from voltage, see voltage_to_health)
  speed (0D) / fuel rate (5E)       -> fuel_efficiency km/l (only when the car reports fuel rate)
  Tyre pressure, brake-pad wear and the odometer are NOT standard OBD-II PIDs, so they are not sent.

  pip install obd                                   (only needed for a real adapter)
  python tools/obd_stream.py --customer-id 1 --key YOUR_DEVICE_API_KEY            auto-detect the adapter
  python tools/obd_stream.py --customer-id 1 --port COM4 --interval 5
  python tools/obd_stream.py --customer-id 1 --mock --once --dry-run              no hardware: fake readings, print only

DEVICE_API_KEY must be set in the API's .env (the same key goes in --key or the DEVICE_API_KEY variable here).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional


# ----------------------------------------------------------------------------- pure mapping (tested without hardware)
def voltage_to_health(volts: Optional[float]) -> Optional[float]:
    """Rough battery health % from the control-module voltage.

    Engine running: 13.5-14.7 V means the alternator and battery are fine. Engine off: 12.6 V is full, 11.8 V is flat.
    This is an estimate only - a real battery test needs a load test - and is labelled as such in the docs.
    """
    if volts is None:
        return None
    try:
        v = float(volts)
    except (TypeError, ValueError):
        return None
    if v >= 13.2:                                   # charging
        return 100.0 if v <= 14.8 else 70.0         # over-voltage points to a faulty regulator
    return round(max(0.0, min(100.0, (v - 11.8) / (12.7 - 11.8) * 100.0)), 1)


def fuel_economy_kmpl(speed_kmh: Optional[float], fuel_rate_lph: Optional[float]) -> Optional[float]:
    if not speed_kmh or not fuel_rate_lph or speed_kmh < 5 or fuel_rate_lph <= 0:
        return None
    value = float(speed_kmh) / float(fuel_rate_lph)
    return round(value, 1) if 0 < value <= 100 else None


def map_readings(raw: Dict[str, Any]) -> Dict[str, float]:
    """raw = {"coolant_c", "voltage_v", "speed_kmh", "fuel_rate_lph"} (any may be missing) -> /telemetry fields."""
    out: Dict[str, float] = {}
    coolant = raw.get("coolant_c")
    if isinstance(coolant, (int, float)) and -40 <= coolant <= 250:
        out["engine_temperature"] = round(float(coolant), 1)
    health = voltage_to_health(raw.get("voltage_v"))
    if health is not None:
        out["battery_health"] = health
    economy = fuel_economy_kmpl(raw.get("speed_kmh"), raw.get("fuel_rate_lph"))
    if economy is not None:
        out["fuel_efficiency"] = economy
    return out


# ----------------------------------------------------------------------------- sources
def read_mock() -> Dict[str, float]:
    """Plausible fake readings, so the whole chain can be demonstrated without a car."""
    return {"coolant_c": random.uniform(82, 112), "voltage_v": random.uniform(12.2, 14.4),
            "speed_kmh": random.uniform(20, 90), "fuel_rate_lph": random.uniform(3, 9)}


def open_obd(port: Optional[str]):
    try:
        import obd  # type: ignore
    except ImportError:
        sys.exit("Install the OBD library first:  pip install obd")
    connection = obd.OBD(port) if port else obd.OBD()
    if not connection.is_connected():
        sys.exit("No OBD-II adapter found. Plug it in, switch the ignition on, and pass --port COMx if needed.")
    return obd, connection


def read_obd(obd, connection) -> Dict[str, Optional[float]]:
    def get(name: str, unit: str) -> Optional[float]:
        cmd = getattr(obd.commands, name, None)
        if cmd is None or not connection.supports(cmd):
            return None
        response = connection.query(cmd)
        if response is None or response.is_null():
            return None
        try:
            return float(response.value.to(unit).magnitude)
        except Exception:
            return None
    return {"coolant_c": get("COOLANT_TEMP", "celsius"), "voltage_v": get("CONTROL_MODULE_VOLTAGE", "volt"),
            "speed_kmh": get("SPEED", "kph"), "fuel_rate_lph": get("FUEL_RATE", "liter/hour")}


# ----------------------------------------------------------------------------- posting
def post_reading(api: str, key: str, customer_id: int, readings: Dict[str, float], timeout: float = 10.0) -> Dict[str, Any]:
    body = json.dumps({"customer_id": customer_id, **readings}).encode("utf-8")
    req = urllib.request.Request(api.rstrip("/") + "/telemetry", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "X-Device-Key": key})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description="Stream OBD-II readings into AutoIntel AI")
    ap.add_argument("--customer-id", type=int, required=True, help="customer id of the vehicle in AutoIntel AI")
    ap.add_argument("--api", default=os.getenv("AUTOINTEL_API", "http://127.0.0.1:8000"))
    ap.add_argument("--key", default=os.getenv("DEVICE_API_KEY", ""), help="DEVICE_API_KEY from the API's .env")
    ap.add_argument("--port", default=None, help="adapter port, e.g. COM4 (default: auto-detect)")
    ap.add_argument("--interval", type=float, default=5.0, help="seconds between readings")
    ap.add_argument("--mock", action="store_true", help="no hardware: send fake readings")
    ap.add_argument("--once", action="store_true", help="send one reading and stop")
    ap.add_argument("--dry-run", action="store_true", help="print the readings, do not post")
    args = ap.parse_args(argv)

    if not args.dry_run and not args.key:
        sys.exit("Give --key (or set DEVICE_API_KEY); it must match DEVICE_API_KEY in the API's .env.")
    obd = connection = None
    if not args.mock:
        obd, connection = open_obd(args.port)
    print("Streaming" + (" (mock)" if args.mock else "") + f" to {args.api} for customer {args.customer_id}. Ctrl+C to stop.")
    try:
        while True:
            raw = read_mock() if args.mock else read_obd(obd, connection)
            readings = map_readings(raw)
            if not readings:
                print("  no usable readings this round (the car did not answer)")
            elif args.dry_run:
                print("  would send:", readings)
            else:
                try:
                    result = post_reading(args.api, args.key, args.customer_id, readings)
                    print("  sent", readings, "->", (result.get("prediction") or {}).get("risk_level", "ok"))
                except urllib.error.HTTPError as exc:
                    print(f"  API said {exc.code}: {exc.read().decode('utf-8', 'ignore')[:200]}")
                except Exception as exc:
                    print(f"  could not reach the API ({type(exc).__name__}); will retry")
            if args.once:
                break
            time.sleep(max(1.0, args.interval))
    except KeyboardInterrupt:
        pass
    finally:
        if connection is not None:
            connection.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
