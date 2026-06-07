"""
Seed script — generates realistic test data for the Zamara Fee Audit Engine.

Run with:  python -m data.seed   (from project root)

Generates:
  - 6 payment processors
  - 11 pricing rules (contracts, including UGX/TZS/RWF regional rates)
  - 380+ transactions across multiple currencies and payment methods
  - ~55 intentional discrepancies (overcharges, flat fee errors, double charges, cross-border issues)
  - ~330 correct transactions (validates no false positives)

Uses random.seed(42) for reproducibility.
"""
import sys
import os
import random
from datetime import datetime, timedelta

# Ensure project root is on the path so `app` is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import Base, engine, SessionLocal
from app.models import (
    Processor, PricingRule, Transaction, FeeRecord,
    PaymentMethod, FeeType, TransactionType,
)

random.seed(42)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def random_date(start: datetime, end: datetime) -> datetime:
    delta = end - start
    random_seconds = random.randint(0, int(delta.total_seconds()))
    return start + timedelta(seconds=random_seconds)


def random_amount(low: float, high: float) -> float:
    return round(random.uniform(low, high), 2)


# Date range for transactions
DATE_START = datetime(2024, 1, 1)
DATE_END = datetime(2024, 6, 30, 23, 59, 59)
MPESA_RATE_CHANGE = datetime(2024, 3, 1)  # M-Pesa rate changed on this date

# Counters for external IDs
EXT_ID_COUNTERS = {}

def next_ext_id(prefix: str) -> str:
    EXT_ID_COUNTERS[prefix] = EXT_ID_COUNTERS.get(prefix, 0) + 1
    return f"{prefix}_{EXT_ID_COUNTERS[prefix]:06d}"


# ---------------------------------------------------------------------------
# Seed functions
# ---------------------------------------------------------------------------

def create_processors(db) -> dict:
    """Create 6 payment processors and return a code->processor map."""
    processors_data = [
        {"name": "Safaricom M-Pesa", "code": "mpesa", "country": "KE",
         "description": "Kenya's leading mobile money platform"},
        {"name": "Airtel Money", "code": "airtel_money", "country": "KE",
         "description": "Airtel mobile money service in East Africa"},
        {"name": "Flutterwave", "code": "flutterwave", "country": "KE",
         "description": "Card payment processor (Visa) for Africa"},
        {"name": "Paystack", "code": "paystack", "country": "KE",
         "description": "Card payment processor (Mastercard) for Africa"},
        {"name": "Pesalink", "code": "pesalink", "country": "KE",
         "description": "Real-time bank transfer network in Kenya"},
        {"name": "Stripe", "code": "stripe", "country": "US",
         "description": "International card processor for cross-border payments"},
    ]

    proc_map = {}
    for pd in processors_data:
        p = Processor(**pd)
        db.add(p)
        db.flush()
        proc_map[pd["code"]] = p

    return proc_map


