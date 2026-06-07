"""Unit tests for pricing rule matching (versioning, currency, amount ranges)."""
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
    PaymentMethod,
    FeeType,
    TransactionType,
)
from app.services.fee_calculator import find_matching_pricing_rule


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


@pytest.fixture
def mpesa_setup(db):
    processor = Processor(name="Safaricom M-Pesa", code="mpesa", country="KE")
    db.add(processor)
    db.flush()

    old_rule = PricingRule(
        processor_id=processor.id,
        payment_method=PaymentMethod.MPESA,
        fee_type=FeeType.PERCENTAGE,
        percentage=1.8,
        currency="KES",
        effective_from=datetime(2023, 1, 1),
        effective_to=datetime(2024, 2, 28, 23, 59, 59),
    )
    new_rule = PricingRule(
        processor_id=processor.id,
        payment_method=PaymentMethod.MPESA,
        fee_type=FeeType.PERCENTAGE,
        percentage=1.5,
        currency="KES",
        effective_from=datetime(2024, 3, 1),
        effective_to=datetime(2025, 12, 31),
    )
    db.add_all([old_rule, new_rule])
    db.commit()
    return processor, old_rule, new_rule


def _txn(processor_id, amount, currency, ts):
    return Transaction(
        external_id="TXN_TEST",
        processor_id=processor_id,
        amount=amount,
        currency=currency,
        payment_method=PaymentMethod.MPESA,
        transaction_type=TransactionType.PAYOUT,
        timestamp=ts,
    )


class TestMpesaVersioning:
    def test_uses_old_rate_before_march_2024(self, db, mpesa_setup):
        processor, old_rule, _ = mpesa_setup
        txn = _txn(processor.id, 10000, "KES", datetime(2024, 2, 15))

        matched = find_matching_pricing_rule(db, txn)
        assert matched is not None
        assert matched.id == old_rule.id
        assert matched.percentage == 1.8

    def test_uses_new_rate_from_march_2024(self, db, mpesa_setup):
        processor, _, new_rule = mpesa_setup
        txn = _txn(processor.id, 10000, "KES", datetime(2024, 3, 15))

        matched = find_matching_pricing_rule(db, txn)
        assert matched is not None
        assert matched.id == new_rule.id
        assert matched.percentage == 1.5


class TestCurrencyMatching:
    def test_selects_currency_specific_rule(self, db):
        processor = Processor(name="Airtel Money", code="airtel_money", country="KE")
        db.add(processor)
        db.flush()

        kes_rule = PricingRule(
            processor_id=processor.id,
            payment_method=PaymentMethod.AIRTEL_MONEY,
            fee_type=FeeType.PERCENTAGE,
            percentage=1.8,
            currency="KES",
        )
        ugx_rule = PricingRule(
            processor_id=processor.id,
            payment_method=PaymentMethod.AIRTEL_MONEY,
            fee_type=FeeType.PERCENTAGE,
            percentage=1.8,
            currency="UGX",
        )
        db.add_all([kes_rule, ugx_rule])
        db.commit()

        ugx_txn = Transaction(
            external_id="TXN_UGX",
            processor_id=processor.id,
            amount=50000,
            currency="UGX",
            payment_method=PaymentMethod.AIRTEL_MONEY,
            transaction_type=TransactionType.COLLECTION,
            timestamp=datetime(2024, 4, 1),
        )

        matched = find_matching_pricing_rule(db, ugx_txn)
        assert matched is not None
        assert matched.id == ugx_rule.id
        assert matched.currency == "UGX"


class TestAmountRangeMatching:
    def test_paystack_small_vs_large_rule(self, db):
        processor = Processor(name="Paystack", code="paystack", country="KE")
        db.add(processor)
        db.flush()

        small_rule = PricingRule(
            processor_id=processor.id,
            payment_method=PaymentMethod.CARD_MASTERCARD,
            fee_type=FeeType.PERCENTAGE_PLUS_FLAT,
            percentage=2.9,
            flat_fee=30.0,
            currency="KES",
            min_amount=0,
            max_amount=10000,
        )
        large_rule = PricingRule(
            processor_id=processor.id,
            payment_method=PaymentMethod.CARD_MASTERCARD,
            fee_type=FeeType.PERCENTAGE,
            percentage=1.5,
            currency="KES",
            min_amount=10000,
            max_amount=None,
        )
        db.add_all([small_rule, large_rule])
        db.commit()

        small_txn = Transaction(
            external_id="TXN_SMALL",
            processor_id=processor.id,
            amount=5000,
            currency="KES",
            payment_method=PaymentMethod.CARD_MASTERCARD,
            transaction_type=TransactionType.COLLECTION,
            timestamp=datetime(2024, 4, 1),
        )
        large_txn = Transaction(
            external_id="TXN_LARGE",
            processor_id=processor.id,
            amount=15000,
            currency="KES",
            payment_method=PaymentMethod.CARD_MASTERCARD,
            transaction_type=TransactionType.COLLECTION,
            timestamp=datetime(2024, 4, 1),
        )

        assert find_matching_pricing_rule(db, small_txn).id == small_rule.id
        assert find_matching_pricing_rule(db, large_txn).id == large_rule.id
