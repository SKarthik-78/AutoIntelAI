"""tools/cleanup_after_demo.py - make the project safe again after the faculty demo.

What it does (nothing is permanently deleted):
  1. sets DEMO_LOGIN=0 in .env, so every customer needs their password again;
  2. moves backend/backfill_login_accounts.py and any database backup files (names containing "backup", or ending in
     .bak) into the folder _to_delete_after_demo/ - delete that folder yourself when you are sure;
  3. never touches the live database (database/autointel.db) or any other file.

Run it with --apply to do it; without --apply it only shows what it WOULD do:
    python tools\\cleanup_after_demo.py            (preview)
    python tools\\cleanup_after_demo.py --apply
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path
from typing import List, Tuple

HOLD = "_to_delete_after_demo"
LIVE_DB_NAMES = {"autointel.db"}


def set_env_flag(env_path: Path, key: str, value: str, apply: bool) -> str:
    """Set KEY=value in a .env file, keeping every other line (and the file's line endings). Returns what happened."""
    if not env_path.exists():
        return f"{env_path.name} does not exist - nothing to change."
    raw = env_path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    pattern = re.compile(rf"^[ \t]*{re.escape(key)}[ \t]*=[^\r\n]*(?=\r?\n|\Z)", re.MULTILINE)
    if pattern.search(raw):
        if all(m.group(0).strip() == f"{key}={value}" for m in pattern.finditer(raw)):
            return f"{key}={value} is already set."
        new = pattern.sub(f"{key}={value}", raw)
    else:
        new = raw + ("" if raw.endswith(("\n", "\r")) or not raw else newline) + f"{key}={value}{newline}"
    if apply:
        env_path.write_bytes(new.encode("utf-8"))
    return f"{key} set to {value}."


def find_leftovers(root: Path) -> List[Path]:
    found: List[Path] = []
    script = root / "backend" / "backfill_login_accounts.py"
    if script.exists():
        found.append(script)
    db_dir = root / "database"
    if db_dir.is_dir():
        for p in sorted(db_dir.iterdir()):
            name = p.name.lower()
            if p.is_file() and name not in LIVE_DB_NAMES and ("backup" in name or name.endswith(".bak")):
                found.append(p)
    return found


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="really do it (default: only show)")
    ap.add_argument("--project", default=str(Path(__file__).resolve().parent.parent))
    a = ap.parse_args(argv)
    root = Path(a.project)
    mode = "DOING IT" if a.apply else "PREVIEW (nothing changed; add --apply to do it)"
    print(f"Project: {root}\nMode   : {mode}\n")
    print("1.", set_env_flag(root / ".env", "DEMO_LOGIN", "0", a.apply))
    moves: List[Tuple[Path, Path]] = []
    for p in find_leftovers(root):
        moves.append((p, root / HOLD / p.relative_to(root)))
    if not moves:
        print("2. No backfill script or database backups found.")
    for src, dst in moves:
        print(f"2. {'Moving' if a.apply else 'Would move'}: {src.relative_to(root)}  ->  {dst.relative_to(root)}")
        if a.apply:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                dst = dst.with_name(dst.stem + "_old" + dst.suffix)
            shutil.move(str(src), str(dst))
    print("\nLive database left untouched: database/autointel.db")
    if a.apply:
        print("Done. Restart the API so DEMO_LOGIN=0 takes effect. Delete the folder "
              f"{HOLD} yourself when you no longer need it (and keep it out of git).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
