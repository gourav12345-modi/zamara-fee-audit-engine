"""Integration tests for the Fee Audit Engine REST API."""
import pytest

from data.seed import seed_all
from tests.conftest import _create_test_engine
from app.database import Base
from sqlalchemy.orm import sessionmaker


@pytest.fixture(scope="module")
def seeded_summary():
    engine = _create_test_engine()
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    db = Session()
    summary = seed_all(db)
    db.close()
    return summary


class TestHealthAndDocs:
    def test_root_endpoint(self, client):
        response = client.get("/")
        assert response.status_code == 200
        assert response.json()["name"] == "Zamara Fee Audit Engine"

    def test_health_check(self, client):
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"


class TestAuditWorkflow:
    def test_run_audit(self, client, seeded_summary):
        response = client.post("/api/v1/audit/run")
        assert response.status_code == 200
        data = response.json()
        assert data["transactions_audited"] == seeded_summary["total_transactions"]
        assert data["fee_discrepancies_found"] > 0
        assert data["double_charges_detected"] > 0
        assert data["total_discrepancies_found"] > data["fee_discrepancies_found"]
        assert (
            data["transactions_audited"]
            == data["total_correct"] + data["total_discrepancies_found"]
        )

    def test_run_audit_matches_report(self, client):
        run_data = client.post("/api/v1/audit/run").json()
        report = client.get("/api/v1/audit/report").json()
        assert run_data["total_discrepancies_found"] == report["total_discrepancies_found"]
        assert run_data["transactions_audited"] == report["total_transactions_audited"]
        assert run_data["total_correct"] == report["total_correct"]
        assert run_data["double_charges_detected"] == sum(
            row["count"]
            for row in report["breakdown_by_type"]
            if row["discrepancy_type"] == "double_charge"
        )

    def test_audit_report_structure(self, client):
        client.post("/api/v1/audit/run")
        response = client.get("/api/v1/audit/report")
        assert response.status_code == 200

        report = response.json()
        assert report["total_transactions_audited"] >= 380
        assert report["total_discrepancies_found"] > 0
        assert report["total_correct"] > 0
        assert "breakdown_by_type" in report
        assert "breakdown_by_processor" in report
        assert len(report["breakdown_by_type"]) >= 4

    def test_audit_stats(self, client):
        client.post("/api/v1/audit/run")
        response = client.get("/api/v1/audit/stats")
        assert response.status_code == 200

        stats = response.json()
        assert stats["total_transactions"] >= 380
        assert stats["total_flagged"] > 0
        assert stats["flag_rate_percent"] > 0
        assert stats["most_common_discrepancy_type"] is not None


class TestFlaggedQueries:
    @pytest.fixture(autouse=True)
    def run_audit(self, client):
        client.post("/api/v1/audit/run")

    def test_list_flagged_transactions(self, client):
        response = client.get("/api/v1/audit/flagged?page_size=10")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] > 0
        assert len(data["items"]) <= 10
        assert data["items"][0]["is_flagged"] is True

    def test_filter_by_discrepancy_type(self, client):
        response = client.get("/api/v1/audit/flagged?discrepancy_type=double_charge")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] > 0
        for item in data["items"]:
            assert item["discrepancy_type"] == "double_charge"

    def test_filter_by_currency_ugx(self, client):
        response = client.get("/api/v1/audit/flagged?currency=UGX")
        assert response.status_code == 200
        assert response.json()["total"] > 0

    def test_filter_by_min_confidence(self, client):
        response = client.get("/api/v1/audit/flagged?min_confidence=50&page_size=5")
        assert response.status_code == 200
        for item in response.json()["items"]:
            assert item["confidence_score"] >= 50

    def test_flagged_detail_endpoint(self, client):
        listed = client.get("/api/v1/audit/flagged?page_size=1").json()
        audit_id = listed["items"][0]["id"]
        response = client.get(f"/api/v1/audit/flagged/{audit_id}")
        assert response.status_code == 200

        detail = response.json()
        assert "audit" in detail
        assert "transaction" in detail
        assert detail["audit"]["details"] is not None


class TestTransactionsAndPricingRules:
    def test_list_transactions_multi_currency(self, client):
        for currency in ("KES", "UGX", "TZS", "RWF", "USD"):
            response = client.get(f"/api/v1/transactions?currency={currency}&page_size=1")
            assert response.status_code == 200
            assert response.json()["total"] > 0

    def test_list_pricing_rules(self, client):
        response = client.get("/api/v1/pricing-rules")
        assert response.status_code == 200
        rules = response.json()
        assert len(rules) == 11

    def test_mpesa_pricing_rule_versions(self, client):
        response = client.get("/api/v1/pricing-rules?processor_id=1")
        assert response.status_code == 200
        rules = response.json()
        mpesa_rules = [r for r in rules if r["payment_method"] == "mpesa"]
        assert len(mpesa_rules) == 2
        percentages = sorted(r["percentage"] for r in mpesa_rules)
        assert percentages == [1.5, 1.8]
