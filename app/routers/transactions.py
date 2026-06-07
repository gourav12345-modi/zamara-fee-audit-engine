"""Router for transaction management endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload
from typing import Optional

from app.database import get_db
from app.models import Transaction, FeeRecord
from app.schemas import (
    BulkTransactionUpload,
    TransactionOut,
    PaginatedResponse,
)

router = APIRouter(prefix="/transactions", tags=["Transactions"])


@router.post("/bulk", status_code=201)
def bulk_upload_transactions(
    payload: BulkTransactionUpload,
    db: Session = Depends(get_db),
) -> dict:
    """Bulk upload transactions with their associated fee records."""
    created_count = 0

    for txn_in in payload.transactions:
        txn_data = txn_in.model_dump(exclude={"fee"})
        fee_data = txn_in.fee.model_dump()

        db_transaction = Transaction(**txn_data)
        db.add(db_transaction)
        db.flush()  # Get the generated ID

        db_fee = FeeRecord(**fee_data, transaction_id=db_transaction.id)
        db.add(db_fee)
        created_count += 1

    db.commit()

    return {"message": f"Successfully uploaded {created_count} transactions", "count": created_count}


@router.get("", response_model=PaginatedResponse)
def list_transactions(
    processor_id: Optional[int] = Query(None, description="Filter by processor ID"),
    currency: Optional[str] = Query(None, description="Filter by currency"),
    payment_method: Optional[str] = Query(None, description="Filter by payment method"),
    is_cross_border: Optional[bool] = Query(None, description="Filter by cross-border status"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=500, description="Items per page"),
    db: Session = Depends(get_db),
) -> PaginatedResponse:
    """List transactions with pagination and optional filters."""
    query = db.query(Transaction).options(joinedload(Transaction.fee_record))

    if processor_id is not None:
        query = query.filter(Transaction.processor_id == processor_id)
    if currency is not None:
        query = query.filter(Transaction.currency == currency)
    if payment_method is not None:
        query = query.filter(Transaction.payment_method == payment_method)
    if is_cross_border is not None:
        query = query.filter(Transaction.is_cross_border == is_cross_border)

    total = query.count()
    offset = (page - 1) * page_size
    raw_items = query.offset(offset).limit(page_size).all()

    # Serialize ORM objects to Pydantic models
    items = [TransactionOut.model_validate(item) for item in raw_items]

    return PaginatedResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=max(1, (total + page_size - 1) // page_size),
    )


@router.get("/{transaction_id}", response_model=TransactionOut)
def get_transaction(
    transaction_id: int,
    db: Session = Depends(get_db),
):
    """Get a single transaction by ID with its fee record."""
    transaction = (
        db.query(Transaction)
        .options(joinedload(Transaction.fee_record))
        .filter(Transaction.id == transaction_id)
        .first()
    )
    if transaction is None:
        raise HTTPException(
            status_code=404,
            detail=f"Transaction with id {transaction_id} not found",
        )
    return transaction