def create_pricing_rules(db, proc_map: dict) -> dict:
    """Create pricing rules (contracts) and return a reference map."""
    rules = {}

    # --- M-Pesa: Versioned pricing ---
    # Old rate: 1.8% until Feb 28, 2024
    r = PricingRule(
        processor_id=proc_map["mpesa"].id,
        payment_method=PaymentMethod.MPESA,
        fee_type=FeeType.PERCENTAGE,
        percentage=1.8,
        currency="KES",
        effective_from=datetime(2023, 1, 1),
        effective_to=datetime(2024, 2, 28, 23, 59, 59),
    )
    db.add(r)
    rules["mpesa_old"] = r

    # New rate: 1.5% from Mar 1, 2024
    r = PricingRule(
        processor_id=proc_map["mpesa"].id,
        payment_method=PaymentMethod.MPESA,
        fee_type=FeeType.PERCENTAGE,
        percentage=1.5,
        currency="KES",
        effective_from=datetime(2024, 3, 1),
        effective_to=datetime(2025, 12, 31),
    )
    db.add(r)
    rules["mpesa_new"] = r

    # --- Airtel Money: 1.8% ---
    r = PricingRule(
        processor_id=proc_map["airtel_money"].id,
        payment_method=PaymentMethod.AIRTEL_MONEY,
        fee_type=FeeType.PERCENTAGE,
        percentage=1.8,
        currency="KES",
    )
    db.add(r)
    rules["airtel"] = r

    # --- Airtel Money: Regional currencies (Uganda, Tanzania, Rwanda) ---
    for currency, key in [("UGX", "airtel_ugx"), ("TZS", "airtel_tzs"), ("RWF", "airtel_rwf")]:
        r = PricingRule(
            processor_id=proc_map["airtel_money"].id,
            payment_method=PaymentMethod.AIRTEL_MONEY,
            fee_type=FeeType.PERCENTAGE,
            percentage=1.8,
            currency=currency,
        )
        db.add(r)
        rules[key] = r

    # --- Flutterwave (Visa): Tiered ---
    r = PricingRule(
        processor_id=proc_map["flutterwave"].id,
        payment_method=PaymentMethod.CARD_VISA,
        fee_type=FeeType.TIERED,
        tiers=[
            {"min_amount": 0, "max_amount": 5000, "percentage": 2.5},
            {"min_amount": 5000, "max_amount": 50000, "percentage": 1.8},
            {"min_amount": 50000, "max_amount": None, "percentage": 1.2},
        ],
        currency="KES",
    )
    db.add(r)
    rules["flutterwave"] = r

    # --- Paystack (Mastercard): Two rules based on amount ---
    # < 10,000 KES: percentage_plus_flat (2.9% + 30 KES)
    r = PricingRule(
        processor_id=proc_map["paystack"].id,
        payment_method=PaymentMethod.CARD_MASTERCARD,
        fee_type=FeeType.PERCENTAGE_PLUS_FLAT,
        percentage=2.9,
        flat_fee=30.0,
        flat_fee_currency="KES",
        currency="KES",
        min_amount=0,
        max_amount=10000,
    )
    db.add(r)
    rules["paystack_small"] = r

    # >= 10,000 KES: percentage only (1.5%)
    r = PricingRule(
        processor_id=proc_map["paystack"].id,
        payment_method=PaymentMethod.CARD_MASTERCARD,
        fee_type=FeeType.PERCENTAGE,
        percentage=1.5,
        currency="KES",
        min_amount=10000,
        max_amount=None,
    )
    db.add(r)
    rules["paystack_large"] = r

    # --- Pesalink: Flat fee ---
    r = PricingRule(
        processor_id=proc_map["pesalink"].id,
        payment_method=PaymentMethod.BANK_TRANSFER,
        fee_type=FeeType.FLAT,
        flat_fee=50.0,
        flat_fee_currency="KES",
        currency="KES",
    )
    db.add(r)
    rules["pesalink"] = r

    # --- Stripe: International cards ---
    r = PricingRule(
        processor_id=proc_map["stripe"].id,
        payment_method=PaymentMethod.CARD_VISA,
        fee_type=FeeType.PERCENTAGE,
        percentage=2.0,
        currency="USD",
        cross_border_markup=1.8,
    )
    db.add(r)
    rules["stripe"] = r

    db.flush()
    return rules


def calc_correct_fee(amount, rule_key, rules, is_cross_border=False):
    """Calculate the correct fee for a transaction based on rule key."""
    rule = rules[rule_key]

    if rule.fee_type == FeeType.PERCENTAGE:
        fee = amount * (rule.percentage / 100)
    elif rule.fee_type == FeeType.FLAT:
        fee = rule.flat_fee
    elif rule.fee_type == FeeType.PERCENTAGE_PLUS_FLAT:
        fee = amount * (rule.percentage / 100) + rule.flat_fee
    elif rule.fee_type == FeeType.TIERED:
        fee = 0
        for tier in rule.tiers:
            t_min = tier["min_amount"]
            t_max = tier.get("max_amount")
            if amount >= t_min and (t_max is None or amount < t_max):
                fee = amount * (tier["percentage"] / 100)
                break
    else:
        fee = 0

    if is_cross_border and rule.cross_border_markup:
        fee += amount * (rule.cross_border_markup / 100)

    return round(fee, 2)


