"""Double-charge detection — finds duplicate transactions with mismatched fees."""

from datetime import timedelta
from collections import defaultdict

from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func

from app.models import Transaction, FeeRecord, AuditResult, DiscrepancyType
from app.config import settings
from app.utils.currency import get_usd_equivalent


def detect_double_charges(db: Session) -> int:
    """Detect and flag potential double-charge transactions.

    Detection methods:
    1. Exact: Same external_id appearing 2+ times (different fee amounts)
    2. Fuzzy: Same processor + payment_method, similar amount (within 1%),
       timestamps within 60 seconds, different external_ids

    Returns:
        Number of transactions flagged as double charges.
    """
    flagged_count = 0

    # ---- Method 1: Exact external_id duplicates ----
    flagged_count += _detect_exact_duplicates(db)

    # ---- Method 2: Fuzzy matching ----
    flagged_count += _detect_fuzzy_duplicates(db)

    db.commit()
    return flagged_count


def _detect_exact_duplicates(db: Session) -> int:
    """Find transactions sharing the same external_id."""
    # Find external_ids that appear more than once
    dupes = (
        db.query(Transaction.external_id)
        .group_by(Transaction.external_id)
        .having(func.count(Transaction.id) > 1)
        .all()
    )

    flagged = 0
    for (ext_id,) in dupes:
        txns = (
            db.query(Transaction)
            .options(joinedload(Transaction.fee_record))
            .filter(Transaction.external_id == ext_id)
            .all()
        )

        if len(txns) < 2:
            continue

        # Check if fee amounts differ
        fees = [t.fee_record.actual_fee for t in txns if t.fee_record]
        has_different_fees = len(set(round(f, 2) for f in fees)) > 1

        if has_different_fees:
            for txn in txns:
                flagged += _flag_as_double_charge(
                    db, txn,
                    reason=(
                        f"Duplicate external_id '{ext_id}' with differing fees: "
                        f"{[round(f, 2) for f in fees]}"
                    ),
                )

    return flagged


def _detect_fuzzy_duplicates(db: Session) -> int:
    """Find suspiciously similar transactions that might be duplicates."""
    time_window = timedelta(seconds=settings.DOUBLE_CHARGE_TIME_WINDOW_SECONDS)
    amount_tolerance = settings.DOUBLE_CHARGE_AMOUNT_TOLERANCE  # 1%

    # Group transactions by (processor_id, payment_method, currency)
    transactions = (
        db.query(Transaction)
        .options(joinedload(Transaction.fee_record))
        .order_by(Transaction.processor_id, Transaction.timestamp)
        .all()
    )

    groups = defaultdict(list)
    for txn in transactions:
        key = (txn.processor_id, txn.payment_method, txn.currency)
        groups[key].append(txn)

    flagged = 0
    already_flagged_pairs = set()

    for key, txn_list in groups.items():
        for i, t1 in enumerate(txn_list):
            for j in range(i + 1, len(txn_list)):
                t2 = txn_list[j]

                # Skip if same external_id (already handled by exact detection)
                if t1.external_id == t2.external_id:
                    continue

                # Skip if already flagged this pair
                pair_key = (min(t1.id, t2.id), max(t1.id, t2.id))
                if pair_key in already_flagged_pairs:
                    continue

                # Check time proximity
                if t1.timestamp and t2.timestamp:
                    time_diff = abs((t2.timestamp - t1.timestamp).total_seconds())
                    if time_diff > time_window.total_seconds():
                        # Since sorted by timestamp, no point checking further
                        break
                else:
                    continue

                # Check amount similarity
                if t1.amount == 0:
                    continue
                amount_diff_pct = abs(t1.amount - t2.amount) / t1.amount
                if amount_diff_pct > amount_tolerance:
                    continue

                # This looks like a fuzzy duplicate
                already_flagged_pairs.add(pair_key)
                reason = (
                    f"Potential duplicate: similar amount ({t1.amount} vs {t2.amount}), "
                    f"timestamps {time_diff:.0f}s apart, different external_ids "
                    f"({t1.external_id} vs {t2.external_id})"
                )
                flagged += _flag_as_double_charge(db, t1, reason=reason)
                flagged += _flag_as_double_charge(db, t2, reason=reason)

    return flagged


def _flag_as_double_charge(db: Session, txn: Transaction, reason: str) -> int:
    """Flag a transaction as a double charge in audit_results.

    If an AuditResult already exists for this transaction, update it.
    Otherwise, create a new one.

    Returns 1 if flagged, 0 if already flagged as double charge.
    """
    existing = (
        db.query(AuditResult)
        .filter(AuditResult.transaction_id == txn.id)
        .first()
    )

    if existing:
        # Already flagged as double charge — don't overwrite
        if existing.discrepancy_type == DiscrepancyType.DOUBLE_CHARGE:
            return 0
        # Update existing result to double charge (higher priority)
        original_type = existing.discrepancy_type
        original_value = (
            original_type.value
            if hasattr(original_type, "value")
            else str(original_type)
        )
        existing.discrepancy_type = DiscrepancyType.DOUBLE_CHARGE
        existing.is_flagged = True
        details = dict(existing.details or {})
        details["double_charge_reason"] = reason
        details["original_discrepancy_type"] = original_value
        existing.details = details
        return 1
    else:
        # Create new audit result
        actual_fee = txn.fee_record.actual_fee if txn.fee_record else 0.0
        audit_result = AuditResult(
            transaction_id=txn.id,
            expected_fee=0.0,
            actual_fee=actual_fee,
            discrepancy_amount=actual_fee,
            discrepancy_amount_usd=get_usd_equivalent(actual_fee, txn.currency),
            discrepancy_type=DiscrepancyType.DOUBLE_CHARGE,
            is_flagged=True,
            details={"reason": reason},
        )
        db.add(audit_result)
        return 1
