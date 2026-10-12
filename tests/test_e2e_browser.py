"""Real-browser end-to-end tests (Playwright + Chromium). Skipped automatically when Playwright or a browser is missing.

Run:  pip install playwright && python -m playwright install chromium && python -m pytest tests/test_e2e_browser.py -q
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    port = _free_port()
    env = dict(os.environ, DEMO_LOGIN="0", STREAMLIT_BROWSER_GATHER_USAGE_STATS="false")
    proc = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(ROOT / "frontend" / "dashboard.py"),
                             "--server.port", str(port), "--server.headless", "true"],
                            cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    import urllib.request
    for _ in range(60):
        try:
            urllib.request.urlopen(url + "/_stcore/health", timeout=1)
            break
        except Exception:
            time.sleep(0.5)
    else:
        proc.kill()
        pytest.skip("Streamlit did not start")
    yield url
    proc.terminate()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium not available: {exc}")
        yield b
        b.close()


def test_get_started_opens_login_only_page(app_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.goto(app_url)
    page.get_by_text("Get started", exact=True).first.click()
    page.wait_for_selector("text=Account Authentication", timeout=20000)
    html = page.content()
    assert "view=login" in page.url
    assert "Everything your workshop needs" not in html           # landing content is gone
    assert "Back to home" in html


def test_back_to_home_returns_to_landing(app_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.goto(app_url + "/?view=login")
    page.get_by_text("Back to home").click()
    page.wait_for_selector("text=Everything your workshop needs", timeout=20000)


def test_wrong_password_is_rejected(app_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.goto(app_url + "/?view=login")
    page.get_by_label("Username").first.fill("nobody")
    page.get_by_label("Password").first.fill("wrong-password")
    page.get_by_role("button", name="Sign In").first.click()
    page.wait_for_selector("[data-testid='stAlert']", timeout=20000)
    assert page.locator("text=Account Authentication").count() >= 1      # still on the login page


def test_phone_login_page_has_no_sideways_scroll(app_url, browser):
    page = browser.new_page(viewport={"width": 390, "height": 800})
    page.goto(app_url + "/?view=login")
    page.wait_for_selector("text=Account Authentication", timeout=20000)
    page.wait_for_timeout(1000)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 2")