def create_correct_transactions(db, proc_map, rules) -> int:
    """Create ~300 correct transactions (no discrepancy). Returns count."""
    count = 0

    # --- M-Pesa transactions (80 correct) ---
    for i in range(80):
        ts = random_date(DATE_START, DATE_END)
        amount = random_amount(500, 100000)
        rule_key = "mpesa_new" if ts >= MPESA_RATE_CHANGE else "mpesa_old"
        fee = calc_correct_fee(amount, rule_key, rules)

        txn = Transaction(
            external_id=next_ext_id("TXN_MPESA"),
            processor_id=proc_map["mpesa"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.MPESA,
            transaction_type=random.choice([TransactionType.PAYOUT, TransactionType.COLLECTION]),
            is_cross_border=False,
            merchant_id=f"MERCH_{random.randint(1, 50):03d}",
            driver_id=f"DRV_{random.randint(1, 200):03d}",
            description=f"M-Pesa {'payout' if i % 2 == 0 else 'collection'} - Nairobi",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=fee, actual_fee_currency="KES"))
        count += 1

    # --- Airtel Money transactions (40 correct) ---
    for i in range(40):
        ts = random_date(DATE_START, DATE_END)
        amount = random_amount(500, 80000)
        fee = calc_correct_fee(amount, "airtel", rules)

        txn = Transaction(
            external_id=next_ext_id("TXN_AIRTEL"),
            processor_id=proc_map["airtel_money"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.AIRTEL_MONEY,
            transaction_type=random.choice([TransactionType.PAYOUT, TransactionType.COLLECTION]),
            is_cross_border=False,
            merchant_id=f"MERCH_{random.randint(1, 50):03d}",
            driver_id=f"DRV_{random.randint(1, 200):03d}",
            description="Airtel Money transfer - Mombasa region",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=fee, actual_fee_currency="KES"))
        count += 1

    # --- Flutterwave / Visa (50 correct, spread across tiers) ---
    for i in range(50):
        ts = random_date(DATE_START, DATE_END)
        # Ensure spread across tiers
        tier_choice = random.choice(["low", "mid", "high"])
        if tier_choice == "low":
            amount = random_amount(500, 4999)
        elif tier_choice == "mid":
            amount = random_amount(5000, 49999)
        else:
            amount = random_amount(50000, 300000)

        fee = calc_correct_fee(amount, "flutterwave", rules)

        txn = Transaction(
            external_id=next_ext_id("TXN_VISA"),
            processor_id=proc_map["flutterwave"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.CARD_VISA,
            transaction_type=TransactionType.COLLECTION,
            is_cross_border=False,
            merchant_id=f"MERCH_{random.randint(1, 50):03d}",
            description="Visa card payment - online order",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=fee, actual_fee_currency="KES"))
        count += 1

    # --- Paystack / Mastercard (40 correct, split between small and large) ---
    for i in range(40):
        ts = random_date(DATE_START, DATE_END)
        if i < 20:
            amount = random_amount(500, 9999)  # < 10000 → percentage_plus_flat
            fee = calc_correct_fee(amount, "paystack_small", rules)
        else:
            amount = random_amount(10000, 200000)  # >= 10000 → percentage only
            fee = calc_correct_fee(amount, "paystack_large", rules)

        txn = Transaction(
            external_id=next_ext_id("TXN_MC"),
            processor_id=proc_map["paystack"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.CARD_MASTERCARD,
            transaction_type=TransactionType.COLLECTION,
            is_cross_border=False,
            merchant_id=f"MERCH_{random.randint(1, 50):03d}",
            description="Mastercard payment - delivery service",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=fee, actual_fee_currency="KES"))
        count += 1

    # --- Pesalink / Bank Transfer (40 correct) ---
    for i in range(40):
        ts = random_date(DATE_START, DATE_END)
        amount = random_amount(1000, 500000)
        fee = calc_correct_fee(amount, "pesalink", rules)  # Always 50 KES

        txn = Transaction(
            external_id=next_ext_id("TXN_BANK"),
            processor_id=proc_map["pesalink"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.BANK_TRANSFER,
            transaction_type=TransactionType.PAYOUT,
            is_cross_border=False,
            driver_id=f"DRV_{random.randint(1, 200):03d}",
            description="Bank transfer payout to driver",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=fee, actual_fee_currency="KES"))
        count += 1

    # --- Stripe / Cross-border correct (20 correct) ---
    for i in range(20):
        ts = random_date(DATE_START, DATE_END)
        amount = random_amount(10, 3000)
        fee = calc_correct_fee(amount, "stripe", rules, is_cross_border=True)

        txn = Transaction(
            external_id=next_ext_id("TXN_STRIPE"),
            processor_id=proc_map["stripe"].id,
            amount=amount,
            currency="USD",
            payment_method=PaymentMethod.CARD_VISA,
            transaction_type=TransactionType.COLLECTION,
            is_cross_border=True,
            source_currency="USD",
            target_currency="KES",
            merchant_id=f"MERCH_{random.randint(1, 50):03d}",
            description="Cross-border card payment USD→KES",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=fee, actual_fee_currency="USD"))
        count += 1

    # --- Airtel Money regional currencies (20 correct per currency) ---
    regional_configs = [
        ("UGX", "airtel_ugx", "TXN_UGX", 2000, 500000, "Kampala"),
        ("TZS", "airtel_tzs", "TXN_TZS", 1500, 400000, "Dar es Salaam"),
        ("RWF", "airtel_rwf", "TXN_RWF", 1000, 350000, "Kigali"),
    ]
    for currency, rule_key, id_prefix, low, high, city in regional_configs:
        for i in range(20):
            ts = random_date(DATE_START, DATE_END)
            amount = random_amount(low, high)
            fee = calc_correct_fee(amount, rule_key, rules)

            txn = Transaction(
                external_id=next_ext_id(id_prefix),
                processor_id=proc_map["airtel_money"].id,
                amount=amount,
                currency=currency,
                payment_method=PaymentMethod.AIRTEL_MONEY,
                transaction_type=random.choice([TransactionType.PAYOUT, TransactionType.COLLECTION]),
                is_cross_border=False,
                merchant_id=f"MERCH_{random.randint(1, 50):03d}",
                driver_id=f"DRV_{random.randint(1, 200):03d}",
                description=f"Airtel Money transfer - {city}",
                timestamp=ts,
            )
            db.add(txn)
            db.flush()
            db.add(FeeRecord(transaction_id=txn.id, actual_fee=fee, actual_fee_currency=currency))
            count += 1

    db.commit()
    return count


