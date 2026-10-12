"""
frontend/login.py
AutoIntel AI - Login & Registration Page
Connects via API_URL endpoints and backend.auth fallback
==============================================================
FIXED: The registration form used to let anyone pick "admin" as
their account role from a public dropdown, which meant any visitor
could self-provision an administrator account. The role selector has
been removed - every account created through this public form is a
"customer" account. (The backend should also be hardened to ignore
any client-supplied role on /register - see backend/main.py.)
"""

import os
import time

import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

# Matches the backend's token lifetime (TOKEN_TTL_SECONDS, default 8 hours).
SESSION_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", 8 * 3600))
_SESSION_KEYS = ("logged_in", "current_user", "username", "auth_token", "auth_issued_at")

try:
    from backend.auth import login_user, register_user
except ImportError:
    login_user = None
    register_user = None

# Offline fallback with a failed-attempt limit (see backend/auth.py). Falls
# back to the unlimited login_user only if this build of backend.auth
# predates login_user_limited.
try:
    from backend.auth import login_user_limited
except ImportError:
    login_user_limited = login_user

try:
    from backend.auth import request_password_reset, reset_password
except ImportError:  # an older backend/auth.py without "forgot password"
    request_password_reset = None
    reset_password = None


def logout() -> None:
    """Clear every piece of login state (including the API token)."""
    for key in _SESSION_KEYS:
        st.session_state.pop(key, None)


def session_expired() -> bool:
    issued = st.session_state.get("auth_issued_at")
    return bool(
        st.session_state.get("logged_in")
        and issued
        and time.time() - issued > SESSION_TTL_SECONDS
    )


def require_login() -> bool:
    """Gate for the rest of the app.

    Returns True when the user may proceed. Otherwise it renders the
    sign-in page (and a notice if their session just expired) and returns
    False - callers should st.stop().
    Set AUTOINTEL_REQUIRE_LOGIN=0 to disable the gate (e.g. local demos).
    """
    if os.getenv("AUTOINTEL_REQUIRE_LOGIN", "1") == "0":
        return True

    if session_expired():
        logout()
        st.session_state["session_notice"] = "Your session expired. Please sign in again."

    if st.session_state.get("logged_in"):
        return True

    notice = st.session_state.pop("session_notice", None)
    if notice:
        st.warning(notice)
    login_page()
    return False


def do_login(username: str, password: str, otp: str = ""):
    """Performs login via the API, or - ONLY if the API server cannot be
    reached at all - via the in-process backend.

    Any answer the API does give (wrong password, 429 "too many attempts",
    a server error...) is final. It used to fall through to the local
    backend for everything except a 401, which meant a locked-out client
    could keep guessing passwords through the local path with no limit.
    """
    try:
        res = requests.post(
            f"{API_URL}/login",
            json={"username": username, "password": password, **({"otp": otp} if otp else {})},
            timeout=3,
        )
    except requests.RequestException:
        res = None  # API unreachable -> local fallback below

    if res is not None:
        try:
            body = res.json()
        except ValueError:
            body = {}
        if res.status_code == 200:
            user = dict(body.get("user") or {"username": username})
            user.setdefault("token", body.get("token"))
            return True, user
        if res.status_code in (401, 429):
            return False, body.get("detail", "Invalid username or password.")
        return False, "The login service returned an error. Please try again in a moment."

    if login_user_limited is not None:
        return login_user_limited(username, password, otp or None)

    return False, "Authentication service unavailable."


def do_register(username: str, email: str, password: str, full_name: str = ""):
    """Performs registration via API endpoint or local backend.

    Role is intentionally not accepted from the caller here: every
    account created through this public form is a plain "customer".
    Admin accounts should be provisioned separately (e.g. directly
    against the database or through an internal admin tool), never
    through a public sign-up form.
    """
    role = "customer"
    try:
        payload = {
            "username": username,
            "email": email,
            "password": password,
            "full_name": full_name,
            "role": role,
        }
        res = requests.post(f"{API_URL}/register", json=payload, timeout=3)
        if res.status_code == 200:
            return True, res.json().get("message", "Registration Successful.")
        elif res.status_code == 400:
            return False, res.json().get("detail", "Registration failed.")
        elif res.status_code == 422:
            return False, "Please check your details (a valid email address is required)."
    except Exception:
        pass

    if register_user is not None:
        return register_user(username, email, password, full_name, role)

    return False, "Registration service unavailable."


def do_forgot_password(identifier: str):
    """Ask for a 6-digit code to be e-mailed. Returns (ok, message)."""
    try:
        res = requests.post(f"{API_URL}/forgot-password", json={"identifier": identifier}, timeout=20)
        if res.status_code == 200:
            return True, res.json().get("message", "A code has been sent if the account exists.")
        if res.status_code == 404:
            return False, "The API server is running an old backend/main.py - replace it, then restart the API."
        return False, "The service returned an error. Please try again in a moment."
    except requests.RequestException:
        pass  # API unreachable -> in-process backend
    if request_password_reset is not None:
        return request_password_reset(identifier)
    return False, "Password recovery is unavailable: backend/auth.py is missing the reset feature."


