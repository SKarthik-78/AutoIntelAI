"""Remove the 'Add Customer' tab from Customer Management (frontend/customer.py). The sidebar's Add Customer page stays.
Edits the file in place (a .bak copy is kept), is safe to run twice, and refuses to touch anything it does not recognise.
Usage:  python tools/remove_add_customer_tab.py [path/to/customer.py]"""
import re
import shutil
import sys
from pathlib import Path

TABS_OLD = re.compile(r'tab_view, tab_add, tab_edit = st\.tabs\(\[\s*(":material/assignment: Customer List"), ":material/add: Add Customer", (":material/settings: Manage Record")\s*\]\)')
TABS_NEW = r'tab_view, tab_edit = st.tabs([\1, \2])'
BLOCK = re.compile(r'^    with tab_add:\n.*?(?=^    with tab_edit:\n)', re.S | re.M)


def patch(text: str):
    if "tab_add" not in text:
        return text, False
    new, n1 = TABS_OLD.subn(TABS_NEW, text)
    new, n2 = BLOCK.subn("", new)
    if n1 != 1 or n2 != 1 or "tab_add" in new:
        raise SystemExit("customer.py looks different from what this tool expects - nothing was changed.")
    return new, True


def main(argv):
    path = Path(argv[1] if len(argv) > 1 else Path(__file__).resolve().parents[1] / "frontend" / "customer.py")
    if not path.exists():
        raise SystemExit(f"{path} not found")
    new, changed = patch(path.read_text(encoding="utf-8"))
    if not changed:
        print("Already done - there is no Add Customer tab in Customer Management.")
        return 0
    compile(new, str(path), "exec")                      # never write a file that does not parse
    shutil.copyfile(path, str(path) + ".bak")
    path.write_text(new, encoding="utf-8")
    print(f"Removed the Add Customer tab from {path} (backup: {path.name}.bak).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
