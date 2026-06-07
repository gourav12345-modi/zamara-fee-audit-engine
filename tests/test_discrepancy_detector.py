"""Unit tests for the discrepancy detection engine."""
import pytest
from unittest.mock import MagicMock

from app.services.discrepancy_detector import detect_discrepancy
from app.models import FeeType, DiscrepancyType


def _mock_transaction(amount=10000, currency="KES", is_cross_border=False):
    txn = MagicMock()
    txn.amount = amount
    txn.currency = currency
    txn.is_cross_border = is_cross_border
    return txn


def _mock_fee_record(actual_fee=150.0, currency="KES"):
    fee = MagicMock()
    fee.actual_fee = actual_fee
    fee.actual_fee_currency = currency
    return fee


def _mock_pricing_rule(
    id=1,
    fee_type=FeeType.PERCENTAGE,
    percentage=1.5,
    flat_fee=None,
    tiers=None,
    cross_border_markup=None,
):
    rule = MagicMock()
    rule.id = id
    rule.fee_type = fee_type
    rule.percentage = percentage
    rule.flat_fee = flat_fee
    rule.flat_fee_currency = "KES"
    rule.tiers = tiers
    rule.cross_border_markup = cross_border_markup
    return rule


class TestNoDiscrepancy:
    def test_exact_match(self):
        """No discrepancy when actual fee exactly matches expected."""
        txn = _mock_transaction(amount=10000)
        fee = _mock_fee_record(actual_fee=150.0)  # 1.5% of 10000
        rule = _mock_pricing_rule(percentage=1.5)

        result = detect_discrepancy(txn, fee, rule)
        assert result["is_flagged"] is False
        assert result["discrepancy_type"] == DiscrepancyType.NONE

    def test_within_tolerance(self):
        """No flag when difference is within tolerance."""
        txn = _mock_transaction(amount=10000)
        fee = _mock_fee_record(actual_fee=150.50)  # 0.50 off
        rule = _mock_pricing_rule(percentage=1.5)

        # tolerance_abs=1.0 should cover 0.50 difference
        result = detect_discrepancy(txn, fee, rule, tolerance_abs=1.0, tolerance_pct=0.005)
        assert result["is_flagged"] is False

    def test_at_tolerance_boundary(self):
        """Edge case: difference exactly at tolerance threshold."""
        txn = _mock_transaction(amount=10000)
        # Expected: 150.0, tolerance = max(1.0, 150*0.005) = max(1.0, 0.75) = 1.0
        fee = _mock_fee_record(actual_fee=151.0)  # Exactly 1.0 off
        rule = _mock_pricing_rule(percentage=1.5)

        result = detect_discrepancy(txn, fee, rule, tolerance_abs=1.0, tolerance_pct=0.005)
        assert result["is_flagged"] is False  # At threshold, not beyond


class TestOvercharged:
    def test_overcharged_percentage(self):
        """Flag when actual fee exceeds expected beyond tolerance."""
        txn = _mock_transaction(amount=10000)
        fee = _mock_fee_record(actual_fee=220.0)  # Way above 150
        rule = _mock_pricing_rule(percentage=1.5)

        result = detect_discrepancy(txn, fee, rule, tolerance_abs=0.01, tolerance_pct=0.005)
        assert result["is_flagged"] is True
        assert result["discrepancy_amount"] == pytest.approx(70.0, abs=0.01)
        assert result["discrepancy_type"] in (
            DiscrepancyType.OVERCHARGED_PERCENTAGE,
            DiscrepancyType.UNEXPECTED_FLAT_FEE,  # Could be categorized either way
        )

    def test_just_beyond_tolerance(self):
        """Flag when difference just exceeds tolerance."""
        txn = _mock_transaction(amount=10000)
        # Expected: 150.0, tolerance = max(0.01, 150*0.005) = max(0.01, 0.75) = 0.75
        fee = _mock_fee_record(actual_fee=151.0)  # 1.0 off, threshold is 0.75
        rule = _mock_pricing_rule(percentage=1.5)

        result = detect_discrepancy(txn, fee, rule, tolerance_abs=0.01, tolerance_pct=0.005)
        assert result["is_flagged"] is True


class TestUndercharged:
    def test_undercharged_percentage(self):
        """Flag when actual fee is less than expected beyond tolerance."""
        txn = _mock_transaction(amount=10000)
        fee = _mock_fee_record(actual_fee=100.0)  # Below expected 150
        rule = _mock_pricing_rule(percentage=1.5)

        result = detect_discrepancy(txn, fee, rule, tolerance_abs=0.01, tolerance_pct=0.005)
        assert result["is_flagged"] is True
        assert result["discrepancy_amount"] < 0  # Negative = undercharged
        assert result["discrepancy_type"] == DiscrepancyType.UNDERCHARGED_PERCENTAGE


class TestCrossBorderDiscrepancy:
    def test_incorrect_markup(self):
        """Detect incorrect cross-border markup."""
        txn = _mock_transaction(amount=1000, currency="USD", is_cross_border=True)
        # Expected: 2% base + 1.8% markup = 38.0
        # Actual: 2% base + 3.2% markup = 52.0
        fee = _mock_fee_record(actual_fee=52.0, currency="USD")
        rule = _mock_pricing_rule(percentage=2.0, cross_border_markup=1.8)

        result = detect_discrepancy(txn, fee, rule, tolerance_abs=0.01, tolerance_pct=0.005)
        assert result["is_flagged"] is True
        assert result["discrepancy_amount"] == pytest.approx(14.0, abs=0.01)


class TestDetailsStructure:
    def test_details_included(self):
        """Verify the details dict contains expected keys."""
        txn = _mock_transaction(amount=10000)
        fee = _mock_fee_record(actual_fee=220.0)
        rule = _mock_pricing_rule(percentage=1.5)

        result = detect_discrepancy(txn, fee, rule, tolerance_abs=0.01, tolerance_pct=0.005)
        assert "details" in result
        details = result["details"]
        assert "base_fee" in details
        assert "total_expected" in details
        assert "actual_fee" in details
        assert "reason" in details

    def test_pricing_rule_id_returned(self):
        txn = _mock_transaction(amount=10000)
        fee = _mock_fee_record(actual_fee=150.0)
        rule = _mock_pricing_rule(id=42, percentage=1.5)

        result = detect_discrepancy(txn, fee, rule)
        assert result["pricing_rule_id"] == 42
