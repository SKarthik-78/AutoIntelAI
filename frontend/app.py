import sys
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = FRONTEND_DIR.parent

if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from pyside_dashboard import main as run_dashboard
except ImportError:
    from frontend.pyside_dashboard import main as run_dashboard


def main() -> int:
    """Launch the AutoIntel AI desktop dashboard."""
    return run_dashboard()


if __name__ == "__main__":
    sys.exit(main())