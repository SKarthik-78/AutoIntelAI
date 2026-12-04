"""OBD-II streaming: mapping, voltage estimate and the HTTP post (a local stub server, no hardware)."""
import importlib.util
import json
import pathlib
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("obd_stream", ROOT / "tools" / "obd_stream.py")
obd_stream = importlib.util.module_from_spec(spec)
spec.loader.exec_module(obd_stream)


def test_voltage_to_health_ranges():
    f = obd_stream.voltage_to_health
    assert f(None) is None and f("x") is None
    assert f(14.2) == 100.0            # charging
    assert f(15.5) == 70.0             # over-voltage
    assert f(12.7) == 100.0 and f(11.8) == 0.0
    assert 0 < f(12.2) < 100
    assert f(9.0) == 0.0


def test_fuel_economy_needs_movement_and_sane_values():
    f = obd_stream.fuel_economy_kmpl
    assert f(60, 5) == 12.0
    assert f(2, 5) is None and f(60, 0) is None and f(None, 5) is None
    assert f(300, 1) is None           # >100 km/l is a bad reading


def test_map_readings_only_sends_what_the_car_reports():
    out = obd_stream.map_readings({"coolant_c": 95.26, "voltage_v": 14.1, "speed_kmh": 60, "fuel_rate_lph": 5})
    assert out == {"engine_temperature": 95.3, "battery_health": 100.0, "fuel_efficiency": 12.0}
    assert obd_stream.map_readings({}) == {}
    assert obd_stream.map_readings({"coolant_c": 999}) == {}       # impossible value dropped
    assert "tire_pressure" not in obd_stream.map_readings(obd_stream.read_mock())


def test_post_reading_sends_key_and_json():
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"] = self.path
            seen["key"] = self.headers.get("X-Device-Key")
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"prediction": {"risk_level": "Low"}}')

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        out = obd_stream.post_reading(f"http://127.0.0.1:{server.server_port}", "secret", 7, {"engine_temperature": 90.0})
    finally:
        server.shutdown()
    assert out["prediction"]["risk_level"] == "Low"
    assert seen == {"path": "/telemetry", "key": "secret", "body": {"customer_id": 7, "engine_temperature": 90.0}}


def test_cli_mock_dry_run(capsys):
    assert obd_stream.main(["--customer-id", "1", "--mock", "--once", "--dry-run"]) == 0
    assert "would send" in capsys.readouterr().out
