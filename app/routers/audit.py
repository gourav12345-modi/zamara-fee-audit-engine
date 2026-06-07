"""Router for audit execution and reporting endpoints."""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import AuditResult, Transaction, Processor, DiscrepancyType
from app.schemas import (
    AuditRunResponse,
    AuditResultOut,
    AuditResultDetail,
    AuditReport,
    AuditStats,
    PaginatedResponse,
    TransactionOut,
    FeeRecordOut,
    PricingRuleOut,
    ProcessorOut,
)
from app.services.discrepancy_detector import run_full_audit
from app.services.double_charge_detector import detect_double_charges
from app.services.confidence_scorer import update_confidence_scores
from app.services.report_generator import generate_audit_report, get_audit_stats

router = APIRouter(prefix="/audit", tags=["Audit"])


@router.post("/run", response_model=AuditRunResponse)
def trigger_audit(db: Session = Depends(get_db)) -> AuditRunResponse:
    """Trigger a full audit run.

    Steps:
    1. Delete all existing audit results (clean slate).
    2. Run full fee discrepancy detection (phase 1).
    3. Detect double charges (phase 2 — may flag additional transactions).
    4. Update confidence scores for all flagged results.

    Response counts use the same DB queries as GET /audit/report.
    """
    # 1. Clear previous audit
    db.query(AuditResult).delete()
    db.commit()

    # 2. Run fee audit
    audit_summary = run_full_audit(db)

    # 3. Detect double charges
    detect_double_charges(db)

    # 4. Score all flagged results
    update_confidence_scores(db)

    # Final counts from DB — same source of truth as GET /audit/report
    total_flagged = (
        db.query(AuditResult)
        .filter(AuditResult.is_flagged == True)  # noqa: E712
        .count()
    )
    double_charge_total = (
        db.query(AuditResult)
        .filter(AuditResult.is_flagged == True)  # noqa: E712
        .filter(AuditResult.discrepancy_type == DiscrepancyType.DOUBLE_CHARGE)
        .count()
    )
    transactions_audited = audit_summary["transactions_audited"]

    return AuditRunResponse(
        message="Audit completed successfully",
        transactions_audited=transactions_audited,
        total_correct=transactions_audited - total_flagged,
        fee_discrepancies_found=audit_summary["discrepancies_found"],
        double_charges_detected=double_charge_total,
        total_discrepancies_found=total_flagged,
    )


@router.get("/flagged", response_model=PaginatedResponse)
def get_flagged_transactions(
    processor_id: Optional[int] = Query(None, description="Filter by processor ID"),
    date_from: Optional[datetime] = Query(None, description="Filter from date (ISO format)"),
    date_to: Optional[datetime] = Query(None, description="Filter to date (ISO format)"),
    discrepancy_type: Optional[str] = Query(None, description="Filter by discrepancy type"),
    currency: Optional[str] = Query(None, description="Filter by currency"),
    min_confidence: Optional[int] = Query(None, ge=0, le=100, description="Minimum confidence score"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=500, description="Items per page"),
    db: Session = Depends(get_db),
) -> PaginatedResponse:
    """Get flagged transactions from audit results with optional filters."""
    query = (
        db.query(AuditResult)
        .join(Transaction, AuditResult.transaction_id == Transaction.id)
        .filter(AuditResult.is_flagged == True)  # noqa: E712
    )

    if processor_id is not None:
        query = query.filter(Transaction.processor_id == processor_id)
    if date_from is not None:
        query = query.filter(Transaction.timestamp >= date_from)
    if date_to is not None:
        query = query.filter(Transaction.timestamp <= date_to)
    if discrepancy_type is not None:
        try:
            disc_enum = DiscrepancyType(discrepancy_type)
        except ValueError:
            valid = [d.value for d in DiscrepancyType if d != DiscrepancyType.NONE]
            raise HTTPException(
                status_code=422,
                detail=f"Invalid discrepancy_type. Valid values: {valid}",
            )
        query = query.filter(AuditResult.discrepancy_type == disc_enum)
    if currency is not None:
        query = query.filter(Transaction.currency == currency)
    if min_confidence is not None:
        query = query.filter(AuditResult.confidence_score >= min_confidence)

    total = query.count()
    offset = (page - 1) * page_size
    raw_items = query.offset(offset).limit(page_size).all()

    # Serialize ORM objects to Pydantic models
    items = [AuditResultOut.model_validate(item) for item in raw_items]

    return PaginatedResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=max(1, (total + page_size - 1) // page_size),
    )


@router.get("/flagged/{audit_id}", response_model=AuditResultDetail)
def get_audit_result_detail(
    audit_id: int,
    db: Session = Depends(get_db),
):
    """Get detailed information for a single audit result.

    Returns the audit result along with the full transaction,
    fee record, pricing rule, and processor context.
    """
    result = (
        db.query(AuditResult)
        .options(
            joinedload(AuditResult.transaction).joinedload(Transaction.fee_record),
            joinedload(AuditResult.transaction).joinedload(Transaction.processor),
            joinedload(AuditResult.pricing_rule),
        )
        .filter(AuditResult.id == audit_id)
        .first()
    )
    if result is None:
        raise HTTPException(
            status_code=404,
            detail=f"Audit result with id {audit_id} not found",
        )

    # Build the detailed response
    txn = result.transaction
    return AuditResultDetail(
        audit=AuditResultOut.model_validate(result),
        transaction=TransactionOut.model_validate(txn),
        pricing_rule=(
            PricingRuleOut.model_validate(result.pricing_rule)
            if result.pricing_rule else None
        ),
        processor=(
            ProcessorOut.model_validate(txn.processor)
            if txn.processor else None
        ),
    )


@router.get("/stats", response_model=AuditStats)
def get_stats(db: Session = Depends(get_db)):
    """Get aggregate statistics for the latest audit run."""
    stats = get_audit_stats(db)
    return AuditStats(**stats)


@router.get("/report", response_model=AuditReport)
def get_report(db: Session = Depends(get_db)):
    """Generate a comprehensive audit report with financial impact analysis."""
    report = generate_audit_report(db)
    return AuditReport(**report)
