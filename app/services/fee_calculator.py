"""Fee calculation engine — computes expected fees based on pricing rules."""

from typing import Optional
from sqlalchemy.orm import Session

from app.models import Transaction, PricingRule, FeeType


def find_matching_pricing_rule(
    db: Session, transaction: Transaction
) -> Optional[PricingRule]:
    """Find the best-matching pricing rule for a transaction.

    Priority:
    1. Exact currency match over NULL (currency-agnostic) rules
    2. Amount within min_amount/max_amount range
    3. Effective date range covers the transaction timestamp
    """
    query = (
        db.query(PricingRule)
        .filter(PricingRule.processor_id == transaction.processor_id)
        .filter(PricingRule.payment_method == transaction.payment_method)
    )

    candidates = query.all()
    if not candidates:
        return None

    best_rule = None
    best_score = -1

    for rule in candidates:
        score = 0

        # Currency match: exact match > NULL
        if rule.currency is not None:
            if rule.currency.upper() == transaction.currency.upper():
                score += 10
            else:
                continue  # Currency mismatch — skip
        # rule.currency is NULL → applies to all currencies (score stays 0)

        # Amount range check
        if rule.min_amount is not None and transaction.amount < rule.min_amount:
            continue
        if rule.max_amount is not None and transaction.amount >= rule.max_amount:
            continue

        # Effective date check
        if rule.effective_from is not None and transaction.timestamp:
            if transaction.timestamp < rule.effective_from:
                continue
        if rule.effective_to is not None and transaction.timestamp:
            if transaction.timestamp > rule.effective_to:
                continue

        # If we passed all filters, score by specificity
        if rule.min_amount is not None or rule.max_amount is not None:
            score += 5  # Range-specific rules are more specific
        if rule.effective_from is not None or rule.effective_to is not None:
            score += 3  # Time-specific rules are more specific

        if score > best_score:
            best_score = score
            best_rule = rule

    return best_rule


def calculate_expected_fee(transaction: Transaction, pricing_rule: PricingRule) -> dict:
    """Calculate the expected fee for a transaction based on a pricing rule.

    Returns:
        dict with keys:
        - base_fee: float
        - cross_border_fee: float
        - total_expected_fee: float
        - calculation_details: str (human-readable breakdown)
        - fee_type_applied: str
    """
    amount = transaction.amount
    fee_type = pricing_rule.fee_type
    base_fee = 0.0
    details_parts = []

    if fee_type == FeeType.PERCENTAGE:
        pct = pricing_rule.percentage or 0.0
        base_fee = round(amount * (pct / 100), 4)
        details_parts.append(f"{pct}% of {amount} {transaction.currency} = {base_fee}")

    elif fee_type == FeeType.FLAT:
        base_fee = pricing_rule.flat_fee or 0.0
        details_parts.append(f"Flat fee = {base_fee} {pricing_rule.flat_fee_currency or transaction.currency}")

    elif fee_type == FeeType.PERCENTAGE_PLUS_FLAT:
        pct = pricing_rule.percentage or 0.0
        flat = pricing_rule.flat_fee or 0.0
        pct_component = round(amount * (pct / 100), 4)
        base_fee = round(pct_component + flat, 4)
        details_parts.append(
            f"{pct}% of {amount} = {pct_component} + flat {flat} = {base_fee}"
        )

    elif fee_type == FeeType.TIERED:
        tiers = pricing_rule.tiers or []
        matched_tier = None
        for tier in tiers:
            tier_min = tier.get("min_amount", 0)
            tier_max = tier.get("max_amount")
            if amount >= tier_min and (tier_max is None or amount < tier_max):
                matched_tier = tier
                break

        if matched_tier:
            tier_pct = matched_tier.get("percentage", 0)
            tier_flat = matched_tier.get("flat_fee", 0)
            pct_component = round(amount * (tier_pct / 100), 4)
            base_fee = round(pct_component + tier_flat, 4)
            tier_range = f"{matched_tier.get('min_amount', 0)}-{matched_tier.get('max_amount', '∞')}"
            details_parts.append(
                f"Tier [{tier_range}]: {tier_pct}% of {amount} = {pct_component}"
                + (f" + flat {tier_flat}" if tier_flat else "")
                + f" = {base_fee}"
            )
        else:
            details_parts.append(f"No matching tier found for amount {amount}")

    # Cross-border markup
    cross_border_fee = 0.0
    if transaction.is_cross_border and pricing_rule.cross_border_markup:
        markup_pct = pricing_rule.cross_border_markup
        cross_border_fee = round(amount * (markup_pct / 100), 4)
        details_parts.append(
            f"Cross-border markup: {markup_pct}% of {amount} = {cross_border_fee}"
        )

    total_expected_fee = round(base_fee + cross_border_fee, 4)
    details_parts.append(f"Total expected fee = {total_expected_fee}")

    return {
        "base_fee": base_fee,
        "cross_border_fee": cross_border_fee,
        "total_expected_fee": total_expected_fee,
        "calculation_details": " | ".join(details_parts),
        "fee_type_applied": fee_type.value if hasattr(fee_type, "value") else str(fee_type),
    }
