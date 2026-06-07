"""SQLAlchemy ORM models for the Fee Audit Engine."""
import enum
from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime, Text,
    ForeignKey, Enum, JSON, Index, UniqueConstraint
)
from sqlalchemy.orm import relationship
from app.database import Base


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class PaymentMethod(str, enum.Enum):
    MPESA = "mpesa"
    AIRTEL_MONEY = "airtel_money"
    CARD_VISA = "card_visa"
    CARD_MASTERCARD = "card_mastercard"
    BANK_TRANSFER = "bank_transfer"
    CRYPTO = "crypto"


class FeeType(str, enum.Enum):
    PERCENTAGE = "percentage"
    FLAT = "flat"
    PERCENTAGE_PLUS_FLAT = "percentage_plus_flat"
    TIERED = "tiered"


class TransactionType(str, enum.Enum):
    PAYOUT = "payout"           # Paying drivers
    COLLECTION = "collection"   # Collecting from merchants
    REFUND = "refund"


class DiscrepancyType(str, enum.Enum):
    NONE = "none"
    OVERCHARGED_PERCENTAGE = "overcharged_percentage"
    UNDERCHARGED_PERCENTAGE = "undercharged_percentage"
    UNEXPECTED_FLAT_FEE = "unexpected_flat_fee"
    DOUBLE_CHARGE = "double_charge"
    INCORRECT_CROSS_BORDER_MARKUP = "incorrect_cross_border_markup"
    INCORRECT_TIERED_RATE = "incorrect_tiered_rate"


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class Processor(Base):
    """A payment processor / PSP."""
    __tablename__ = "processors"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    code = Column(String(50), unique=True, nullable=False, index=True)
    country = Column(String(10), nullable=True)  # ISO country code
    description = Column(Text, nullable=True)

    # Relationships
    pricing_rules = relationship("PricingRule", back_populates="processor")
    transactions = relationship("Transaction", back_populates="processor")


class PricingRule(Base):
    """
    A contractual pricing rule between Zamara and a processor.

    For tiered pricing, the `tiers` JSON column stores a list like:
        [
            {"min_amount": 0, "max_amount": 5000, "percentage": 2.5},
            {"min_amount": 5000, "max_amount": 50000, "percentage": 1.8},
            {"min_amount": 50000, "max_amount": null, "percentage": 1.2}
        ]
    """
    __tablename__ = "pricing_rules"

    id = Column(Integer, primary_key=True, index=True)
    processor_id = Column(Integer, ForeignKey("processors.id"), nullable=False)
    payment_method = Column(Enum(PaymentMethod), nullable=False)
    fee_type = Column(Enum(FeeType), nullable=False)

    # Fee components (used depending on fee_type)
    percentage = Column(Float, nullable=True)        # e.g., 1.5 means 1.5%
    flat_fee = Column(Float, nullable=True)           # e.g., 50.0 (in currency units)
    flat_fee_currency = Column(String(3), nullable=True)

    # For tiered pricing
    tiers = Column(JSON, nullable=True)

    # Cross-border markup (additional percentage)
    cross_border_markup = Column(Float, nullable=True, default=0.0)

    # Currency scope (NULL means applies to all currencies)
    currency = Column(String(3), nullable=True)

    # Transaction amount thresholds for conditional fee types
    # e.g., "use percentage if amount < 10000, else flat fee"
    min_amount = Column(Float, nullable=True)
    max_amount = Column(Float, nullable=True)

    # Version management (stretch goal)
    effective_from = Column(DateTime, nullable=True)
    effective_to = Column(DateTime, nullable=True)

    # Relationships
    processor = relationship("Processor", back_populates="pricing_rules")

    __table_args__ = (
        Index("ix_pricing_lookup", "processor_id", "payment_method", "currency"),
    )


class Transaction(Base):
    """A single payment transaction processed by Zamara."""
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, index=True)
    external_id = Column(String(100), nullable=False, index=True)
    processor_id = Column(Integer, ForeignKey("processors.id"), nullable=False)
    amount = Column(Float, nullable=False)
    currency = Column(String(3), nullable=False)
    payment_method = Column(Enum(PaymentMethod), nullable=False)
    transaction_type = Column(Enum(TransactionType), nullable=False)

    # Cross-border info
    is_cross_border = Column(Boolean, default=False)
    source_currency = Column(String(3), nullable=True)
    target_currency = Column(String(3), nullable=True)

    # Metadata
    merchant_id = Column(String(50), nullable=True)
    driver_id = Column(String(50), nullable=True)
    description = Column(Text, nullable=True)
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)

    # Relationships
    processor = relationship("Processor", back_populates="transactions")
    fee_record = relationship("FeeRecord", back_populates="transaction", uselist=False)
    audit_result = relationship("AuditResult", back_populates="transaction", uselist=False)

    __table_args__ = (
        Index("ix_txn_lookup", "processor_id", "currency", "timestamp"),
    )


class FeeRecord(Base):
    """The actual fee charged by the processor for a transaction."""
    __tablename__ = "fee_records"

    id = Column(Integer, primary_key=True, index=True)
    transaction_id = Column(Integer, ForeignKey("transactions.id"), unique=True, nullable=False)
    actual_fee = Column(Float, nullable=False)
    actual_fee_currency = Column(String(3), nullable=False)
    fee_description = Column(Text, nullable=True)  # Free-text from processor report

    # Relationships
    transaction = relationship("Transaction", back_populates="fee_record")


class AuditResult(Base):
    """Result of auditing a single transaction's fee."""
    __tablename__ = "audit_results"

    id = Column(Integer, primary_key=True, index=True)
    transaction_id = Column(Integer, ForeignKey("transactions.id"), unique=True, nullable=False)
    pricing_rule_id = Column(Integer, ForeignKey("pricing_rules.id"), nullable=True)

    # Fee comparison
    expected_fee = Column(Float, nullable=False)
    actual_fee = Column(Float, nullable=False)
    discrepancy_amount = Column(Float, nullable=False)  # actual - expected (positive = overcharged)
    discrepancy_amount_usd = Column(Float, nullable=True)  # USD equivalent for reporting

    # Classification
    discrepancy_type = Column(Enum(DiscrepancyType), nullable=False, default=DiscrepancyType.NONE)
    is_flagged = Column(Boolean, default=False, index=True)
    confidence_score = Column(Integer, nullable=True)  # 0-100

    # Detailed breakdown (JSON)
    details = Column(JSON, nullable=True)
    """
    Example details:
    {
        "base_fee": 150.0,
        "cross_border_markup": 27.0,
        "total_expected": 177.0,
        "actual_fee": 220.0,
        "calculation": "1.5% of 10000 KES = 150 KES + 1.8% cross-border = 27 KES",
        "reason": "Cross-border markup charged at 3.2% instead of contracted 1.8%"
    }
    """

    audited_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    # Relationships
    transaction = relationship("Transaction", back_populates="audit_result")
    pricing_rule = relationship("PricingRule")

    __table_args__ = (
        Index("ix_audit_flagged", "is_flagged", "discrepancy_type"),
    )
