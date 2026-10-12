import smtplib, socket, ssl, sys
sys.path.insert(0, ".")
from backend.config import EMAIL_ADDRESS, EMAIL_PASSWORD, EMAIL_HOST, EMAIL_PORT

print("host:", EMAIL_HOST, "port:", EMAIL_PORT, "user:", EMAIL_ADDRESS,
      "| password length:", len(EMAIL_PASSWORD.replace(" ", "")), "(Gmail App password = 16)")
ip = socket.getaddrinfo(EMAIL_HOST, 587, socket.AF_INET)[0][4][0]
pw = EMAIL_PASSWORD.replace(" ", "")

def step(name, fn):
    try:
        r = fn(); print("OK  ", name); return r
    except Exception as e:
        print("FAIL", name, "->", type(e).__name__, e); return None

print("\n--- Port 587 (STARTTLS) ---")
s = step("connect", lambda: smtplib.SMTP(ip, 587, timeout=20))
if s:
    step("ehlo", s.ehlo)
    if step("starttls", s.starttls):
        step("ehlo after TLS", s.ehlo)
        step("login", lambda: s.login(EMAIL_ADDRESS, pw))
    try: s.close()
    except Exception: pass

print("\n--- Port 465 (SSL) ---")
c = ssl.create_default_context()
c.check_hostname = False; c.verify_mode = ssl.CERT_NONE
s2 = step("SSL connect", lambda: smtplib.SMTP_SSL(ip, 465, timeout=20, context=c))
if s2:
    step("login", lambda: s2.login(EMAIL_ADDRESS, pw))
    try: s2.close()
    except Exception: pass
print("\nDone.")