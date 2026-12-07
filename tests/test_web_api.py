"""Smoke tests for the local web panel API."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from app import app, SearchRequest, autoscout_search_url

client = TestClient(app)


def test_health_and_brand_catalog():
    page = client.get("/")
    assert page.status_code == 200
    assert "Nueva recopilación" in page.text
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["version"] == "8.0.0"
    brands = client.get("/api/brands").json()["brands"]
    assert "Audi" in brands and "Škoda" in brands


def test_brand_slug_and_filter_query():
    request = SearchRequest(
        brands=["Škoda"], price_min=5000, price_max=15000,
        mileage_min=50000, mileage_max=150000, max_pages=3,
    )
    url = autoscout_search_url("Škoda", request)
    assert "/lst/skoda?" in url
    assert "pricefrom=5000" in url
    assert "priceto=15000" in url
    assert "kmfrom=50000" in url
    assert "kmto=150000" in url
