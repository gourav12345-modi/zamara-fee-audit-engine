"""Pydantic schemas for API request/response validation."""
from datetime import datetime
from typing import Optional, Any
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Processor
# ---------------------------------------------------------------------------

class ProcessorBase(BaseModel):
    name: str
    code: str
    country: Optional[str] = None
    description: Optional[str] = None


class ProcessorCreate(ProcessorBase):
    pass


class ProcessorOut(ProcessorBase):
    id: int
    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Pricing Rule
# ---------------------------------------------------------------------------

class TierEntry(BaseModel):
    min_amount: float
    max_amount: Optional[float] = None
    percentage: Optional[float] = None
    flat_fee: Optional[float] = None


class PricingRuleBase(BaseModel):
    processor_id: int
    payment_method: str
    fee_type: str
    percentage: Optional[float] = None
    flat_fee: Optional[float] = None
    flat_fee_currency: Optional[str] = None
    tiers: Optional[list[TierEntry]] = None
    cross_border_markup: Optional[float] = 0.0
    currency: Optional[str] = None
    min_amount: Optional[float] = None
    max_amount: Optional[float] = None
    effective_from: Optional[datetime] = None
    effective_to: Optional[datetime] = None


class PricingRuleCreate(PricingRuleBase):
    pass


class PricingRuleOut(PricingRuleBase):
    id: int
    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Transaction + Fee
# ---------------------------------------------------------------------------

class FeeRecordIn(BaseModel):
    actual_fee: float
    actual_fee_currency: str
    fee_description: Optional[str] = None


class TransactionIn(BaseModel):
    external_id: str
    processor_id: int
    amount: float
    currency: str
    payment_method: str
    transaction_type: str
    is_cross_border: bool = False
    source_currency: Optional[str] = None
    target_currency: Optional[str] = None
    merchant_id: Optional[str] = None
    driver_id: Optional[str] = None
    description: Optional[str] = None
    timestamp: Optional[datetime] = None
    fee: FeeRecordIn


class BulkTransactionUpload(BaseModel):
    transactions: list[TransactionIn]


class FeeRecordOut(BaseModel):
    actual_fee: float
    actual_fee_currency: str
    fee_description: Optional[str] = None
    model_config = {"from_attributes": True}


class TransactionOut(BaseModel):
    id: int
    external_id: str
    processor_id: int
    amount: float
    currency: str
    payment_method: str
    transaction_type: str
    is_cross_border: bool
    source_currency: Optional[str] = None
    target_currency: Optional[str] = None
    merchant_id: Optional[str] = None
    driver_id: Optional[str] = None
    timestamp: datetime
    fee_record: Optional[FeeRecordOut] = None
    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Audit Result
# ---------------------------------------------------------------------------

class AuditResultOut(BaseModel):
    id: int
    transaction_id: int
    pricing_rule_id: Optional[int] = None
    expected_fee: float
    actual_fee: float
    discrepancy_amount: float
    discrepancy_amount_usd: Optional[float] = None
    discrepancy_type: str
    is_flagged: bool
    confidence_score: Optional[int] = None
    details: Optional[dict[str, Any]] = None
    audited_at: datetime
    model_config = {"from_attributes": True}


class AuditResultDetail(BaseModel):
    """Extended audit result including full transaction and pricing rule context."""
    audit: AuditResultOut
    transaction: TransactionOut
    pricing_rule: Optional[PricingRuleOut] = None
    processor: Optional[ProcessorOut] = None


# ---------------------------------------------------------------------------
# Audit Report
# ---------------------------------------------------------------------------

class DiscrepancyByType(BaseModel):
    discrepancy_type: str
    count: int
    total_overcharge: float
    total_overcharge_usd: float


class DiscrepancyByProcessor(BaseModel):
    processor_code: str
    processor_name: str
    count: int
    total_overcharge: float
    total_overcharge_usd: float


class AuditReport(BaseModel):
    """Summary audit report showing total financial impact."""
    total_transactions_audited: int
    total_discrepancies_found: int
    total_correct: int
    total_overcharged_amount_usd: float
    total_undercharged_amount_usd: float
    net_financial_impact_usd: float
    breakdown_by_type: list[DiscrepancyByType]
    breakdown_by_processor: list[DiscrepancyByProcessor]
    audit_timestamp: datetime


class AuditStats(BaseModel):
    """Aggregate statistics for the audit."""
    total_transactions: int
    total_flagged: int
    flag_rate_percent: float
    average_overcharge_usd: float
    max_overcharge_usd: float
    processors_with_issues: int
    most_common_discrepancy_type: Optional[str] = None
    by_processor: list[DiscrepancyByProcessor]
    by_type: list[DiscrepancyByType]


# ---------------------------------------------------------------------------
# API Responses
# ---------------------------------------------------------------------------

class PaginatedResponse(BaseModel):
    items: list[Any]
    total: int
    page: int
    page_size: int
    pages: int


class AuditRunResponse(BaseModel):
    """Response from POST /audit/run — counts match GET /audit/report after the same run."""
    message: str
    transactions_audited: int
    total_correct: int
    fee_discrepancies_found: int = Field(
        description="Transactions flagged in phase 1 (fee mismatch detection only)",
    )
    double_charges_detected: int = Field(
        description="Final count of transactions classified as double_charge after phase 2",
    )
    total_discrepancies_found: int = Field(
        description="Final flagged transaction count (phase 1 + phase 2); equals audit report total",
    )