def do_reset_password(identifier: str, code: str, new_password: str):
    """Set a new password using the e-mailed code. Returns (ok, message)."""
    try:
        res = requests.post(
            f"{API_URL}/reset-password",
            json={"identifier": identifier, "code": code, "new_password": new_password},
            timeout=10,
        )
        if res.status_code == 200:
            return True, res.json().get("message", "Password changed.")
        if res.status_code == 400:
            return False, res.json().get("detail", "That code is invalid or has expired.")
        if res.status_code == 404:
            return False, "The API server is running an old backend/main.py - replace it, then restart the API."
        return False, "The service returned an error. Please try again in a moment."
    except requests.RequestException:
        pass
    if reset_password is not None:
        return reset_password(identifier, code, new_password)
    return False, "Password recovery is unavailable: backend/auth.py is missing the reset feature."


def demo_customers_available():
    """Customers that can be opened without a password. Empty unless DEMO_LOGIN=1 on the server."""
    try:
        res = requests.get(f"{API_URL}/demo-customers", timeout=3)
        if res.status_code == 200:
            return list(res.json())
        return []
    except requests.RequestException:
        pass
    try:
        from backend.auth import demo_customers
        return demo_customers()
    except Exception:
        return []


def do_demo_login(username: str):
    try:
        res = requests.post(f"{API_URL}/demo-login", json={"username": username}, timeout=5)
        body = res.json() if res.content else {}
        if res.status_code == 200:
            user = dict(body.get("user") or {"username": username})
            user.setdefault("token", body.get("token"))
            return True, user
        return False, body.get("detail", "Demo sign-in is not available.")
    except requests.RequestException:
        pass
    try:
        from backend.auth import demo_login
        return demo_login(username)
    except Exception:
        return False, "Demo sign-in is not available."


def _finish_demo(pick: str):
    ok, result = do_demo_login(pick)
    if ok:
        st.session_state.logged_in = True
        st.session_state.current_user = result
        st.session_state.auth_token = result.get("token") if isinstance(result, dict) else None
        st.session_state.username = pick
        st.session_state.auth_issued_at = time.time()
        st.session_state.current_page = "dashboard"
        try:
            st.query_params.clear()
        except Exception:
            pass
        st.rerun()
    else:
        st.error(str(result))


def _demo_panel():
    people = demo_customers_available()
    if not people:
        return
    st.markdown("##### Customer demo access")
    st.caption("For presentations only - no password needed. Customer accounts only.")
    labels = {p["username"]: f"{p['name']} · {p['vehicle']} ({p['username']})" for p in people}
    pick = st.selectbox("Customer", list(labels), format_func=lambda u: labels[u], key="demo_pick")
    if st.button("Open this customer's dashboard", key="demo_go", width="stretch"):
        _finish_demo(pick)


def _forgot_password_panel():
    """Two steps: 1) e-mail a code to the account, 2) enter the code + a new password."""
    st.markdown("#### 🔑 Reset your password")
    if st.session_state.get("reset_done"):
        st.success(st.session_state["reset_done"])
        if st.button("Back to sign in", key="reset_back_done"):
            for k in ("reset_done", "forgot_open", "forgot_sent", "forgot_ident"):
                st.session_state.pop(k, None)
            st.rerun()
        return

    if not st.session_state.get("forgot_sent"):
        with st.form("forgot_form"):
            ident = st.text_input("Username or e-mail address", value=st.session_state.get("forgot_ident", ""))
            send = st.form_submit_button("Send reset code", width="stretch")
        if send:
            if not ident.strip():
                st.error("Please enter your username or e-mail address.")
            else:
                ok, message = do_forgot_password(ident.strip())
                if ok:
                    st.session_state["forgot_ident"] = ident.strip()
                    st.session_state["forgot_sent"] = message
                    st.rerun()
                else:
                    st.error(message)
    else:
        st.info(st.session_state["forgot_sent"])
        with st.form("reset_form"):
            code = st.text_input("6-digit code from the e-mail", max_chars=10)
            new_pw = st.text_input("New password (8-72 characters)", type="password")
            confirm = st.text_input("Repeat new password", type="password")
            go = st.form_submit_button("Change password", width="stretch")
        if go:
            if not code.strip() or not new_pw:
                st.error("Enter the code and a new password.")
            elif new_pw != confirm:
                st.error("The two passwords don't match.")
            else:
                ok, message = do_reset_password(st.session_state.get("forgot_ident", ""), code, new_pw)
                if ok:
                    st.session_state["reset_done"] = message
                    st.rerun()
                else:
                    st.error(message)
        st.caption("No e-mail? Check the spam folder, wait a minute, then ask for a new code.")
        if st.button("Send a new code", key="reset_resend"):
            st.session_state.pop("forgot_sent", None)
            st.rerun()

    if st.button("Cancel", key="reset_cancel"):
        for k in ("forgot_open", "forgot_sent", "forgot_ident"):
            st.session_state.pop(k, None)
        st.rerun()


def oauth_providers():
    """Providers (Google / Microsoft) the server has credentials for; [] when none."""
    try:
        res = requests.get(f"{API_URL}/auth/oauth/providers", timeout=3)
        return list(res.json()) if res.status_code == 200 else []
    except Exception:
        return []


