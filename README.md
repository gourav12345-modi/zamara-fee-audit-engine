# Zamara Logistics — Fee Audit Engine

A backend service that ingests transaction data and processor fee reports, validates fees against contractual pricing rules, detects discrepancies, and exposes a REST API for investigation and reporting.

---

## Quick Start

```bash
# 1. Install dependencies
pip3 install -r requirements.txt

# 2. Seed the database with test data (386 transactions, 56 discrepancies)
python3 -m data.seed

# 3. Start the API server
./run.sh
# OR: python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 4. Trigger a full fee audit
curl -X POST http://localhost:8000/api/v1/audit/run

# 5. View the audit report
curl http://localhost:8000/api/v1/audit/report

# 6. Browse interactive API docs
open http://localhost:8000/docs
```

---

## Deploy on Railway (free tier)

1. Go to [railway.app](https://railway.app) and sign in with GitHub.
2. **New Project** → **Deploy from GitHub repo** → select `gourav12345-modi/zamara-fee-audit-engine`.
3. Railway auto-detects Python from `requirements.txt` and uses `railway.toml` + `start.sh`.
4. After deploy, open **Settings → Networking → Generate Domain** to get a public URL.
5. Visit `https://<your-app>.up.railway.app/docs` for the API.

The start script seeds the database on each deploy (SQLite is ephemeral on Railway).

**Quick test after deploy:**
```bash
curl -X POST https://<your-app>.up.railway.app/api/v1/audit/run
curl https://<your-app>.up.railway.app/api/v1/audit/report
```

---

## Architecture

```
app/
├── config.py              # Settings (tolerance thresholds, DB path, API prefix)
├── database.py            # SQLAlchemy engine + session dependency
├── models.py              # ORM models (Processor, PricingRule, Transaction, FeeRecord, AuditResult)
├── schemas.py             # Pydantic request/response schemas
├── routers/
│   ├── pricing_rules.py   # CRUD for pricing contracts
│   ├── transactions.py    # Bulk upload + paginated listing
│   └── audit.py           # Audit trigger, flagged queries, reports
└── services/
    ├── fee_calculator.py         # Core fee calculation engine (all 4 fee types)
    ├── discrepancy_detector.py   # Compare expected vs actual, categorize discrepancies
    ├── double_charge_detector.py # Exact + fuzzy duplicate detection
    ├── confidence_scorer.py      # Priority scoring (0-100) for flagged items
    └── report_generator.py       # Summary reports and aggregate stats

data/
└── seed.py          # Generates 386 realistic test transactions with intentional discrepancies

tests/
├── conftest.py                  # Shared fixtures (in-memory DB + TestClient)
├── test_fee_calculator.py       # Unit tests for fee calculation engine
├── test_discrepancy_detector.py # Unit tests for discrepancy detection
├── test_pricing_rule_matching.py # Pricing rule versioning & currency matching
├── test_double_charge_detector.py # Double-charge reclassification metadata
└── test_api_integration.py      # End-to-end API workflow tests
```

### Tech Stack

| Layer | Choice |
|---|---|
| Language | Python 3.10 |
| Framework | FastAPI |
| Database | SQLite via SQLAlchemy 2.0 |
| Validation | Pydantic v2 |
| Test data | Faker + custom seed script |

### Key Design Decisions

1. **SQLite for zero-config** — The DB is a single file (`data/zamara_audit.db`). Switch to Postgres by changing `ZAMARA_DATABASE_URL` env var.
2. **Configurable tolerance** — Discrepancy threshold is `max(TOLERANCE_ABSOLUTE, expected_fee × TOLERANCE_PERCENTAGE)`. Defaults: 0.01 currency units or 0.5%. Override with env vars.
3. **Versioned pricing rules** — Rules have `effective_from`/`effective_to` dates. The engine uses the rule that was active at the time of each transaction (e.g., M-Pesa changed from 1.8% → 1.5% on 2024-03-01).
4. **Two-phase audit** — `POST /audit/run` first runs fee-based discrepancy detection, then runs the double-charge detector. Double-charge flags override fee-mismatch flags.
5. **Confidence scores (0–100)** — Each flagged discrepancy gets a score based on discrepancy magnitude, pattern frequency, tier-boundary proximity, and transaction size to help prioritize investigation.

---

## API Reference

Base URL: `http://localhost:8000/api/v1`  
Interactive docs: `http://localhost:8000/docs`

### Pricing Rules

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/pricing-rules` | Create a new pricing rule |
| `GET` | `/pricing-rules` | List rules (filter: `processor_id`, `payment_method`) |
| `GET` | `/pricing-rules/{id}` | Get a single rule by ID |

### Transactions

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/transactions/bulk` | Bulk-upload transactions + fees |
| `GET` | `/transactions` | List transactions (filter: `processor_id`, `currency`, `payment_method`, `is_cross_border`) |
| `GET` | `/transactions/{id}` | Get single transaction with fee record |

### Audit

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/audit/run` | **Trigger a full audit** — clears previous results and re-runs |
| `GET` | `/audit/flagged` | Get flagged transactions (filterable) |
| `GET` | `/audit/flagged/{id}` | Detailed audit result with full breakdown |
| `GET` | `/audit/stats` | Aggregate statistics (flag rate, avg overcharge, etc.) |
| `GET` | `/audit/report` | Full audit report with financial impact |

---

## Example API Calls

### 1. Run the audit

```bash
curl -X POST http://localhost:8000/api/v1/audit/run
```

```json
{
  "message": "Audit completed successfully",
  "transactions_audited": 386,
  "total_correct": 330,
  "fee_discrepancies_found": 50,
  "double_charges_detected": 12,
  "total_discrepancies_found": 56
}
```

`fee_discrepancies_found` is phase 1 only (fee mismatch). `total_discrepancies_found` is the final count after double-charge detection and matches `GET /audit/report`.

### 2. Get the audit report (financial impact summary)

```bash
curl http://localhost:8000/api/v1/audit/report
```

```json
{
  "total_transactions_audited": 386,
  "total_discrepancies_found": 56,
  "total_correct": 330,
  "total_overcharged_amount_usd": 201.99,
  "total_undercharged_amount_usd": 0.0,
  "net_financial_impact_usd": 201.99,
  "breakdown_by_type": [
    {"discrepancy_type": "overcharged_percentage", "count": 21, "total_overcharge_usd": 28.63},
    {"discrepancy_type": "double_charge", "count": 12, "total_overcharge_usd": 3.32},
    {"discrepancy_type": "incorrect_cross_border_markup", "count": 12, "total_overcharge_usd": 165.0},
    {"discrepancy_type": "unexpected_flat_fee", "count": 8, "total_overcharge_usd": 1.66},
    {"discrepancy_type": "incorrect_tiered_rate", "count": 3, "total_overcharge_usd": 3.39}
  ],
  "breakdown_by_processor": [
    {"processor_code": "mpesa", "count": 20, "total_overcharge_usd": 25.0},
    {"processor_code": "airtel_money", "count": 13, "total_overcharge_usd": 6.95},
    {"processor_code": "stripe", "count": 12, "total_overcharge_usd": 165.0},
    {"processor_code": "paystack", "count": 8, "total_overcharge_usd": 1.66},
    {"processor_code": "flutterwave", "count": 3, "total_overcharge_usd": 3.39}
  ]
}
```

### 3. Query flagged transactions — filter by processor

```bash
curl "http://localhost:8000/api/v1/audit/flagged?processor_id=1&page_size=5"
```

### 4. Filter by discrepancy type

```bash
curl "http://localhost:8000/api/v1/audit/flagged?discrepancy_type=double_charge"
curl "http://localhost:8000/api/v1/audit/flagged?discrepancy_type=incorrect_cross_border_markup"
curl "http://localhost:8000/api/v1/audit/flagged?discrepancy_type=unexpected_flat_fee"
```

### 5. Filter by date range

```bash
curl "http://localhost:8000/api/v1/audit/flagged?date_from=2024-01-01T00:00:00&date_to=2024-03-31T23:59:59"
```

### 6. Filter by minimum confidence score (investigation priority)

```bash
curl "http://localhost:8000/api/v1/audit/flagged?min_confidence=85&page_size=10"
```

### 7. Get detailed breakdown for a single flagged transaction

```bash
curl http://localhost:8000/api/v1/audit/flagged/271
```

```json
{
  "audit": {
    "expected_fee": 601.96,
    "actual_fee": 882.88,
    "discrepancy_amount": 280.92,
    "discrepancy_amount_usd": 1.94,
    "discrepancy_type": "overcharged_percentage",
    "confidence_score": 85,
    "details": {
      "calculation": "1.5% of 40130.96 KES = 601.96",
      "reason": "Overcharged by 280.92: expected 601.96 but charged 882.88"
    }
  },
  "transaction": {
    "external_id": "TXN_MPESA_000081",
    "amount": 40130.96,
    "currency": "KES",
    "payment_method": "mpesa"
  },
  "pricing_rule": {
    "fee_type": "percentage",
    "percentage": 1.5,
    "effective_from": "2024-03-01T00:00:00"
  },
  "processor": {
    "name": "Safaricom M-Pesa",
    "code": "mpesa"
  }
}
```

### 8. Aggregate statistics

```bash
curl http://localhost:8000/api/v1/audit/stats
```

### 9. View pricing rules for M-Pesa (showing version history)

```bash
curl "http://localhost:8000/api/v1/pricing-rules?processor_id=1"
```

### 10. Filter cross-border transactions

```bash
curl "http://localhost:8000/api/v1/transactions?is_cross_border=true&page_size=10"
```

### 11. Filter regional currency transactions (UGX, TZS, RWF)

```bash
curl "http://localhost:8000/api/v1/transactions?currency=UGX&page_size=10"
curl "http://localhost:8000/api/v1/audit/flagged?currency=UGX"
```

---

## Test Data

The seed script (`data/seed.py`) generates realistic East African payment data with `random.seed(42)` for reproducibility.

### Processors & Contracts

| Processor | Method | Fee Structure | Contract |
|---|---|---|---|
| Safaricom M-Pesa | Mobile Money | Percentage | 1.8% until Feb 2024, then **1.5%** (versioned) |
| Airtel Money | Mobile Money | Percentage | 1.8% (KES, UGX, TZS, RWF) |
| Flutterwave | Visa Card | Tiered | <5K KES: 2.5% / 5K–50K: 1.8% / 50K+: 1.2% |
| Paystack | Mastercard | Conditional | <10K KES: 2.9%+30 KES / ≥10K KES: 1.5% |
| Pesalink | Bank Transfer | Flat | 50 KES flat fee |
| Stripe | International | Percentage + Markup | 2.0% + 1.8% cross-border |

### Intentional Discrepancies Injected

| Type | Count | Description |
|---|---|---|
| Overcharged percentage | 24 | M-Pesa at 2.2%, Airtel at 2.5%, Flutterwave wrong tier, UGX/TZS/RWF regional |
| Unexpected flat fee | 8 | Paystack large txns charged flat fee they shouldn't be |
| Double charges | 12 (6 pairs) | Same `external_id`, different fees (5 M-Pesa + 1 Uganda UGX cross-border) |
| Incorrect cross-border markup | 12 | Stripe at 2.5% or 3.2% instead of 1.8% |
| **Correct transactions** | **330** | Validates no false positives (incl. 60 regional UGX/TZS/RWF) |

### Currencies

| Currency | Country | Approx Rate |
|---|---|---|
| KES | Kenya | 1 USD = 145 KES |
| UGX | Uganda | 1 USD = 3,750 UGX |
| TZS | Tanzania | 1 USD = 2,500 TZS |
| RWF | Rwanda | 1 USD = 1,300 RWF |
| USD | International | Base currency |

---

## Running Tests

```bash
python3 -m pytest tests/ -v
```

44 tests covering:
- All 4 fee types (percentage, flat, percentage+flat, tiered)
- Cross-border markup addition
- Tier boundary edge cases
- Tolerance threshold logic (just inside = no flag, just outside = flag)
- Discrepancy categorization (overcharged, undercharged, cross-border markup)
- Pricing rule versioning (M-Pesa pre/post March 2024)
- Currency-specific rule matching (UGX vs KES)
- Double-charge reclassification metadata
- Full API workflow (audit run, report, flagged queries, multi-currency filters)

---

## Configuration

All settings can be overridden with `ZAMARA_` prefixed environment variables:

```bash
# Custom database path
ZAMARA_DATABASE_URL=sqlite:///path/to/custom.db

# Tighter tolerance (flag anything > 0.1% off)
ZAMARA_TOLERANCE_PERCENTAGE=0.001

# Wider absolute tolerance (allow up to 1 currency unit)
ZAMARA_TOLERANCE_ABSOLUTE=1.0

# Double-charge time window
ZAMARA_DOUBLE_CHARGE_TIME_WINDOW_SECONDS=120
```

---

## Discrepancy Types Reference

| Type | Description |
|---|---|
| `overcharged_percentage` | Percentage fee higher than contract |
| `undercharged_percentage` | Percentage fee lower than contract |
| `unexpected_flat_fee` | Flat fee charged when contract specifies percentage-only |
| `double_charge` | Same transaction billed twice (exact or fuzzy match) |
| `incorrect_cross_border_markup` | Cross-border conversion markup doesn't match contract |
| `incorrect_tiered_rate` | Wrong tier applied for transaction amount |
