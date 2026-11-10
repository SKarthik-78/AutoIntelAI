import importlib.util
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "tools" / "remove_add_customer_tab.py"
SAMPLE = '''def customer_page():
    tab_view, tab_add, tab_edit = st.tabs([":material/assignment: Customer List", ":material/add: Add Customer", ":material/settings: Manage Record"])

    with tab_view:
        x = 1

    with tab_add:
        st.markdown("### Add New Customer to Database")
        with st.form("f"):
            add_customer(1)

    with tab_edit:
        y = 2
'''


def _mod():
    spec = importlib.util.spec_from_file_location("rt", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_removes_tab_and_block_and_is_repeatable():
    m = _mod()
    new, changed = m.patch(SAMPLE)
    assert changed and "tab_add" not in new and "Add New Customer" not in new
    assert "tab_view, tab_edit = st.tabs" in new and "with tab_edit:" in new and "x = 1" in new
    compile(new, "x", "exec")
    assert m.patch(new) == (new, False)


def test_unknown_layout_is_refused():
    with pytest.raises(SystemExit):
        _mod().patch("tab_add = 1\n")
