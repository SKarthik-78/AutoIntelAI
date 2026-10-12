"""
check_delivery.py - check the e-mail alert settings and (optionally) send a real test e-mail.

    python check_delivery.py                       # settings only
    python check_delivery.py --email you@gmail.com # also send a real test e-mail to this address
    python check_delivery.py --configured          # test every address in NOTIFY_EMAIL_TO
"""
import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    import backend.config as cfg  # loads the .env file
    from backend.email_service import send_email_detailed
    from backend.notify_targets import email_override
except Exception as exc:
    print(f"ERROR: could not load the backend: {type(exc).__name__}: {exc}")
    print("Run this from the project root, with the requirements installed.")
    sys.exit(1)


def mask_email(addr: str) -> str:
    if "@" not in addr:
        return addr or "(empty)"
    name, domain = addr.split("@", 1)
    return f"{name[:3]}***@{domain}"


def check_email_settings() -> bool:
    print("E-MAIL settings")
    addr, pw = cfg.EMAIL_ADDRESS, cfg.EMAIL_PASSWORD
    print(f"  EMAIL_ADDRESS   : {mask_email(addr)}")
    print(f"  server          : {cfg.EMAIL_HOST}:{cfg.EMAIL_PORT}")
    print(f"  DEFAULT_EMAIL_TO: {mask_email(cfg.DEFAULT_EMAIL_TO)}")
    if not pw:
        print("  EMAIL_PASSWORD  : MISSING  -> e-mail cannot be sent")
        return False
    clean = pw.replace(" ", "")
    print(f"  EMAIL_PASSWORD  : set, {len(clean)} characters")
    if "gmail" in cfg.EMAIL_HOST.lower() and len(clean) != 16:
        print("  ! Gmail App passwords are exactly 16 letters. Yours is not, so Gmail will reject it.")
        print("    Make a new one: Google Account > Security > 2-Step Verification > App passwords.")
        return False
    return True


def send_test(to: str, text: str) -> int:
    print(f"Sending a test e-mail to {mask_email(to)} ...")
    sent, reason = send_email_detailed(to, "AutoIntel AI test e-mail", text)
    print("  RESULT:", "DELIVERED - check the inbox (and the spam folder)." if sent else f"NOT delivered - {reason}")
    return 0 if sent else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Check e-mail delivery settings and send a test.")
    parser.add_argument("--email", help="send a real test e-mail to this address")
    parser.add_argument("--configured", action="store_true", help="send a test to every address in NOTIFY_EMAIL_TO")
    args = parser.parse_args()

    print("=" * 60)
    ok = check_email_settings()
    targets = email_override()
    print("  alerts go to    :", ", ".join(mask_email(t) for t in targets) if targets
          else "the customer's own address (NOTIFY_EMAIL_TO is not set)")
    print("=" * 60)

    code = 0
    if args.configured:
        if not targets:
            print("Nothing to test: set NOTIFY_EMAIL_TO in .env first.")
            return 3
        for addr in targets:
            code |= send_test(addr, "If you can read this, AutoIntel AI alerts reach this address.")
    if args.email:
        code |= send_test(args.email, "If you can read this, e-mail delivery from AutoIntel AI works.")
    if not args.email and not args.configured:
        print("Settings look OK on the surface." if ok else "Fix the points marked '!' above first.")
        print("To really test: python check_delivery.py --configured   (or --email you@gmail.com)")
    return code


if __name__ == "__main__":
    sys.exit(main())
