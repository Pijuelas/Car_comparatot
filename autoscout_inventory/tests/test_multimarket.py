import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
import app as webapp
from autoscout_scraper.database import Database
from autoscout_scraper.models import ScrapedListing
from autoscout_scraper.normalize import market_from_portal


def add_listing(db, url, make, model, year, price, km, fuel="diesel"):
    item = ScrapedListing(
        source_url=url, title=f"{make} {model}", make=make, model=model,
        year=year, price_eur=price, mileage_km=km, fuel=fuel,
    )
    db.save_listing(item)


def test_market_mapping():
    assert market_from_portal("autoscout24.de") == "Germany"
    assert market_from_portal("milanuncios.com") == "Spain"
    assert market_from_portal("es.wallapop.com") == "Spain"
    assert market_from_portal("unknown.example") == "Unknown"


def test_database_filters_and_automatic_comparison(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "DB_PATH", tmp_path / "test.sqlite")
    db = Database(webapp.DB_PATH)
    add_listing(db, "https://www.autoscout24.de/angebote/audi-a4-de-1", "Audi", "A4", 2018, 12000, 110000)
    add_listing(db, "https://www.milanuncios.com/coches/audi-a4-es-2", "Audi", "A4", 2019, 14500, 90000)
    add_listing(db, "https://www.autoscout24.de/angebote/bmw-320-de-3", "BMW", "320", 2016, 10000, 160000)
    db.conn.close()

    client = TestClient(webapp.app)
    filtered = client.get("/api/vehicles", params={"market": "Germany", "make": "Audi"})
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["market_country"] == "Germany"

    comparison = client.get("/api/compare").json()
    assert comparison["matched_models"] == 1
    pair = comparison["pairs"][0]
    assert pair["make"] == "Audi"
    assert pair["price_difference_eur"] == 2500
    assert pair["mileage_difference_km"] == -20000


def test_comparator_respects_year_tolerance(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "DB_PATH", tmp_path / "test.sqlite")
    db = Database(webapp.DB_PATH)
    add_listing(db, "https://www.autoscout24.de/angebote/vw-golf-de-1", "Volkswagen", "Golf", 2012, 7000, 150000)
    add_listing(db, "https://www.milanuncios.com/coches/vw-golf-es-2", "Volkswagen", "Golf", 2018, 9500, 100000)
    db.conn.close()
    client = TestClient(webapp.app)
    assert client.get("/api/compare", params={"year_tolerance": 2}).json()["matched_models"] == 0
    assert client.get("/api/compare", params={"year_tolerance": 6}).json()["matched_models"] == 1


def test_comparator_can_filter_different_conditions_per_market(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "DB_PATH", tmp_path / "conditions.sqlite")
    db = Database(webapp.DB_PATH)
    add_listing(db, "https://www.autoscout24.de/angebote/seat-leon-de", "SEAT", "Leon", 2020, 13000, 80000)
    add_listing(db, "https://www.milanuncios.com/coches/seat-leon-es", "SEAT", "Leon", 2020, 15000, 70000)
    db.conn.execute("INSERT INTO vehicle_history(listing_id,label,declared_condition) VALUES(1,'condition','good')")
    db.conn.execute("INSERT INTO vehicle_history(listing_id,label,declared_condition) VALUES(2,'condition','excellent')")
    db.conn.commit(); db.conn.close()
    client = TestClient(webapp.app)
    result = client.get("/api/compare", params={"condition_germany": "good", "condition_spain": "excellent"}).json()
    assert result["matched_models"] == 1
