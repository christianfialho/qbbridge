"""
Pure-Python checks for header payee/refnum arg validation on Deposit adds.

DepositAdd has no header-level PayeeEntityRef or RefNumber: passing either
to QuickBooks fails with a bare 0x80040400 COM parse error. The builder now
rejects these args with an explicit error instead. These tests build the XML
only and never touch QuickBooks.
"""

import pytest

from qbbridge_mcp.qbxml import TxnLine, build_add_request


def _deposit_lines():
    return [TxnLine(account="Sales", amount=10.0)]


def test_deposit_with_header_payee_is_rejected():
    with pytest.raises(ValueError) as e:
        build_add_request(
            "Deposit", 1, account="Bank", txn_date="2026-12-01",
            lines=_deposit_lines(), payee="Acme Corp",
        )
    assert "payee" in str(e.value)
    assert "0x80040400" in str(e.value)


def test_deposit_with_header_refnum_is_rejected():
    with pytest.raises(ValueError) as e:
        build_add_request(
            "Deposit", 1, account="Bank", txn_date="2026-12-01",
            lines=_deposit_lines(), refnum="DEP-001",
        )
    assert "refnum" in str(e.value)


def test_deposit_without_payee_refnum_still_builds():
    xml = build_add_request(
        "Deposit", 1, account="Bank", txn_date="2026-12-01",
        lines=_deposit_lines(),
    )
    assert "<PayeeEntityRef>" not in xml
    assert "<RefNumber>" not in xml
    assert "<DepositLineAdd>" in xml


def test_check_still_accepts_header_payee_and_refnum():
    xml = build_add_request(
        "Check", 1, account="Bank", txn_date="2026-12-01",
        lines=[TxnLine(account="Expense", amount=5.0)],
        payee="Acme Corp", refnum="101",
    )
    assert "<PayeeEntityRef><FullName>Acme Corp</FullName></PayeeEntityRef>" in xml
    assert "<RefNumber>101</RefNumber>" in xml
