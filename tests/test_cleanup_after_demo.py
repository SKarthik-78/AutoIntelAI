"""tests/test_cleanup_after_demo.py - the after-demo clean-up changes only what it says it changes."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import cleanup_after_demo as cad  # noqa: E402


def _project(tmp_path, env="SECRET_KEY=abc\r\nDEMO_LOGIN=1\r\nEMAIL_ADDRESS=a@b.com\r\n"):
    (tmp_path / "backend").mkdir()
    (tmp_path / "database").mkdir()
    (tmp_path / "backend" / "backfill_login_accounts.py").write_text("x")
    (tmp_path / "backend" / "main.py").write_text("keep")
    for name in ("autointel.db", "autointel_backup_2026.db", "old.bak", "autointel.db.backup"):
        (tmp_path / "database" / name).write_text(name)
    (tmp_path / ".env").write_bytes(env.encode())
    return tmp_path


def test_preview_changes_nothing(tmp_path):
    root = _project(tmp_path)
    before = (root / ".env").read_bytes()
    assert cad.main(["--project", str(root)]) == 0
    assert (root / ".env").read_bytes() == before
    assert (root / "backend" / "backfill_login_accounts.py").exists() and not (root / cad.HOLD).exists()


def test_apply_sets_the_flag_moves_backups_and_keeps_the_live_database(tmp_path):
    root = _project(tmp_path)
    assert cad.main(["--project", str(root), "--apply"]) == 0
    env = (root / ".env").read_bytes().decode()
    assert env == "SECRET_KEY=abc\r\nDEMO_LOGIN=0\r\nEMAIL_ADDRESS=a@b.com\r\n"            # other lines and CRLF untouched
    assert (root / "database" / "autointel.db").read_text() == "autointel.db"              # the live database is never touched
    assert (root / "backend" / "main.py").read_text() == "keep"
    held = {p.name for p in (root / cad.HOLD).rglob("*") if p.is_file()}
    assert held == {"backfill_login_accounts.py", "autointel_backup_2026.db", "old.bak", "autointel.db.backup"}
    assert not (root / "backend" / "backfill_login_accounts.py").exists()


def test_running_twice_is_safe_and_a_missing_flag_is_added(tmp_path):
    root = _project(tmp_path, env="SECRET_KEY=abc")
    assert cad.main(["--project", str(root), "--apply"]) == 0
    assert (root / ".env").read_text() == "SECRET_KEY=abc\nDEMO_LOGIN=0\n"
    assert cad.main(["--project", str(root), "--apply"]) == 0                                # nothing left to do, no error
    assert (root / ".env").read_text() == "SECRET_KEY=abc\nDEMO_LOGIN=0\n"


def test_no_env_file_is_not_an_error(tmp_path):
    (tmp_path / "backend").mkdir()
    assert cad.main(["--project", str(tmp_path), "--apply"]) == 0
    assert not (tmp_path / ".env").exists()


def test_a_missing_env_file_is_reported_not_created():
    msg = cad.set_env_flag(Path("/nonexistent/.env"), "DEMO_LOGIN", "0", apply=False)
    assert "does not exist" in msg
