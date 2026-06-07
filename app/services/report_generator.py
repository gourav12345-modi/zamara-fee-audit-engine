"""Report generator — produces audit summary reports and aggregate statistics."""

from datetime import datetime
from collections import defaultdict

from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func

from app.models import AuditResult, Transaction, Processor, DiscrepancyType
from app.utils.currency import get_usd_equivalent


def generate_audit_report(db: Session) -> dict:
    """Generate a comprehensive audit report with financial impact analysis.

    Returns:
        dict matching the AuditReport schema with total impact,
        breakdowns by discrepancy type and by processor.
    """
    # Total counts
    total_audited = db.query(AuditResult).count()
    total_flagged = (
        db.query(AuditResult)
        .filter(AuditResult.is_flagged == True)  # noqa: E712
        .count()
    )
    total_correct = total_audited - total_flagged

    # Financial impact from flagged results
    flagged_results = (
        db.query(AuditResult)
        .options(joinedload(AuditResult.transaction).joinedload(Transaction.processor))
        .filter(AuditResult.is_flagged == True)  # noqa: E712
        .all()
    )

    total_overcharged_usd = 0.0
    total_undercharged_usd = 0.0

    by_type = defaultdict(lambda: {"count": 0, "total_overcharge": 0.0, "total_overcharge_usd": 0.0})
    by_processor = defaultdict(lambda: {
        "processor_code": "", "processor_name": "",
        "count": 0, "total_overcharge": 0.0, "total_overcharge_usd": 0.0,
    })

    for result in flagged_results:
        disc_amount = result.discrepancy_amount or 0.0
        disc_usd = result.discrepancy_amount_usd or 0.0
        currency = result.transaction.currency if result.transaction else "USD"

        if disc_amount > 0:
            total_overcharged_usd += disc_usd
        else:
            total_undercharged_usd += abs(disc_usd)

        # By type
        dtype = result.discrepancy_type.value if hasattr(result.discrepancy_type, 'value') else str(result.discrepancy_type)
        by_type[dtype]["count"] += 1
        by_type[dtype]["total_overcharge"] += disc_amount
        by_type[dtype]["total_overcharge_usd"] += disc_usd

        # By processor
        if result.transaction and result.transaction.processor:
            proc = result.transaction.processor
            by_processor[proc.code]["processor_code"] = proc.code
            by_processor[proc.code]["processor_name"] = proc.name
            by_processor[proc.code]["count"] += 1
            by_processor[proc.code]["total_overcharge"] += disc_amount
            by_processor[proc.code]["total_overcharge_usd"] += disc_usd

    # Round all monetary values
    total_overcharged_usd = round(total_overcharged_usd, 2)
    total_undercharged_usd = round(total_undercharged_usd, 2)

    breakdown_by_type = [
        {
            "discrepancy_type": dtype,
            "count": data["count"],
            "total_overcharge": round(data["total_overcharge"], 2),
            "total_overcharge_usd": round(data["total_overcharge_usd"], 2),
        }
        for dtype, data in sorted(by_type.items(), key=lambda x: -x[1]["count"])
    ]

    breakdown_by_processor = [
        {
            "processor_code": data["processor_code"],
            "processor_name": data["processor_name"],
            "count": data["count"],
            "total_overcharge": round(data["total_overcharge"], 2),
            "total_overcharge_usd": round(data["total_overcharge_usd"], 2),
        }
        for code, data in sorted(by_processor.items(), key=lambda x: -x[1]["count"])
    ]

    return {
        "total_transactions_audited": total_audited,
        "total_discrepancies_found": total_flagged,
        "total_correct": total_correct,
        "total_overcharged_amount_usd": total_overcharged_usd,
        "total_undercharged_amount_usd": total_undercharged_usd,
        "net_financial_impact_usd": round(total_overcharged_usd - total_undercharged_usd, 2),
        "breakdown_by_type": breakdown_by_type,
        "breakdown_by_processor": breakdown_by_processor,
        "audit_timestamp": datetime.utcnow(),
    }


def get_audit_stats(db: Session) -> dict:
    """Get aggregate statistics for the latest audit run.

    Returns:
        dict matching the AuditStats schema.
    """
    total_transactions = db.query(AuditResult).count()
    total_flagged = (
        db.query(AuditResult)
        .filter(AuditResult.is_flagged == True)  # noqa: E712
        .count()
    )

    flag_rate = round((total_flagged / total_transactions * 100) if total_transactions > 0 else 0, 2)

    # Average and max overcharge (USD)
    flagged_results = (
        db.query(AuditResult)
        .filter(AuditResult.is_flagged == True)  # noqa: E712
        .all()
    )

    overcharges_usd = [
        abs(r.discrepancy_amount_usd or 0) for r in flagged_results
    ]
    avg_overcharge = round(sum(overcharges_usd) / len(overcharges_usd), 4) if overcharges_usd else 0.0
    max_overcharge = round(max(overcharges_usd), 4) if overcharges_usd else 0.0

    # Processors with issues
    processors_with_issues = (
        db.query(func.count(func.distinct(Transaction.processor_id)))
        .join(AuditResult, AuditResult.transaction_id == Transaction.id)
        .filter(AuditResult.is_flagged == True)  # noqa: E712
        .scalar()
    ) or 0

    # Most common discrepancy type
    most_common = (
        db.query(
            AuditResult.discrepancy_type,
            func.count(AuditResult.id).label("cnt"),
        )
        .filter(AuditResult.is_flagged == True)  # noqa: E712
        .group_by(AuditResult.discrepancy_type)
        .order_by(func.count(AuditResult.id).desc())
        .first()
    )
    most_common_type = None
    if most_common:
        val = most_common[0]
        most_common_type = val.value if hasattr(val, 'value') else str(val)

    # Reuse report generation for breakdowns
    report = generate_audit_report(db)

    return {
        "total_transactions": total_transactions,
        "total_flagged": total_flagged,
        "flag_rate_percent": flag_rate,
        "average_overcharge_usd": avg_overcharge,
        "max_overcharge_usd": max_overcharge,
        "processors_with_issues": processors_with_issues,
        "most_common_discrepancy_type": most_common_type,
        "by_processor": report["breakdown_by_processor"],
        "by_type": report["breakdown_by_type"],
    }
