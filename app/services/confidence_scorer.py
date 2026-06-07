"""Confidence scoring — assigns priority scores to flagged discrepancies."""

from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func

from app.models import AuditResult, Transaction, PricingRule, DiscrepancyType
from app.utils.currency import get_usd_equivalent


def score_discrepancy(
    audit_result: AuditResult,
    transaction: Transaction,
    similar_count: int,
) -> int:
    """Calculate a confidence score (0-100) for a flagged discrepancy.

    Scoring breakdown:
    - Discrepancy magnitude (30 pts): larger USD impact = higher score
    - Pattern frequency (30 pts): more similar discrepancies for same processor = higher
    - Tier boundary proximity (20 pts): near tier boundary = lower (possible edge case)
    - Transaction size (20 pts): larger transaction = higher priority

    Args:
        audit_result: The audit result to score.
        transaction: The associated transaction.
        similar_count: Number of similar discrepancies for the same processor & type.

    Returns:
        Integer confidence score 0-100.
    """
    score = 0

    # ---- Component 1: Discrepancy magnitude (0-30) ----
    disc_usd = abs(audit_result.discrepancy_amount_usd or 0)
    if disc_usd >= 10.0:
        score += 30
    elif disc_usd >= 5.0:
        score += 25
    elif disc_usd >= 2.0:
        score += 20
    elif disc_usd >= 1.0:
        score += 15
    elif disc_usd >= 0.5:
        score += 10
    else:
        score += 5

    # ---- Component 2: Pattern frequency (0-30) ----
    if similar_count >= 5:
        score += 30
    elif similar_count >= 3:
        score += 15
    elif similar_count >= 2:
        score += 10
    else:
        score += 5

    # ---- Component 3: Tier boundary proximity (0-20) ----
    # Check if transaction amount is near any tier boundary
    near_boundary = False
    if audit_result.pricing_rule_id:
        # We'll check this via the pricing rule's tiers
        # For simplicity, check if amount is within 5% of common thresholds
        amount = transaction.amount
        common_boundaries = [5000, 10000, 50000, 100000]
        for boundary in common_boundaries:
            if boundary > 0 and abs(amount - boundary) / boundary < 0.05:
                near_boundary = True
                break

    if near_boundary:
        score += 5   # Lower confidence — could be edge case
    else:
        score += 20  # High confidence — not near any boundary

    # ---- Component 4: Transaction size (0-20) ----
    txn_usd = get_usd_equivalent(transaction.amount, transaction.currency)
    if txn_usd >= 100:
        score += 20
    elif txn_usd >= 50:
        score += 15
    elif txn_usd >= 10:
        score += 10
    else:
        score += 5

    return min(score, 100)


def update_confidence_scores(db: Session) -> None:
    """Update confidence scores for all flagged audit results.

    Queries pattern frequency for each processor+discrepancy_type combination,
    then scores each flagged result.
    """
    # Get all flagged results with their transactions
    flagged_results = (
        db.query(AuditResult)
        .options(joinedload(AuditResult.transaction))
        .filter(AuditResult.is_flagged == True)  # noqa: E712
        .all()
    )

    if not flagged_results:
        return

    # Pre-compute pattern frequency: count of discrepancies per (processor_id, discrepancy_type)
    pattern_counts = (
        db.query(
            Transaction.processor_id,
            AuditResult.discrepancy_type,
            func.count(AuditResult.id).label("cnt"),
        )
        .join(Transaction, AuditResult.transaction_id == Transaction.id)
        .filter(AuditResult.is_flagged == True)  # noqa: E712
        .group_by(Transaction.processor_id, AuditResult.discrepancy_type)
        .all()
    )

    freq_map = {}
    for processor_id, disc_type, cnt in pattern_counts:
        freq_map[(processor_id, disc_type)] = cnt

    # Score each flagged result
    for result in flagged_results:
        txn = result.transaction
        if txn is None:
            continue

        similar = freq_map.get(
            (txn.processor_id, result.discrepancy_type), 1
        )
        result.confidence_score = score_discrepancy(result, txn, similar)

    db.commit()
