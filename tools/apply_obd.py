"""AutoIntel AI - OBD-II live stream update, applied one change at a time and undone automatically if anything fails.

For every change: back up the file, apply it, run a quick check; if the check fails the file is put back.
At the end the whole test suite runs (skip with --quick); if it fails, every change is rolled back.
Existing files are only patched at exact anchors, never replaced. Safe to run twice.

  python _update_obd/tools/apply_obd.py            apply + full test run
  python _update_obd/tools/apply_obd.py --quick    apply + quick checks only
  python _update_obd/tools/apply_obd.py --undo     put back the newest backup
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
BACKUP_ROOT = ROOT / "_backup_obd"
IGNORE = ["--ignore=_update_obd", "--ignore=_backup_obd", "--ignore=_update_retrain", "--ignore=_backup_retrain", "--ignore=_backup_99", "--ignore=_update99", "--ignore=_to_delete_after_demo"]


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="")


# ----------------------------------------------------------------------------- patches (text -> text or None)
def p_optional_reqs(src: str):
    import re as _re
    return "done" if _re.search(r"(?im)^\s*obd\b", src) else src.rstrip("\n") + "\nobd\n"


# ----------------------------------------------------------------------------- steps
class Step:
    def __init__(self, name, target, patch=None, copy_from=None, optional_file=False):
        self.name, self.target, self.patch, self.copy_from, self.optional_file = name, target, patch, copy_from, optional_file


STEPS = [
    Step("OBD-II live stream tool", "tools/obd_stream.py", copy_from="tools/obd_stream.py"),
    Step("Tests for the OBD-II tool", "tests/test_obd_stream.py", copy_from="tests/test_obd_stream.src"),
    Step("obd library in optional requirements", "requirements-optional.txt", patch=p_optional_reqs, optional_file=True),
]


def run(cmd, timeout=3600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, timeout=timeout)


def quick_check(changed: Path) -> tuple[bool, str]:
    if changed.suffix == ".py":
        r = run([sys.executable, "-m", "py_compile", str(changed)])
        if r.returncode:
            return False, r.stderr.strip()[-600:]
    tests = [t for t in ("tests/test_obd_stream.py", "tests/test_99_extras.py", "tests/test_extras.py", "tests/test_final_features.py")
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
            if existed and step.target.startswith(("backend/", "frontend/", "voice/", "tools/")):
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
    print(f"\nDone: {len(applied)} change(s) applied. Undo any time with: python _update_obd/tools/apply_obd.py --undo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
