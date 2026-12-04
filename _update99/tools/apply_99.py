"""AutoIntel AI - final update, applied one change at a time and undone automatically if anything fails.

For every change: back up the file, apply it, run a quick check; if the check fails the file is put back.
At the end the whole test suite runs (skip with --quick); if it fails, every change is rolled back.
Existing files are only patched at exact anchors, never replaced. Safe to run twice.

  python tools/apply_99.py            apply + full test run
  python tools/apply_99.py --quick    apply + quick checks only
  python tools/apply_99.py --undo     put back the newest backup
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]      # the _update99 folder shipped with this update
ROOT = PKG.parent                              # the project folder
BACKUP_ROOT = ROOT / "_backup_99"
IGNORE = ["--ignore=_update99", "--ignore=_backup_99", "--ignore=_to_delete_after_demo"]


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="")


# ----------------------------------------------------------------------------- patches (text -> text or None)
def p_web_wake(src: str):
    if "render_web_wake" in src:
        return "done"
    key = 'typed_question = st.chat_input("Ask about battery, engine, service, mileage...")'
    lines = src.split("\n")
    for i, ln in enumerate(lines):
        if key in ln:
            pad = ln[: len(ln) - len(ln.lstrip())]
            lines[i + 1:i + 1] = [f"{pad}try:", f"{pad}    from frontend.web_wake import render_web_wake",
                                  f"{pad}    render_web_wake()", f"{pad}except Exception:", f"{pad}    pass"]
            return "\n".join(lines)
    return None


PIPER_HELPER = '''def _piper_speak(text: str) -> bool:
    """Neural offline voice (Piper). False when Piper is not installed, so pyttsx3 is used as before."""
    import os
    import subprocess
    import tempfile

    exe = os.getenv("PIPER_EXE", r"C:\\piper\\piper.exe")
    model = os.getenv("PIPER_MODEL", r"C:\\piper\\en_US-lessac-medium.onnx")
    if not text or not (os.path.isfile(exe) and os.path.isfile(model)):
        return False
    wav = os.path.join(tempfile.gettempdir(), "autointel_tts.wav")
    try:
        subprocess.run([exe, "--model", model, "--output_file", wav], input=text.encode("utf-8"),
                       check=True, capture_output=True, timeout=60)
        import winsound
        winsound.PlaySound(wav, winsound.SND_FILENAME)
        return True
    except Exception:
        return False


'''


def p_piper(src: str):
    if "_piper_speak" in src:
        return "done"
    if "def text_to_speech(" not in src or "    if pyttsx3 is None:" not in src:
        return None
    src = src.replace("def text_to_speech(", PIPER_HELPER + "def text_to_speech(", 1)
    return src.replace("    if pyttsx3 is None:", "    if _piper_speak(spoken):\n        return\n    if pyttsx3 is None:", 1)


def p_settings(src: str):
    if "frontend.desktop_settings" in src:
        return "done"
    m = re.search(r"    def on_nav_settings\(self\) -> None:\n", src)
    if not m or "QMessageBox.information(" not in src[m.end():m.end() + 200]:
        return None
    new = ("    def on_nav_settings(self) -> None:\n"
           "        try:\n"
           "            from frontend.desktop_settings import SettingsDialog\n"
           "            if SettingsDialog is not None:\n"
           "                SettingsDialog(self).exec()\n"
           "                return\n"
           "        except Exception:\n"
           "            pass\n")
    return src[:m.start()] + new + src[m.end():]


def p_requirements(src: str):
    if re.search(r"(?im)^\s*pypdf\b", src):
        return "done"
    return src.rstrip("\n") + "\npypdf\n"


def p_dev_requirements(src: str):
    if re.search(r"(?im)^\s*ruff\b", src):
        return "done"
    return src.rstrip("\n") + "\nruff\n"


def p_gitignore(src: str):
    need = [x for x in ("_backup_99/", "_to_delete_after_demo/", "data/desktop_settings.json") if x not in src]
    return src.rstrip("\n") + "\n" + "\n".join(need) + "\n" if need else "done"


# ----------------------------------------------------------------------------- steps
class Step:
    def __init__(self, name, target, patch=None, copy_from=None, optional_file=False):
        self.name, self.target, self.patch, self.copy_from, self.optional_file = name, target, patch, copy_from, optional_file


STEPS = [
    Step("Browser wake word (\"Hey AutoIntel\") files", "frontend/web_wake.py", copy_from="frontend/web_wake.py"),
    Step("Wire wake word into the AI Assistant page", "frontend/dashboard.py", patch=p_web_wake),
    Step("Piper neural voice (falls back to current voice)", "voice/text_to_speech.py", patch=p_piper),
    Step("Desktop settings panel code", "frontend/desktop_settings.py", copy_from="frontend/desktop_settings.py"),
    Step("Open the settings panel from the desktop Settings button", "frontend/pyside_dashboard.py", patch=p_settings),
    Step("Service manual PDF for the assistant (RAG)", "rag/AutoIntel_RAG_Files/manuals/AutoIntel_Service_Manual.pdf",
         copy_from="rag/AutoIntel_RAG_Files/manuals/AutoIntel_Service_Manual.pdf"),
    Step("New tests", "tests/test_99_extras.py", copy_from="tests/test_99_extras.src"),
    Step("Install helper for Piper", "tools/install_piper.bat", copy_from="tools/install_piper.bat"),
    Step("pypdf in requirements", "requirements.txt", patch=p_requirements, optional_file=True),
    Step("ruff in dev requirements", "requirements-dev.txt", patch=p_dev_requirements, optional_file=True),
    Step(".gitignore tidy", ".gitignore", patch=p_gitignore, optional_file=True),
]


def run(cmd, timeout=3600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, timeout=timeout)


def quick_check(changed: Path) -> tuple[bool, str]:
    if changed.suffix == ".py":
        r = run([sys.executable, "-m", "py_compile", str(changed)])
        if r.returncode:
            return False, r.stderr.strip()[-600:]
    tests = [t for t in ("tests/test_99_extras.py", "tests/test_extras.py", "tests/test_final_features.py")
             if (ROOT / t).exists()]
    if not tests:
        return True, ""
    r = run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *IGNORE, *tests])
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-1500:]


def undo(backup: Path) -> None:
    for f in sorted(backup.rglob("*")):
        if f.is_file() and f.name != "_created.txt":
            dest = ROOT / f.relative_to(backup)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)
    created = backup / "_created.txt"
    if created.exists():
        for rel in created.read_text(encoding="utf-8").split("\n"):
            if rel.strip() and (ROOT / rel).is_file():
                (ROOT / rel).unlink()


def main() -> int:
    args = sys.argv[1:]
    if "--undo" in args:
        backups = sorted(BACKUP_ROOT.glob("*")) if BACKUP_ROOT.exists() else []
        if not backups:
            print("No backup found."); return 1
        undo(backups[-1]); print(f"Restored from {backups[-1].name}"); return 0

    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = BACKUP_ROOT / stamp
    created: list[str] = []
    applied: list[tuple[Step, Path | None, bool]] = []
    print(f"Project: {ROOT}\nBackup : {backup}\n")

    for step in STEPS:
        target = ROOT / step.target
        existed = target.exists()
        if step.patch and not existed:
            print(f"  skip   {step.name}: {step.target} not found" if not step.optional_file
                  else f"  skip   {step.name}: no {step.target} in this project")
            continue
        if step.copy_from:
            if existed and target.read_bytes() == (PKG / step.copy_from).read_bytes():
                print(f"  done   {step.name} (already applied)"); continue
            if existed and step.target.startswith(("frontend/", "voice/", "rag/AutoIntel_RAG_Files/rag_pipeline")) and \
               not step.target.endswith(("web_wake.py", "desktop_settings.py")):
                print(f"  skip   {step.name}: would overwrite an existing file"); continue
            new_bytes = (PKG / step.copy_from).read_bytes()
        else:
            raw = target.read_bytes()
            crlf = b"\r\n" in raw            # keep the file's own line endings
            old = raw.decode("utf-8").replace("\r\n", "\n")
            result = step.patch(old)
            if result == "done":
                print(f"  done   {step.name} (already applied)"); continue
            if result is None:
                print(f"  skip   {step.name}: expected text not found in {step.target} (left unchanged)"); continue
            new_bytes = (result.replace("\n", "\r\n") if crlf else result).encode("utf-8")

        if existed:
            b = backup / step.target
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, b)
        else:
            created.append(step.target)
            backup.mkdir(parents=True, exist_ok=True)
            (backup / "_created.txt").write_text("\n".join(created), encoding="utf-8")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(new_bytes)

        ok, out = quick_check(target)
        if ok:
            print(f"  ok     {step.name}")
            applied.append((step, target, existed))
        else:
            print(f"  FAILED {step.name} -> change undone\n{out}\n")
            if existed:
                shutil.copy2(backup / step.target, target)
            else:
                target.unlink(missing_ok=True)
                created.remove(step.target)
                (backup / "_created.txt").write_text("\n".join(created), encoding="utf-8")

    if not applied:
        print("\nNothing needed changing."); return 0

    if "--quick" not in args:
        print("\nRunning the full test suite (about 5-10 minutes)...")
        r = run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *IGNORE])
        print((r.stdout + r.stderr).strip()[-1200:])
        if r.returncode != 0:
            undo(backup)
            print("\nTests failed, so EVERY change was rolled back. Your project is as it was before.")
            return 2
    print(f"\nDone: {len(applied)} change(s) applied. Undo any time with: python tools/apply_99.py --undo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
