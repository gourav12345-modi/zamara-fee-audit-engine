"""Currency conversion utilities for multi-currency fee auditing."""

# Approximate exchange rates to USD (as of test data generation).
# In production, these would come from a live FX feed or historical rate table.
EXCHANGE_RATES_TO_USD = {
    "USD": 1.0,
    "KES": 1 / 145.0,    # 1 USD ≈ 145 KES
    "UGX": 1 / 3750.0,   # 1 USD ≈ 3,750 UGX
    "TZS": 1 / 2500.0,   # 1 USD ≈ 2,500 TZS
    "RWF": 1 / 1300.0,   # 1 USD ≈ 1,300 RWF
}


def to_usd(amount: float, currency: str) -> float:
    """Convert an amount in any supported currency to USD equivalent."""
    rate = EXCHANGE_RATES_TO_USD.get(currency.upper())
    if rate is None:
        raise ValueError(f"Unsupported currency: {currency}")
    return round(amount * rate, 4)


def convert_currency(amount: float, from_currency: str, to_currency: str) -> float:
    """Convert between any two supported currencies via USD as intermediate."""
    if from_currency.upper() == to_currency.upper():
        return amount
    usd_amount = to_usd(amount, from_currency)
    to_rate = EXCHANGE_RATES_TO_USD.get(to_currency.upper())
    if to_rate is None:
        raise ValueError(f"Unsupported currency: {to_currency}")
    return round(usd_amount / to_rate, 4)


def get_usd_equivalent(amount: float, currency: str) -> float:
    """Get the USD equivalent for financial impact reporting."""
    return to_usd(amount, currency)
