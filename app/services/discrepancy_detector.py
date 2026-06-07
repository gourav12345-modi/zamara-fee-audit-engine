"""Discrepancy detection — compares expected vs actual fees and categorizes mismatches."""

from datetime import datetime
from sqlalchemy.orm import Session, joinedload

from app.models import (
    Transaction, FeeRecord, PricingRule, AuditResult,
    FeeType, DiscrepancyType,
)
from app.config import settings
from app.utils.currency import get_usd_equivalent
from app.services.fee_calculator import find_matching_pricing_rule, calculate_expected_fee


def detect_discrepancy(
    transaction: Transaction,
    fee_record: FeeRecord,
    pricing_rule: PricingRule,
    tolerance_abs: float = None,
    tolerance_pct: float = None,
) -> dict:
    """Compare expected vs actual fee and categorize any discrepancy.

    Args:
        transaction: The transaction being audited.
        fee_record: The actual fee charged by the processor.
        pricing_rule: The contractual pricing rule that should apply.
        tolerance_abs: Absolute tolerance in currency units (default from config).
        tolerance_pct: Percentage tolerance as a decimal (default from config).

    Returns:
        dict with expected_fee, actual_fee, discrepancy_amount,
        discrepancy_type, is_flagged, and details breakdown.
    """
    if tolerance_abs is None:
        tolerance_abs = settings.TOLERANCE_ABSOLUTE
    if tolerance_pct is None:
        tolerance_pct = settings.TOLERANCE_PERCENTAGE

    # Calculate expected fee
    fee_breakdown = calculate_expected_fee(transaction, pricing_rule)
    expected_fee = fee_breakdown["total_expected_fee"]
    actual_fee = fee_record.actual_fee

    # Calculate discrepancy
    discrepancy = round(actual_fee - expected_fee, 4)
    abs_discrepancy = abs(discrepancy)

    # Determine tolerance threshold
    threshold = max(tolerance_abs, expected_fee * tolerance_pct)

    # Default: no discrepancy
    discrepancy_type = DiscrepancyType.NONE
    is_flagged = False
    reason = "Fee matches expected amount within tolerance"

    if abs_discrepancy > threshold:
        is_flagged = True
        discrepancy_type = _categorize_discrepancy(
            transaction, pricing_rule, fee_breakdown, actual_fee, expected_fee, discrepancy
        )
        reason = _build_reason(discrepancy_type, expected_fee, actual_fee, discrepancy, pricing_rule)

    # Build details
    details = {
        "base_fee": fee_breakdown["base_fee"],
        "cross_border_fee": fee_breakdown["cross_border_fee"],
        "total_expected": expected_fee,
        "actual_fee": actual_fee,
        "fee_type_applied": fee_breakdown["fee_type_applied"],
        "calculation": fee_breakdown["calculation_details"],
        "tolerance_threshold": round(threshold, 4),
        "reason": reason,
    }

    # USD equivalent for financial impact
    discrepancy_usd = get_usd_equivalent(discrepancy, transaction.currency)

    return {
        "expected_fee": expected_fee,
        "actual_fee": actual_fee,
        "discrepancy_amount": discrepancy,
        "discrepancy_amount_usd": discrepancy_usd,
        "discrepancy_type": discrepancy_type,
        "is_flagged": is_flagged,
        "details": details,
        "pricing_rule_id": pricing_rule.id,
    }


def _categorize_discrepancy(
    transaction, pricing_rule, fee_breakdown, actual_fee, expected_fee, diff
) -> DiscrepancyType:
    """Determine the specific type of fee discrepancy."""
    fee_type = pricing_rule.fee_type

    # Cross-border markup issue
    if transaction.is_cross_border and pricing_rule.cross_border_markup:
        # Check if the base fee is correct but cross-border component is wrong
        base_fee = fee_breakdown["base_fee"]
        expected_cross_border = fee_breakdown["cross_border_fee"]
        implied_cross_border = actual_fee - base_fee
        if abs(implied_cross_border - expected_cross_border) > abs(actual_fee - expected_fee) * 0.3:
            return DiscrepancyType.INCORRECT_CROSS_BORDER_MARKUP

    # Tiered pricing — wrong tier
    if fee_type == FeeType.TIERED:
        return DiscrepancyType.INCORRECT_TIERED_RATE

    # Unexpected flat fee: expected percentage-only but actual has extra flat component
    if fee_type == FeeType.PERCENTAGE:
        # Check if actual fee looks like percentage + flat
        expected_pct = pricing_rule.percentage or 0
        implied_pct_component = transaction.amount * (expected_pct / 100)
        remainder = actual_fee - implied_pct_component
        # If there's a suspiciously round remainder, it might be an unexpected flat fee
        if remainder > 0 and abs(remainder - round(remainder)) < 0.01:
            return DiscrepancyType.UNEXPECTED_FLAT_FEE

    # Generic overcharge / undercharge
    if diff > 0:
        return DiscrepancyType.OVERCHARGED_PERCENTAGE
    else:
        return DiscrepancyType.UNDERCHARGED_PERCENTAGE