def create_regional_overcharges(db, proc_map, rules) -> int:
    """Create overcharged Airtel Money transactions in UGX, TZS, and RWF."""
    count = 0
    regional_configs = [
        ("UGX", "TXN_UGX", 5000, 200000, 2.5),
        ("TZS", "TXN_TZS", 4000, 150000, 2.4),
        ("RWF", "TXN_RWF", 3000, 120000, 2.3),
    ]
    for currency, id_prefix, low, high, wrong_pct in regional_configs:
        for _ in range(2):
            ts = random_date(DATE_START, DATE_END)
            amount = random_amount(low, high)
            wrong_fee = round(amount * (wrong_pct / 100), 2)

            txn = Transaction(
                external_id=next_ext_id(id_prefix),
                processor_id=proc_map["airtel_money"].id,
                amount=amount,
                currency=currency,
                payment_method=PaymentMethod.AIRTEL_MONEY,
                transaction_type=TransactionType.COLLECTION,
                is_cross_border=False,
                merchant_id=f"MERCH_{random.randint(1, 50):03d}",
                description=f"Airtel Money {currency} - OVERCHARGED",
                timestamp=ts,
            )
            db.add(txn)
            db.flush()
            db.add(FeeRecord(transaction_id=txn.id, actual_fee=wrong_fee, actual_fee_currency=currency))
            count += 1

    db.commit()
    return count


