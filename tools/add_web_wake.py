"""Adds the hands-free toggle to the AI Assistant page of frontend/dashboard.py (safe to run twice)."""
import pathlib, sys

p = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "frontend/dashboard.py")
src = p.read_text(encoding="utf-8")
if "render_web_wake" in src:
    print("already added"); sys.exit(0)
key = 'typed_question = st.chat_input("Ask about battery, engine, service, mileage...")'
lines = src.split("\n")
for i, ln in enumerate(lines):
    if key in ln:
        pad = ln[: len(ln) - len(ln.lstrip())]
        add = [f"{pad}try:", f"{pad}    from frontend.web_wake import render_web_wake", f"{pad}    render_web_wake()",
               f"{pad}except Exception:", f"{pad}    pass"]
        lines[i + 1:i + 1] = add
        p.write_text("\n".join(lines), encoding="utf-8"); print("added"); break
else:
    print("assistant input not found; nothing changed")
