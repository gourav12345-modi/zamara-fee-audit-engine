"""Zamara Fee Audit Engine — FastAPI application entrypoint."""

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import init_db
from app.routers import pricing_rules, transactions, audit

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description=(
        "Zamara Fee Audit Engine REST API for automated detection of payment "
        "processing fee discrepancies, double charges, and billing anomalies "
        "across multiple East African payment processors."
    ),
)

# CORS — allow all origins (internal audit tool)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    """Initialize the database and ensure required directories exist."""
    os.makedirs("data", exist_ok=True)
    init_db()


# Include routers under /api/v1 prefix
app.include_router(pricing_rules.router, prefix=settings.API_V1_PREFIX)
app.include_router(transactions.router, prefix=settings.API_V1_PREFIX)
app.include_router(audit.router, prefix=settings.API_V1_PREFIX)


@app.get("/", tags=["System"])
def root() -> dict:
    """Root endpoint returning basic API information."""
    return {
        "name": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "docs_url": "/docs",
    }


@app.get("/health", tags=["System"])
def health_check() -> dict:
    """Health check endpoint."""
    return {"status": "healthy"}
