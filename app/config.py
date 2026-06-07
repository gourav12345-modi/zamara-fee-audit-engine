"""Application configuration settings."""
from pydantic_settings import BaseSettings
from pathlib import Path
import os


class Settings(BaseSettings):
    """Global settings loaded from environment variables or defaults."""

    # Database
    DATABASE_URL: str = f"sqlite:///{Path(__file__).resolve().parent.parent / 'data' / 'zamara_audit.db'}"

    # Audit tolerance
    # A discrepancy is flagged if |actual - expected| exceeds max(absolute, expected × percentage)
    TOLERANCE_ABSOLUTE: float = 0.01  # In transaction currency units (e.g., 0.01 KES)
    TOLERANCE_PERCENTAGE: float = 0.005  # 0.5% of expected fee

    # Double-charge detection
    DOUBLE_CHARGE_TIME_WINDOW_SECONDS: int = 60  # Max seconds between potential duplicates
    DOUBLE_CHARGE_AMOUNT_TOLERANCE: float = 0.01  # 1% amount similarity

    # API
    API_V1_PREFIX: str = "/api/v1"
    PROJECT_NAME: str = "Zamara Fee Audit Engine"
    VERSION: str = "1.0.0"

    class Config:
        env_prefix = "ZAMARA_"


settings = Settings()
