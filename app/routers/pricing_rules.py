"""Router for pricing rule management endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Optional

from app.database import get_db
from app.models import PricingRule
from app.schemas import PricingRuleCreate, PricingRuleOut

router = APIRouter(prefix="/pricing-rules", tags=["Pricing Rules"])


@router.post("", response_model=PricingRuleOut, status_code=201)
def create_pricing_rule(
    rule: PricingRuleCreate,
    db: Session = Depends(get_db),
):
    """Create a new pricing rule."""
    rule_data = rule.model_dump()
    # Convert TierEntry models to dicts for JSON storage
    if rule_data.get("tiers"):
        rule_data["tiers"] = [
            t.model_dump() if hasattr(t, "model_dump") else t
            for t in rule_data["tiers"]
        ]
    db_rule = PricingRule(**rule_data)
    db.add(db_rule)
    db.commit()
    db.refresh(db_rule)
    return db_rule


@router.get("", response_model=list[PricingRuleOut])
def list_pricing_rules(
    processor_id: Optional[int] = Query(None, description="Filter by processor ID"),
    payment_method: Optional[str] = Query(None, description="Filter by payment method"),
    db: Session = Depends(get_db),
):
    """List all pricing rules with optional filters."""
    query = db.query(PricingRule)

    if processor_id is not None:
        query = query.filter(PricingRule.processor_id == processor_id)
    if payment_method is not None:
        query = query.filter(PricingRule.payment_method == payment_method)

    return query.all()


@router.get("/{rule_id}", response_model=PricingRuleOut)
def get_pricing_rule(
    rule_id: int,
    db: Session = Depends(get_db),
):
    """Get a single pricing rule by ID."""
    rule = db.query(PricingRule).filter(PricingRule.id == rule_id).first()
    if rule is None:
        raise HTTPException(status_code=404, detail=f"Pricing rule with id {rule_id} not found")
    return rule
