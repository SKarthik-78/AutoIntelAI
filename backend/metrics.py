"""AutoIntel AI - tiny Prometheus-style metrics (no extra package needed).

GET /metrics (admin only, or with the METRICS_TOKEN from .env) answers in the Prometheus text format, so Prometheus,
Grafana Agent or a plain browser can read it:

    autointel_http_requests_total{method="GET",path="/bookings",status="200"} 12
    autointel_http_request_seconds_sum / _count
    autointel_uptime_seconds
    autointel_customers_total, autointel_bookings_total, autointel_bookings_pending, autointel_service_centers_total

Paths are the ROUTE templates ("/customers/{customer_id}"), never real ids, so the number of series stays small.
Counters live in memory and start again from zero when the API restarts - normal for Prometheus counters.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import Dict, Tuple

_lock = threading.Lock()
_started = time.time()
_requests: Dict[Tuple[str, str, str], int] = defaultdict(int)
_seconds: Dict[Tuple[str, str], float] = defaultdict(float)
_counts: Dict[Tuple[str, str], int] = defaultdict(int)
_MAX_SERIES = 500          # a scanner hitting random URLs must not grow memory without limit


def observe(method: str, path: str, status: int, seconds: float) -> None:
    with _lock:
        key = (method, path, str(status))
        if key not in _requests and len(_requests) >= _MAX_SERIES:
            key = (method, "(other)", str(status))
        _requests[key] += 1
        k2 = (method, key[1])
        _seconds[k2] += seconds
        _counts[k2] += 1


def _label(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def render(extra_gauges: Dict[str, float]) -> str:
    out = ["# HELP autointel_http_requests_total HTTP requests handled.", "# TYPE autointel_http_requests_total counter"]
    with _lock:
        for (m, p, s), n in sorted(_requests.items()):
            out.append(f'autointel_http_requests_total{{method="{_label(m)}",path="{_label(p)}",status="{s}"}} {n}')
        out += ["# HELP autointel_http_request_seconds Time spent handling requests.", "# TYPE autointel_http_request_seconds summary"]
        for (m, p), total in sorted(_seconds.items()):
            out.append(f'autointel_http_request_seconds_sum{{method="{_label(m)}",path="{_label(p)}"}} {total:.6f}')
            out.append(f'autointel_http_request_seconds_count{{method="{_label(m)}",path="{_label(p)}"}} {_counts[(m, p)]}')
    out += ["# TYPE autointel_uptime_seconds gauge", f"autointel_uptime_seconds {time.time() - _started:.0f}"]
    for name, value in extra_gauges.items():
        out += [f"# TYPE {name} gauge", f"{name} {value:g}"]
    return "\n".join(out) + "\n"