def _build_reason(discrepancy_type, expected_fee, actual_fee, diff, pricing_rule) -> str:
    """Build a human-readable reason string for the discrepancy."""
    reasons = {
        DiscrepancyType.OVERCHARGED_PERCENTAGE: (
            f"Overcharged by {abs(diff):.2f}: expected {expected_fee:.2f} but charged {actual_fee:.2f}"
        ),
        DiscrepancyType.UNDERCHARGED_PERCENTAGE: (
            f"Undercharged by {abs(diff):.2f}: expected {expected_fee:.2f} but charged {actual_fee:.2f}"
        ),
        DiscrepancyType.UNEXPECTED_FLAT_FEE: (
            f"Unexpected flat fee component detected: expected {expected_fee:.2f} (percentage only) "
            f"but charged {actual_fee:.2f}"
        ),
        DiscrepancyType.INCORRECT_CROSS_BORDER_MARKUP: (
            f"Cross-border markup incorrect: expected {expected_fee:.2f} "
            f"(with {pricing_rule.cross_border_markup}% markup) but charged {actual_fee:.2f}"
        ),
        DiscrepancyType.INCORRECT_TIERED_RATE: (
            f"Wrong tiered rate applied: expected {expected_fee:.2f} but charged {actual_fee:.2f}"
        ),
    }
    return reasons.get(
        discrepancy_type,
        f"Fee mismatch: expected {expected_fee:.2f}, actual {actual_fee:.2f}",
    )


def run_full_audit(db: Session) -> dict:
    """Run a complete fee audit on all transactions.

    For each transaction with a fee record:
    1. Find the matching pricing rule.
    2. Calculate the expected fee.
    3. Detect any discrepancy.
    4. Store the AuditResult.

    Returns:
        dict with transactions_audited and discrepancies_found counts.
    """
    transactions = (
        db.query(Transaction)
        .options(joinedload(Transaction.fee_record))
        .all()
    )

    audited = 0
    flagged = 0

    for txn in transactions:
        if not txn.fee_record:
            continue

        # Find matching pricing rule
        rule = find_matching_pricing_rule(db, txn)
        if rule is None:
            # No rule found — create an audit result noting this
            audit_result = AuditResult(
                transaction_id=txn.id,
                pricing_rule_id=None,
                expected_fee=0.0,
                actual_fee=txn.fee_record.actual_fee,
                discrepancy_amount=txn.fee_record.actual_fee,
                discrepancy_amount_usd=get_usd_equivalent(
                    txn.fee_record.actual_fee, txn.currency
                ),
                discrepancy_type=DiscrepancyType.OVERCHARGED_PERCENTAGE,
                is_flagged=True,
                details={"reason": "No matching pricing rule found for this transaction"},
                audited_at=datetime.utcnow(),
            )
            db.add(audit_result)
            audited += 1
            flagged += 1
            continue

        # Detect discrepancy
        result = detect_discrepancy(txn, txn.fee_record, rule)

        audit_result = AuditResult(
            transaction_id=txn.id,
            pricing_rule_id=result["pricing_rule_id"],
            expected_fee=result["expected_fee"],
            actual_fee=result["actual_fee"],
            discrepancy_amount=result["discrepancy_amount"],
            discrepancy_amount_usd=result["discrepancy_amount_usd"],
            discrepancy_type=result["discrepancy_type"],
            is_flagged=result["is_flagged"],
            details=result["details"],
            audited_at=datetime.utcnow(),
        )
        db.add(audit_result)

        audited += 1
        if result["is_flagged"]:
            flagged += 1

    db.commit()

    return {
        "transactions_audited": audited,
        "discrepancies_found": flagged,
    }