def finish_oauth_login(token: str):
    """After the provider redirects back with ?oauth_token=...: confirm it with the API."""
    try:
        res = requests.get(f"{API_URL}/auth/me", headers={"Authorization": f"Bearer {token}"}, timeout=5)
        if res.status_code == 200:
            user = dict(res.json())
            user["token"] = token
            return True, user
    except requests.RequestException:
        pass
    return False, "Could not complete the social sign-in."


def _oauth_panel():
    params = st.query_params
    if params.get("oauth_error"):
        st.error(str(params.get("oauth_error")))
        st.query_params.clear()
    token = params.get("oauth_token")
    if token:
        st.query_params.clear()
        ok, result = finish_oauth_login(str(token))
        if ok:
            st.session_state.logged_in = True
            st.session_state.current_user = result
            st.session_state.auth_token = result["token"]
            st.session_state.username = result.get("username")
            st.session_state.auth_issued_at = time.time()
            st.session_state.current_page = "dashboard"
            st.rerun()
        else:
            st.error(str(result))
    providers = oauth_providers()
    if providers:
        st.caption("Or continue with")
        cols = st.columns(len(providers))
        for col, p in zip(cols, providers):
            col.link_button(f"Sign in with {p['label']}", f"{API_URL}/auth/oauth/{p['id']}/login", width="stretch")


def login_page():
    st.markdown("## Account Authentication")
    st.caption("Sign in or create an account for AutoIntel AI")

    if st.session_state.get("logged_in"):
        user = st.session_state.get("current_user", {})
        st.success(f"Already logged in as **{user.get('username', 'User')}** ({user.get('role', 'customer')}).")
        if st.button("Go to Main Dashboard", width="stretch"):
            st.session_state.current_page = "dashboard"
            st.rerun()
        return

    _oauth_panel()
    tab_login, tab_register = st.tabs(["🔒 Sign In", "📝 Create Account"])

    with tab_login:
        with st.form("login_form"):
            # filled in after "Create Account" or after the last sign-in of this browser session
            username = st.text_input("Username", value=st.session_state.get("login_username_prefill", ""))
            password = st.text_input("Password", type="password")
            otp = ""
            if st.session_state.get("login_mfa_needed"):
                st.info("Two-step login is on for this account. Enter the 6-digit code from your authenticator app.", icon=":material/lock:")
                otp = st.text_input("Authentication code", max_chars=6, placeholder="123456")
            submitted = st.form_submit_button("Sign In", width="stretch")

            if submitted:
                if not username or not password:
                    st.error("Please enter both username and password.")
                else:
                    success, result = do_login(username, password, otp.strip())
                    if not success and result == "MFA_REQUIRED":
                        st.session_state["login_mfa_needed"] = True
                        st.rerun()
                    if success:
                        st.session_state.pop("login_mfa_needed", None)
                        st.session_state.logged_in = True
                        st.session_state.current_user = result
                        # Bearer token for the REST API (None when the login
                        # went through the in-process backend fallback).
                        st.session_state.auth_token = result.get("token") if isinstance(result, dict) else None
                        st.session_state.username = username
                        st.session_state["login_username_prefill"] = username  # survives sign-out
                        st.session_state.auth_issued_at = time.time()
                        st.success(f"Welcome back, {username}!")
                        st.session_state.current_page = "dashboard"
                        st.rerun()
                    else:
                        st.error(str(result))

    with tab_register:
        flash = st.session_state.pop("reg_flash", None)
        if flash:
            st.success(flash)
        with st.form("register_form"):
            reg_username = st.text_input("Username *", key="reg_username")
            reg_email = st.text_input("Email *", key="reg_email")
            reg_full_name = st.text_input("Full Name", key="reg_full_name")
            reg_password = st.text_input("Password *", type="password", key="reg_password")
            st.caption("New accounts are created with the standard customer role. Password: 8-72 characters.")
            reg_submitted = st.form_submit_button("Register Account", width="stretch")

            if reg_submitted:
                if not reg_username or not reg_email or not reg_password:
                    st.error("Username, email, and password are required.")
                else:
                    success, message = do_register(
                        reg_username,
                        reg_email,
                        reg_password,
                        reg_full_name,
                    )
                    if success:
                        st.session_state["login_username_prefill"] = reg_username.strip()
                        st.session_state["reg_flash"] = (
                            f"{message} Open the **Sign In** tab - the username **{reg_username.strip()}** "
                            "is already filled in; just type your password."
                        )
                        st.rerun()  # so the Sign In form picks up the saved username
                    else:
                        st.error(message)

    _demo_panel()

    st.divider()

    if st.session_state.get("forgot_open") or st.session_state.get("reset_done"):
        _forgot_password_panel()
    elif st.button("Forgot Password?", key="forgot_pass_btn"):
        st.session_state["forgot_open"] = True
        st.rerun()


if __name__ == "__main__":
    st.set_page_config(page_title="AutoIntel AI Login", page_icon=":material/lock:", layout="centered")
    login_page()