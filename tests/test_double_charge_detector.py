"""Unit tests for double-charge detection and reclassification metadata."""
from datetime import datetime

import pytest
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

from app.database import Base
from app.models import (
    Processor,
    PricingRule,
    Transaction,
    FeeRecord,
    AuditResult,
    PaymentMethod,
    FeeType,
    TransactionType,
    DiscrepancyType,
)
from app.services.double_charge_detector import detect_double_charges


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    yield session
    session.close()


def test_reclassification_preserves_original_discrepancy_type(db):
    processor = Processor(name="Safaricom M-Pesa", code="mpesa", country="KE")
    db.add(processor)
    db.flush()

    db.add(
        PricingRule(
            processor_id=processor.id,
            payment_method=PaymentMethod.MPESA,
            fee_type=FeeType.PERCENTAGE,
            percentage=1.5,
            currency="KES",
        )
    )

    ext_id = "TXN_DUP_001"
    ts = datetime(2024, 4, 1, 12, 0, 0)

    for idx, fee in enumerate([150.0, 180.0]):
        txn = Transaction(
            external_id=ext_id,
            processor_id=processor.id,
            amount=10000,
            currency="KES",
            payment_method=PaymentMethod.MPESA,
            transaction_type=TransactionType.PAYOUT,
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=fee, actual_fee_currency="KES"))

        if idx == 1:
            db.add(
                AuditResult(
                    transaction_id=txn.id,
                    expected_fee=150.0,
                    actual_fee=180.0,
                    discrepancy_amount=30.0,
                    discrepancy_type=DiscrepancyType.OVERCHARGED_PERCENTAGE,
                    is_flagged=True,
                    details={"reason": "Overcharged"},
                )
            )

    db.commit()

    flagged = detect_double_charges(db)
    assert flagged >= 1

    results = (
        db.query(AuditResult)
        .filter(AuditResult.discrepancy_type == DiscrepancyType.DOUBLE_CHARGE)
        .all()
    )
    reclassified = [
        r for r in results
        if r.details and r.details.get("original_discrepancy_type") == "overcharged_percentage"
    ]
    assert len(reclassified) >= 1