def create_uganda_double_charge(db, proc_map, rules) -> int:
    """Uganda cross-border fee report duplicate — same txn, different fees."""
    count = 0
    ts = random_date(DATE_START, DATE_END)
    amount = random_amount(10000, 150000)
    ext_id = next_ext_id("TXN_UGX_DUP")
    correct_fee = round(amount * (1.8 / 100), 2)

    txn1 = Transaction(
        external_id=ext_id,
        processor_id=proc_map["airtel_money"].id,
        amount=amount,
        currency="UGX",
        payment_method=PaymentMethod.AIRTEL_MONEY,
        transaction_type=TransactionType.COLLECTION,
        is_cross_border=True,
        source_currency="KES",
        target_currency="UGX",
        merchant_id=f"MERCH_{random.randint(1, 50):03d}",
        description="Uganda cross-border collection - DUPLICATE #1",
        timestamp=ts,
    )
    db.add(txn1)
    db.flush()
    db.add(FeeRecord(transaction_id=txn1.id, actual_fee=correct_fee, actual_fee_currency="UGX"))

    different_fee = round(correct_fee * random.uniform(1.15, 1.35), 2)
    txn2 = Transaction(
        external_id=ext_id,
        processor_id=proc_map["airtel_money"].id,
        amount=amount,
        currency="UGX",
        payment_method=PaymentMethod.AIRTEL_MONEY,
        transaction_type=TransactionType.COLLECTION,
        is_cross_border=True,
        source_currency="KES",
        target_currency="UGX",
        merchant_id=txn1.merchant_id,
        description="Uganda cross-border collection - DUPLICATE #2 (different fee)",
        timestamp=ts + timedelta(seconds=random.randint(10, 45)),
    )
    db.add(txn2)
    db.flush()
    db.add(FeeRecord(transaction_id=txn2.id, actual_fee=different_fee, actual_fee_currency="UGX"))
    count += 2

    db.commit()
    return count


def create_overcharged_percentage(db, proc_map, rules) -> int:
    """Create 18 transactions with incorrect percentage rates."""
    count = 0

    # 10 M-Pesa at 2.2% instead of 1.5%
    for i in range(10):
        ts = random_date(MPESA_RATE_CHANGE, DATE_END)  # After rate change
        amount = random_amount(1000, 80000)
        wrong_fee = round(amount * (2.2 / 100), 2)  # 2.2% instead of 1.5%

        txn = Transaction(
            external_id=next_ext_id("TXN_MPESA"),
            processor_id=proc_map["mpesa"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.MPESA,
            transaction_type=TransactionType.PAYOUT,
            is_cross_border=False,
            driver_id=f"DRV_{random.randint(1, 200):03d}",
            description="M-Pesa payout - OVERCHARGED",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=wrong_fee, actual_fee_currency="KES"))
        count += 1

    # 5 Airtel Money at 2.5% instead of 1.8%
    for i in range(5):
        ts = random_date(DATE_START, DATE_END)
        amount = random_amount(2000, 60000)
        wrong_fee = round(amount * (2.5 / 100), 2)  # 2.5% instead of 1.8%

        txn = Transaction(
            external_id=next_ext_id("TXN_AIRTEL"),
            processor_id=proc_map["airtel_money"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.AIRTEL_MONEY,
            transaction_type=TransactionType.COLLECTION,
            is_cross_border=False,
            merchant_id=f"MERCH_{random.randint(1, 50):03d}",
            description="Airtel Money collection - OVERCHARGED",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=wrong_fee, actual_fee_currency="KES"))
        count += 1

    # 3 Flutterwave at wrong tier rate
    for i in range(3):
        ts = random_date(DATE_START, DATE_END)
        # Amount in mid tier (5000-50000) but charged at low tier rate (2.5%)
        amount = random_amount(8000, 40000)
        wrong_fee = round(amount * (2.5 / 100), 2)  # Should be 1.8%

        txn = Transaction(
            external_id=next_ext_id("TXN_VISA"),
            processor_id=proc_map["flutterwave"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.CARD_VISA,
            transaction_type=TransactionType.COLLECTION,
            is_cross_border=False,
            merchant_id=f"MERCH_{random.randint(1, 50):03d}",
            description="Visa card payment - WRONG TIER RATE",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=wrong_fee, actual_fee_currency="KES"))
        count += 1

    db.commit()
    return count


