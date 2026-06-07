"""Unit tests for the fee calculation engine."""
import pytest
from unittest.mock import MagicMock

from app.services.fee_calculator import calculate_expected_fee
from app.models import FeeType


def _mock_transaction(amount=10000, currency="KES", is_cross_border=False):
    txn = MagicMock()
    txn.amount = amount
    txn.currency = currency
    txn.is_cross_border = is_cross_border
    return txn


def _mock_pricing_rule(
    fee_type=FeeType.PERCENTAGE,
    percentage=None,
    flat_fee=None,
    flat_fee_currency="KES",
    tiers=None,
    cross_border_markup=None,
):
    rule = MagicMock()
    rule.fee_type = fee_type
    rule.percentage = percentage
    rule.flat_fee = flat_fee
    rule.flat_fee_currency = flat_fee_currency
    rule.tiers = tiers
    rule.cross_border_markup = cross_border_markup
    return rule


class TestPercentageFee:
    def test_basic_percentage(self):
        txn = _mock_transaction(amount=10000)
        rule = _mock_pricing_rule(fee_type=FeeType.PERCENTAGE, percentage=1.5)
        result = calculate_expected_fee(txn, rule)
        assert result["base_fee"] == 150.0
        assert result["total_expected_fee"] == 150.0

    def test_percentage_small_amount(self):
        txn = _mock_transaction(amount=500)
        rule = _mock_pricing_rule(fee_type=FeeType.PERCENTAGE, percentage=1.5)
        result = calculate_expected_fee(txn, rule)
        assert result["base_fee"] == 7.5

    def test_percentage_large_amount(self):
        txn = _mock_transaction(amount=500000)
        rule = _mock_pricing_rule(fee_type=FeeType.PERCENTAGE, percentage=1.5)
        result = calculate_expected_fee(txn, rule)
        assert result["base_fee"] == 7500.0


class TestFlatFee:
    def test_flat_fee_small_amount(self):
        txn = _mock_transaction(amount=500)
        rule = _mock_pricing_rule(fee_type=FeeType.FLAT, flat_fee=50.0)
        result = calculate_expected_fee(txn, rule)
        assert result["base_fee"] == 50.0

    def test_flat_fee_large_amount(self):
        """Flat fee should be the same regardless of amount."""
        txn = _mock_transaction(amount=500000)
        rule = _mock_pricing_rule(fee_type=FeeType.FLAT, flat_fee=50.0)
        result = calculate_expected_fee(txn, rule)
        assert result["base_fee"] == 50.0
        assert result["total_expected_fee"] == 50.0


class TestPercentagePlusFlatFee:
    def test_percentage_plus_flat(self):
        txn = _mock_transaction(amount=5000)
        rule = _mock_pricing_rule(
            fee_type=FeeType.PERCENTAGE_PLUS_FLAT,
            percentage=2.9,
            flat_fee=30.0,
        )
        result = calculate_expected_fee(txn, rule)
        expected = 5000 * 0.029 + 30  # 145 + 30 = 175
        assert result["base_fee"] == expected
        assert result["total_expected_fee"] == expected

    def test_percentage_plus_flat_small(self):
        txn = _mock_transaction(amount=1000)
        rule = _mock_pricing_rule(
            fee_type=FeeType.PERCENTAGE_PLUS_FLAT,
            percentage=2.9,
            flat_fee=30.0,
        )
        result = calculate_expected_fee(txn, rule)
        expected = 1000 * 0.029 + 30  # 29 + 30 = 59
        assert result["base_fee"] == expected


class TestTieredFee:
    def _tiered_rule(self):
        return _mock_pricing_rule(
            fee_type=FeeType.TIERED,
            tiers=[
                {"min_amount": 0, "max_amount": 5000, "percentage": 2.5},
                {"min_amount": 5000, "max_amount": 50000, "percentage": 1.8},
                {"min_amount": 50000, "max_amount": None, "percentage": 1.2},
            ],
        )

    def test_low_tier(self):
        txn = _mock_transaction(amount=3000)
        result = calculate_expected_fee(txn, self._tiered_rule())
        assert result["base_fee"] == 3000 * 0.025  # 75.0

    def test_mid_tier(self):
        txn = _mock_transaction(amount=20000)
        result = calculate_expected_fee(txn, self._tiered_rule())
        assert result["base_fee"] == 20000 * 0.018  # 360.0

    def test_high_tier(self):
        txn = _mock_transaction(amount=100000)
        result = calculate_expected_fee(txn, self._tiered_rule())
        assert result["base_fee"] == 100000 * 0.012  # 1200.0

    def test_at_tier_boundary(self):
        """Amount exactly at tier boundary (5000) should fall into mid tier."""
        txn = _mock_transaction(amount=5000)
        result = calculate_expected_fee(txn, self._tiered_rule())
        # 5000 >= 5000 → mid tier at 1.8%
        assert result["base_fee"] == 5000 * 0.018  # 90.0

    def test_at_high_boundary(self):
        """Amount exactly at 50000 should fall into high tier."""
        txn = _mock_transaction(amount=50000)
        result = calculate_expected_fee(txn, self._tiered_rule())
        assert result["base_fee"] == 50000 * 0.012  # 600.0


class TestCrossBorderMarkup:
    def test_cross_border_adds_markup(self):
        txn = _mock_transaction(amount=1000, currency="USD", is_cross_border=True)
        rule = _mock_pricing_rule(
            fee_type=FeeType.PERCENTAGE,
            percentage=2.0,
            cross_border_markup=1.8,
        )
        result = calculate_expected_fee(txn, rule)
        assert result["base_fee"] == 20.0    # 2% of 1000
        assert result["cross_border_fee"] == 18.0   # 1.8% of 1000
        assert result["total_expected_fee"] == 38.0  # 20 + 18

    def test_no_cross_border_no_markup(self):
        """Domestic transactions should NOT include cross-border markup."""
        txn = _mock_transaction(amount=1000, currency="KES", is_cross_border=False)
        rule = _mock_pricing_rule(
            fee_type=FeeType.PERCENTAGE,
            percentage=2.0,
            cross_border_markup=1.8,
        )
        result = calculate_expected_fee(txn, rule)
        assert result["cross_border_fee"] == 0.0
        assert result["total_expected_fee"] == 20.0

    def test_cross_border_no_markup_defined(self):
        """Cross-border transaction but rule has no markup → no extra fee."""
        txn = _mock_transaction(amount=1000, currency="USD", is_cross_border=True)
        rule = _mock_pricing_rule(
            fee_type=FeeType.PERCENTAGE,
            percentage=2.0,
            cross_border_markup=None,
        )
        result = calculate_expected_fee(txn, rule)
        assert result["cross_border_fee"] == 0.0


class TestReturnStructure:
    def test_return_keys(self):
        txn = _mock_transaction(amount=1000)
        rule = _mock_pricing_rule(fee_type=FeeType.PERCENTAGE, percentage=1.5)
        result = calculate_expected_fee(txn, rule)
        assert "base_fee" in result
        assert "cross_border_fee" in result
        assert "total_expected_fee" in result
        assert "calculation_details" in result
        assert "fee_type_applied" in result

    def test_fee_type_in_result(self):
        txn = _mock_transaction(amount=1000)
        rule = _mock_pricing_rule(fee_type=FeeType.FLAT, flat_fee=50)
        result = calculate_expected_fee(txn, rule)
        assert result["fee_type_applied"] == "flat"
