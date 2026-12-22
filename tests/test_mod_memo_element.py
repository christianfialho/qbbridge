"""
Pure-Python checks for the memo element used in *Mod line requests.

A falsy check (rather than `is not None`) made new_memo="" a silent no-op,
so a caller could never clear a line memo (M2.1.8 quirk). mod_memo_element()
distinguishes None (omit the element, leave memo unchanged) from "" (emit an
empty <Memo/>, which clears it).
"""

from qbbridge_mcp.qbxml import mod_memo_element


def test_none_omits_memo_element():
    assert mod_memo_element(None) == ""


def test_empty_string_emits_empty_memo_element():
    assert mod_memo_element("") == "<Memo></Memo>"


def test_nonempty_memo_is_escaped():
    assert mod_memo_element("P&G refund") == "<Memo>P&amp;G refund</Memo>"