def create_unexpected_flat_fees(db, proc_map, rules) -> int:
    """Create 8 Paystack transactions with unexpected flat fee additions."""
    count = 0

    for i in range(8):
        ts = random_date(DATE_START, DATE_END)
        # Amount >= 10000 KES — should be percentage only (1.5%)
        amount = random_amount(15000, 150000)
        # But charged percentage + flat (1.5% + 30 KES)
        wrong_fee = round(amount * (1.5 / 100) + 30, 2)

        txn = Transaction(
            external_id=next_ext_id("TXN_MC"),
            processor_id=proc_map["paystack"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.CARD_MASTERCARD,
            transaction_type=TransactionType.COLLECTION,
            is_cross_border=False,
            merchant_id=f"MERCH_{random.randint(1, 50):03d}",
            description="Mastercard payment - UNEXPECTED FLAT FEE",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=wrong_fee, actual_fee_currency="KES"))
        count += 1

    db.commit()
    return count


def create_double_charges(db, proc_map, rules) -> int:
    """Create 5 pairs of duplicate transactions (10 records total, 5 unique doubles)."""
    count = 0

    for i in range(5):
        ts = random_date(DATE_START, DATE_END)
        amount = random_amount(3000, 50000)
        ext_id = next_ext_id("TXN_MPESA")

        # First occurrence — with correct fee
        correct_fee = round(amount * (1.5 / 100), 2)
        txn1 = Transaction(
            external_id=ext_id,
            processor_id=proc_map["mpesa"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.MPESA,
            transaction_type=TransactionType.PAYOUT,
            is_cross_border=False,
            driver_id=f"DRV_{random.randint(1, 200):03d}",
            description=f"M-Pesa payout - DUPLICATE #{i+1}a",
            timestamp=ts,
        )
        db.add(txn1)
        db.flush()
        db.add(FeeRecord(transaction_id=txn1.id, actual_fee=correct_fee, actual_fee_currency="KES"))

        # Second occurrence — same ext_id, slightly different fee, ~20s later
        different_fee = round(correct_fee * random.uniform(1.1, 1.4), 2)
        txn2 = Transaction(
            external_id=ext_id,  # SAME external_id
            processor_id=proc_map["mpesa"].id,
            amount=amount,
            currency="KES",
            payment_method=PaymentMethod.MPESA,
            transaction_type=TransactionType.PAYOUT,
            is_cross_border=False,
            driver_id=txn1.driver_id,
            description=f"M-Pesa payout - DUPLICATE #{i+1}b",
            timestamp=ts + timedelta(seconds=random.randint(5, 30)),
        )
        db.add(txn2)
        db.flush()
        db.add(FeeRecord(transaction_id=txn2.id, actual_fee=different_fee, actual_fee_currency="KES"))
        count += 2

    db.commit()
    return count


def create_cross_border_markup_errors(db, proc_map, rules) -> int:
    """Create 12 Stripe cross-border transactions with inconsistent markups."""
    count = 0
    wrong_markups = [2.5, 3.2, 2.8, 3.0, 2.5, 3.2, 2.5, 3.2, 2.8, 3.0, 2.5, 3.2]

    for i in range(12):
        ts = random_date(DATE_START, DATE_END)
        amount = random_amount(20, 2500)
        # Correct: 2.0% base + 1.8% markup = 3.8%
        # Wrong: 2.0% base + variable markup
        markup = wrong_markups[i]
        wrong_fee = round(amount * (2.0 / 100) + amount * (markup / 100), 2)

        txn = Transaction(
            external_id=next_ext_id("TXN_STRIPE"),
            processor_id=proc_map["stripe"].id,
            amount=amount,
            currency="USD",
            payment_method=PaymentMethod.CARD_VISA,
            transaction_type=TransactionType.COLLECTION,
            is_cross_border=True,
            source_currency="USD",
            target_currency="KES",
            merchant_id=f"MERCH_{random.randint(1, 50):03d}",
            description=f"Cross-border payment - WRONG MARKUP ({markup}% instead of 1.8%)",
            timestamp=ts,
        )
        db.add(txn)
        db.flush()
        db.add(FeeRecord(transaction_id=txn.id, actual_fee=wrong_fee, actual_fee_currency="USD"))
        count += 1

    db.commit()
    return count


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def seed_all(db) -> dict:
    """Populate a database session with full test data. Returns summary counts."""
    proc_map = create_processors(db)
    rules = create_pricing_rules(db, proc_map)
    correct_count = create_correct_transactions(db, proc_map, rules)
    overcharged = create_overcharged_percentage(db, proc_map, rules)
    flat_fees = create_unexpected_flat_fees(db, proc_map, rules)
    doubles = create_double_charges(db, proc_map, rules)
    cross_border = create_cross_border_markup_errors(db, proc_map, rules)
    regional_over = create_regional_overcharges(db, proc_map, rules)
    uganda_dupes = create_uganda_double_charge(db, proc_map, rules)

    total_txns = (
        correct_count + overcharged + flat_fees + doubles
        + cross_border + regional_over + uganda_dupes
    )
    total_discrepancies = (
        overcharged + flat_fees + doubles + cross_border
        + regional_over + uganda_dupes
    )

    return {
        "processors": len(proc_map),
        "pricing_rules": len(rules),
        "total_transactions": total_txns,
        "correct_count": correct_count,
        "total_discrepancies": total_discrepancies,
        "overcharged": overcharged + regional_over,
        "flat_fees": flat_fees,
        "double_charges": doubles + uganda_dupes,
        "cross_border": cross_border,
    }


def main():
    print("=" * 60)
    print("  Zamara Fee Audit Engine — Seeding Test Data")
    print("=" * 60)
    print()

    # Drop and recreate all tables
    print("🗄️  Recreating database tables...")
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        print("📡 Creating payment processors...")
        print("📋 Creating pricing rules (contracts)...")
        print("💳 Generating correct transactions...")
        print("⚠️  Injecting intentional discrepancies...")

        summary = seed_all(db)

        print(f"   ✅ {summary['processors']} processors created")
        print(f"   ✅ {summary['pricing_rules']} pricing rules created")
        print(f"   ✅ {summary['correct_count']} correct transactions created")
        print(f"   🔴 {summary['overcharged']} overcharged percentage transactions")
        print(f"   🟠 {summary['flat_fees']} unexpected flat fee transactions")
        print(
            f"   🟡 {summary['double_charges']} double-charge transactions "
            f"({summary['double_charges'] // 2} pairs)"
        )
        print(f"   🟣 {summary['cross_border']} incorrect cross-border markup transactions")

        print()
        print("=" * 60)
        print("  Summary")
        print("=" * 60)
        print(f"  Processors:                {summary['processors']}")
        print(f"  Pricing Rules:             {summary['pricing_rules']}")
        print(f"  Total Transactions:        {summary['total_transactions']}")
        print(f"  ├─ Correct:                {summary['correct_count']}")
        print(f"  └─ With Discrepancies:     {summary['total_discrepancies']}")
        print(f"     ├─ Overcharged %:       {summary['overcharged']}")
        print(f"     ├─ Unexpected Flat Fee: {summary['flat_fees']}")
        print(
            f"     ├─ Double Charges:      {summary['double_charges']} "
            f"({summary['double_charges'] // 2} pairs)"
        )
        print(f"     └─ Cross-Border Markup: {summary['cross_border']}")
        print("=" * 60)
        print()
        print("✅ Database seeded successfully!")
        print(f"   Database file: data/zamara_audit.db")

    finally:
        db.close()


if __name__ == "__main__":
    main()
