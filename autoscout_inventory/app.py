"""FastAPI web interface for AutoScout Inventory.

The web collector reuses the same Playwright browser, extraction, normalization
and SQLite modules as the CLI. Search results stay open in one tab while each
vehicle is inspected in a temporary detail tab.
"""
from __future__ import annotations

import threading
import time
import unicodedata
import re
import uuid
from pathlib import Path
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from autoscout_scraper.browser import Browser
from autoscout_scraper.extractor import extract_listing
from autoscout_scraper.database import Database
from autoscout_scraper.search import listing_urls, click_next_page
from autoscout_scraper.normalize import canonical_url, market_from_portal

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "autoscout.db"
SELECTORS_PATH = ROOT / "config" / "selectors.json"

app = FastAPI(title="AutoScout Inventory", version="8.0.0")
JOBS: dict[str, dict] = {}
LOCK = threading.RLock()
ACTIVE_JOB: str | None = None

BRANDS = [
    "Audi", "BMW", "Mercedes-Benz", "Volkswagen", "SEAT", "Škoda",
    "Toyota", "Ford", "Opel", "Peugeot", "Renault", "Volvo", "Hyundai",
    "Kia", "Porsche", "Mazda", "Honda", "Nissan", "Dacia", "Citroën",
    "MINI", "Tesla",
]


class SearchRequest(BaseModel):
    brands: list[str] = Field(min_length=1)
    price_min: int | None = Field(default=None, ge=0)
    price_max: int | None = Field(default=None, ge=0)
    mileage_min: int | None = Field(default=None, ge=0)
    mileage_max: int | None = Field(default=None, ge=0)
    max_pages: int = Field(default=3, ge=1, le=20)


def _slugify_brand(brand: str) -> str:
    value = unicodedata.normalize("NFKD", brand)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return value.casefold().replace(" ", "-")


def autoscout_search_url(brand: str, req: SearchRequest) -> str:
    params = {
        "sort": "standard",
        "desc": "0",
        "ustate": "N,U",
        "cy": "D",
        "ocs_listing": "include",
        "damaged_listing": "exclude",
        "atype": "C",
    }
    if req.price_min is not None:
        params["pricefrom"] = str(req.price_min)
    if req.price_max is not None:
        params["priceto"] = str(req.price_max)
    if req.mileage_min is not None:
        params["kmfrom"] = str(req.mileage_min)
    if req.mileage_max is not None:
        params["kmto"] = str(req.mileage_max)
    return f"https://www.autoscout24.de/lst/{_slugify_brand(brand)}?{urlencode(params)}"


def _within(value, low, high) -> bool:
    if low is None and high is None:
        return True
    if value is None:
        return False
    return (low is None or value >= low) and (high is None or value <= high)


def _brand_key(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return "".join(ch for ch in value.casefold() if ch.isalnum())


def _job_update(job_id: str, **values):
    with LOCK:
        job = JOBS.get(job_id)
        if job is not None:
            job.update(values)


def _job_log(job_id: str, message: str):
    with LOCK:
        job = JOBS.get(job_id)
        if job is not None:
            logs = job.setdefault("logs", [])
            logs.append({"time": time.strftime("%H:%M:%S"), "message": message})
            del logs[:-100]
            job["message"] = message


def _scrape_detail(browser: Browser, db: Database, url: str, requested_brand: str):
    """Return one of saved/updated/filtered/invalid/error and its display text."""
    detail_page = browser.context.new_page()
    try:
        detail_page.set_default_timeout(browser.timeout_ms)
        detail_page.goto(url, wait_until="domcontentloaded")
        try:
            detail_page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:
            pass
        detail_page.wait_for_timeout(1200)
        browser.accept_cookies(detail_page)

        item = extract_listing(detail_page, url)
        title_check = (item.title or "").strip().casefold()
        error_phrases = (
            "keine internetverbindung", "keine verbindung",
            "seite nicht gefunden", "not found",
        )
        if any(phrase in title_check for phrase in error_phrases) or not (item.make or item.model):
            reason = "La página no parece un anuncio válido"
            db.event(url, "invalid", reason)
            return "invalid", f"[IGNORADO] {item.title or url} | {reason}"

        data = item.to_dict()
        actual_make = data.get("make") or ""
        brand_ok = not actual_make or _brand_key(actual_make) == _brand_key(requested_brand)
        # En la web solo deciden marca, precio y kilometraje. El resto de campos
        # se extraen y almacenan, pero nunca actúan como filtros.
        # Los rangos concretos se aplican en _worker, donde está la petición.
        return "extracted", (item, brand_ok)
    finally:
        detail_page.close()


def _worker(job_id: str, req: SearchRequest):
    global ACTIVE_JOB
    db = Database(DB_PATH)
    seen: set[str] = set()
    found = saved = updated = filtered = errors = pages_done = 0
    try:
        _job_update(job_id, status="running")
        _job_log(job_id, "Iniciando Chromium…")
        with Browser(headless=True) as browser:
            selectors = {}
            if SELECTORS_PATH.exists():
                import json
                selectors = json.loads(SELECTORS_PATH.read_text(encoding="utf-8"))

            for brand_index, brand in enumerate(req.brands, start=1):
                current = autoscout_search_url(brand, req)
                _job_update(job_id, current_brand=brand)
                _job_log(job_id, f"Buscando {brand} ({brand_index}/{len(req.brands)})…")
                search_page = browser.open(current)

                for page_no in range(1, req.max_pages + 1):
                    current = search_page.url
                    urls = listing_urls(search_page, current, selectors)
                    unique_urls: dict[str, str] = {}
                    for url in urls:
                        unique_urls.setdefault(canonical_url(url), url)
                    new_urls = [(key, url) for key, url in unique_urls.items() if key not in seen]
                    pages_done += 1
                    _job_update(
                        job_id,
                        pages_done=pages_done,
                        current_page=page_no,
                        detected=len(urls),
                        unique=len(unique_urls),
                        new=len(new_urls),
                    )
                    _job_log(
                        job_id,
                        f"{brand} · página {page_no}: {len(urls)} enlaces, "
                        f"{len(unique_urls)} únicos, {len(new_urls)} nuevos",
                    )

                    for clean_url, url in new_urls:
                        seen.add(clean_url)
                        found += 1
                        try:
                            result, payload = _scrape_detail(browser, db, url, brand)
                            if result == "extracted":
                                item, brand_ok = payload
                                data = item.to_dict()
                                price_ok = _within(data.get("price_eur"), req.price_min, req.price_max)
                                km_ok = _within(data.get("mileage_km"), req.mileage_min, req.mileage_max)
                                if brand_ok and price_ok and km_ok:
                                    _, was_existing = db.save_listing(item)
                                    status = "updated" if was_existing else "saved"
                                    db.event(url, status, (
                                        f"brand={brand}; price={data.get('price_eur')}; "
                                        f"km={data.get('mileage_km')}"
                                    ))
                                    if was_existing:
                                        updated += 1
                                        _job_log(job_id, f"[ACTUALIZADO] {item.title or url}")
                                    else:
                                        saved += 1
                                        _job_log(job_id, f"[GUARDADO] {item.title or url}")
                                else:
                                    reason = (
                                        f"marca_ok={brand_ok}; precio={data.get('price_eur')}; "
                                        f"km={data.get('mileage_km')}"
                                    )
                                    db.event(url, "filtered", reason)
                                    filtered += 1
                                    _job_log(job_id, f"[DESCARTADO] {item.title or url} | {reason}")
                            elif result == "invalid":
                                _job_log(job_id, payload)
                            else:
                                errors += 1
                                _job_log(job_id, f"[ERROR] Resultado inesperado al extraer {url}")
                        except Exception as exc:
                            db.event(url, "error", str(exc)[:500])
                            errors += 1
                            _job_log(job_id, f"[ERROR] {url}: {str(exc)[:240]}")

                        _job_update(
                            job_id, found=found, saved=saved, updated=updated,
                            filtered=filtered, errors=errors,
                        )
                        time.sleep(0.7)

                    if page_no >= req.max_pages:
                        break
                    if not new_urls and not urls:
                        _job_log(job_id, "No se han encontrado anuncios en esta página; se detiene esta marca.")
                        break

                    browser.accept_cookies(search_page)
                    old_url = search_page.url
                    if not click_next_page(search_page, selectors):
                        _job_log(job_id, "No se pudo confirmar la siguiente página o sus anuncios no cambiaron. Fin de esta marca.")
                        break
                    if search_page.url == old_url:
                        _job_log(job_id, "La URL de resultados no cambió; se detiene esta marca.")
                        break
                    _job_log(job_id, f"Página siguiente confirmada: {search_page.url}")

                search_page.close()

        _job_update(
            job_id, status="completed", message="Recopilación terminada.",
            found=found, saved=saved, updated=updated, filtered=filtered,
            errors=errors, pages_done=pages_done,
        )
        _job_log(job_id, "Recopilación terminada.")
    except Exception as exc:
        _job_update(
            job_id, status="failed", message=f"Error: {exc}",
            found=found, saved=saved, updated=updated, filtered=filtered,
            errors=errors, pages_done=pages_done,
        )
        _job_log(job_id, f"[ERROR GENERAL] {exc}")
    finally:
        db.conn.close()
        with LOCK:
            if ACTIVE_JOB == job_id:
                ACTIVE_JOB = None


@app.get("/", response_class=HTMLResponse)
def home():
    return (ROOT / "web" / "index.html").read_text(encoding="utf-8")


@app.get("/api/health")
def health():
    return {"ok": True, "version": app.version}


@app.get("/api/brands")
def brands():
    return {"brands": BRANDS}


@app.post("/api/search")
def start_search(req: SearchRequest):
    global ACTIVE_JOB
    if req.price_min is not None and req.price_max is not None and req.price_min > req.price_max:
        raise HTTPException(400, "El precio mínimo no puede superar al máximo.")
    if req.mileage_min is not None and req.mileage_max is not None and req.mileage_min > req.mileage_max:
        raise HTTPException(400, "El kilometraje mínimo no puede superar al máximo.")
    invalid = [brand for brand in req.brands if brand not in BRANDS]
    if invalid:
        raise HTTPException(400, f"Marcas no admitidas: {', '.join(invalid)}")

    with LOCK:
        if ACTIVE_JOB is not None:
            active = JOBS.get(ACTIVE_JOB, {})
            if active.get("status") in ("queued", "running"):
                raise HTTPException(409, "Ya hay una recopilación en curso. Espera a que termine.")
        job_id = uuid.uuid4().hex[:12]
        JOBS[job_id] = {
            "id": job_id, "status": "queued", "message": "En cola…",
            "found": 0, "saved": 0, "updated": 0, "filtered": 0,
            "errors": 0, "pages_done": 0, "detected": 0, "unique": 0,
            "new": 0, "logs": [],
        }
        ACTIVE_JOB = job_id

    threading.Thread(target=_worker, args=(job_id, req), daemon=True).start()
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    with LOCK:
        if job_id not in JOBS:
            raise HTTPException(404, "Trabajo no encontrado")
        return dict(JOBS[job_id])


def _distinct_values(db: Database, sql: str):
    return [row[0] for row in db.conn.execute(sql).fetchall() if row[0] not in (None, "")]


@app.get("/api/filter-options")
def filter_options():
    db = Database(DB_PATH)
    try:
        return {
            "makes": _distinct_values(db, "SELECT DISTINCT make FROM listings WHERE make<>'' ORDER BY make"),
            "models": _distinct_values(db, "SELECT DISTINCT model FROM listings WHERE model<>'' ORDER BY model"),
            "markets": _distinct_values(db, "SELECT DISTINCT market_country FROM listings ORDER BY market_country"),
            "portals": _distinct_values(db, "SELECT DISTINCT portal FROM listings ORDER BY portal"),
            "fuels": _distinct_values(db, "SELECT DISTINCT fuel FROM listings WHERE fuel<>'' ORDER BY fuel"),
            "transmissions": _distinct_values(db, "SELECT DISTINCT transmission FROM listings WHERE transmission<>'' ORDER BY transmission"),
            "body_types": _distinct_values(db, "SELECT DISTINCT body_type FROM listings WHERE body_type<>'' ORDER BY body_type"),
            "seller_types": _distinct_values(db, "SELECT DISTINCT seller_type FROM sellers WHERE seller_type<>'' ORDER BY seller_type"),
            "colors": _distinct_values(db, "SELECT DISTINCT color FROM listings WHERE color<>'' ORDER BY color"),
            "availabilities": _distinct_values(db, "SELECT DISTINCT availability FROM listings WHERE availability<>'' ORDER BY availability"),
            "equipment": _distinct_values(db, "SELECT DISTINCT name FROM equipment WHERE name<>'' ORDER BY name LIMIT 300"),
            "conditions": _distinct_values(db, "SELECT DISTINCT declared_condition FROM vehicle_history WHERE declared_condition<>'' ORDER BY declared_condition"),
        }
    finally:
        db.conn.close()


def _vehicle_query(filters: dict, *, limit: int, offset: int, order_by: str):
    db = Database(DB_PATH)
    try:
        clauses = ["1=1"]
        params: list = []
        exact_fields = {
            "market": "l.market_country", "portal": "l.portal", "make": "l.make",
            "model": "l.model", "fuel": "l.fuel", "transmission": "l.transmission",
            "body_type": "l.body_type", "seller_type": "s.seller_type",
            "availability": "l.availability", "color": "l.color",
        }
        for key, column in exact_fields.items():
            value = filters.get(key)
            if value:
                clauses.append(f"{column} = ?")
                params.append(value)
        if filters.get("search"):
            clauses.append("(l.title LIKE ? OR l.make LIKE ? OR l.model LIKE ? OR l.description LIKE ?)")
            term = f"%{filters['search']}%"
            params.extend([term, term, term, term])
        for key, column, op in (
            ("price_min", "l.price_eur", ">="), ("price_max", "l.price_eur", "<="),
            ("km_min", "l.mileage_km", ">="), ("km_max", "l.mileage_km", "<="),
            ("year_min", "l.year", ">="), ("year_max", "l.year", "<="),
        ):
            value = filters.get(key)
            if value is not None:
                clauses.append(f"{column} {op} ?")
                params.append(value)
        if filters.get("condition"):
            clauses.append("EXISTS (SELECT 1 FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.declared_condition LIKE ?)")
            params.append(f"%{filters['condition']}%")
        for key, column, op in (
            ("power_min", "l.power_hp", ">="), ("power_max", "l.power_hp", "<="),
            ("engine_cc_min", "l.engine_cc", ">="), ("engine_cc_max", "l.engine_cc", "<="),
            ("seller_rating_min", "s.rating", ">="),
        ):
            value = filters.get(key)
            if value is not None:
                clauses.append(f"{column} {op} ?")
                params.append(value)
        if filters.get("previous_owners_max") is not None:
            clauses.append("EXISTS (SELECT 1 FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.previous_owners<=?)")
            params.append(filters["previous_owners_max"])
        for key, column in (("financing_available", "l.financing_available"),
                            ("leasing_available", "l.leasing_available"),
                            ("sale_to_private", "s.sale_to_private"),
                            ("export_only", "s.export_only")):
            value = filters.get(key)
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(int(value))
        for key, column in (("warranty", "vh.warranty"),
                            ("accident_history", "vh.accident_history"),
                            ("service_history", "vh.service_history")):
            value = filters.get(key)
            if value:
                clauses.append(f"EXISTS (SELECT 1 FROM vehicle_history vh WHERE vh.listing_id=l.id AND {column} LIKE ?)")
                params.append(f"%{value}%")
        if filters.get("equipment"):
            clauses.append("EXISTS (SELECT 1 FROM equipment eq WHERE eq.listing_id=l.id AND eq.name LIKE ?)")
            params.append(f"%{filters['equipment']}%")
        if filters.get("sale_condition"):
            clauses.append("EXISTS (SELECT 1 FROM sale_conditions sc WHERE sc.listing_id=l.id AND (sc.label LIKE ? OR sc.value LIKE ?))")
            params.extend([f"%{filters['sale_condition']}%", f"%{filters['sale_condition']}%"] )

        sort_map = {
            "price_asc": "l.price_eur IS NULL, l.price_eur ASC",
            "price_desc": "l.price_eur IS NULL, l.price_eur DESC",
            "km_asc": "l.mileage_km IS NULL, l.mileage_km ASC",
            "km_desc": "l.mileage_km IS NULL, l.mileage_km DESC",
            "year_desc": "l.year IS NULL, l.year DESC",
            "newest": "l.scraped_at DESC",
        }
        order_sql = sort_map.get(order_by, sort_map["newest"])
        where_sql = " AND ".join(clauses)
        total = db.conn.execute(
            f"SELECT COUNT(*) FROM listings l LEFT JOIN sellers s ON s.listing_id=l.id WHERE {where_sql}", params
        ).fetchone()[0]
        rows = db.conn.execute(
            f"""SELECT l.id,l.source_url,l.portal,l.market_country,l.title,l.make,l.model,l.trim,l.year,
                       l.price_eur,l.mileage_km,l.fuel,l.transmission,l.power_kw,l.power_hp,l.body_type,l.color,
                       l.availability,l.engine_cc,l.financing_available,l.leasing_available,
                       l.scraped_at,s.seller_type,s.name AS seller_name,s.rating AS seller_rating,
                       s.sale_to_private,s.export_only,
                       (SELECT vh.declared_condition FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.declared_condition<>'' LIMIT 1) AS declared_condition,
                       (SELECT vh.warranty FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.warranty<>'' LIMIT 1) AS warranty,
                       (SELECT vh.accident_history FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.accident_history<>'' LIMIT 1) AS accident_history,
                       (SELECT vh.service_history FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.service_history<>'' LIMIT 1) AS service_history,
                       (SELECT vh.previous_owners FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.previous_owners IS NOT NULL LIMIT 1) AS previous_owners
                FROM listings l LEFT JOIN sellers s ON s.listing_id=l.id
                WHERE {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?""",
            [*params, limit, offset],
        ).fetchall()
        return {"total": total, "items": [dict(row) for row in rows]}
    finally:
        db.conn.close()


@app.get("/api/vehicles")
def vehicles(
    market: str | None = None, portal: str | None = None, make: str | None = None,
    model: str | None = None, search: str | None = None, fuel: str | None = None,
    transmission: str | None = None, body_type: str | None = None, seller_type: str | None = None,
    condition: str | None = None, price_min: float | None = None, price_max: float | None = None,
    km_min: int | None = None, km_max: int | None = None, year_min: int | None = None,
    year_max: int | None = None, power_min: int | None = None, power_max: int | None = None,
    engine_cc_min: int | None = None, engine_cc_max: int | None = None,
    seller_rating_min: float | None = None, previous_owners_max: int | None = None,
    financing_available: bool | None = None, leasing_available: bool | None = None,
    sale_to_private: bool | None = None, export_only: bool | None = None,
    availability: str | None = None, color: str | None = None, warranty: str | None = None,
    accident_history: str | None = None, service_history: str | None = None,
    equipment: str | None = None, sale_condition: str | None = None,
    sort: str = "newest", limit: int = 50, offset: int = 0,
):
    if price_min is not None and price_max is not None and price_min > price_max:
        raise HTTPException(400, "El precio mínimo no puede superar al máximo.")
    if km_min is not None and km_max is not None and km_min > km_max:
        raise HTTPException(400, "El kilometraje mínimo no puede superar al máximo.")
    if year_min is not None and year_max is not None and year_min > year_max:
        raise HTTPException(400, "El año mínimo no puede superar al máximo.")
    return _vehicle_query(locals(), limit=max(1, min(limit, 200)), offset=max(0, offset), order_by=sort)


def _match_key(value: str | None) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


@app.get("/api/compare")
def compare(
    make: str | None = None, model: str | None = None, fuel: str | None = None,
    year_min: int | None = None, year_max: int | None = None,
    price_max: float | None = None, km_max: int | None = None,
    condition: str | None = None, condition_germany: str | None = None,
    condition_spain: str | None = None, strategy: str = "balanced",
    year_tolerance: int = 2, limit: int = 100,
):
    """Automatically pair comparable Germany/Spain listings by make and model."""
    db = Database(DB_PATH)
    try:
        clauses = ["l.market_country IN ('Germany','Spain')", "l.make<>''", "l.model<>''"]
        params: list = []
        for key, column in (("make", "l.make"), ("model", "l.model"), ("fuel", "l.fuel")):
            value = locals().get(key)
            if value:
                clauses.append(f"{column} LIKE ?")
                params.append(f"%{value}%")
        if year_min is not None:
            clauses.append("l.year>=?"); params.append(year_min)
        if year_max is not None:
            clauses.append("l.year<=?"); params.append(year_max)
        if price_max is not None:
            clauses.append("l.price_eur<=?"); params.append(price_max)
        if km_max is not None:
            clauses.append("l.mileage_km<=?"); params.append(km_max)
        if condition:
            clauses.append("EXISTS (SELECT 1 FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.declared_condition LIKE ?)")
            params.append(f"%{condition}%")
        if condition_germany:
            clauses.append("(l.market_country<>'Germany' OR EXISTS (SELECT 1 FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.declared_condition LIKE ?))")
            params.append(f"%{condition_germany}%")
        if condition_spain:
            clauses.append("(l.market_country<>'Spain' OR EXISTS (SELECT 1 FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.declared_condition LIKE ?))")
            params.append(f"%{condition_spain}%")
        rows = db.conn.execute(
            f"""SELECT l.id,l.source_url,l.portal,l.market_country,l.title,l.make,l.model,l.year,
                       l.price_eur,l.mileage_km,l.fuel,l.transmission,l.body_type,
                       (SELECT vh.declared_condition FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.declared_condition<>'' LIMIT 1) AS declared_condition,
                       (SELECT vh.warranty FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.warranty<>'' LIMIT 1) AS warranty,
                       (SELECT vh.accident_history FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.accident_history<>'' LIMIT 1) AS accident_history,
                       (SELECT vh.service_history FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.service_history<>'' LIMIT 1) AS service_history,
                       (SELECT vh.previous_owners FROM vehicle_history vh WHERE vh.listing_id=l.id AND vh.previous_owners IS NOT NULL LIMIT 1) AS previous_owners
                FROM listings l WHERE {' AND '.join(clauses)} LIMIT 5000""", params
        ).fetchall()
        groups: dict[tuple, dict[str, list]] = {}
        for raw in rows:
            item = dict(raw)
            key = (_match_key(item["make"]), _match_key(item["model"]), _match_key(item.get("fuel") or ""))
            group = groups.setdefault(key, {"make": item["make"], "model": item["model"], "fuel": item.get("fuel") or "", "Germany": [], "Spain": []})
            group[item["market_country"]].append(item)

        pairs = []
        unmatched = 0
        for group in groups.values():
            de, es = group["Germany"], group["Spain"]
            if not de or not es:
                unmatched += 1
                continue
            # Compare like with like: prefer pairs from the same model/fuel and
            # within the selected registration-year tolerance.
            all_candidates = de + es
            prices = [x["price_eur"] for x in all_candidates if x["price_eur"] is not None and x["price_eur"] > 0]
            kms = [x["mileage_km"] for x in all_candidates if x["mileage_km"] is not None and x["mileage_km"] > 0]
            pmin, kmin = (min(prices) if prices else 1), (min(kms) if kms else 1)
            def item_score(x):
                price_score = (x["price_eur"] / pmin) if x["price_eur"] is not None and pmin else 999
                km_score = (x["mileage_km"] / kmin) if x["mileage_km"] is not None and kmin else 999
                if strategy == "lowest_price": return (x["price_eur"] is None, x["price_eur"] if x["price_eur"] is not None else float("inf"), x["mileage_km"] if x["mileage_km"] is not None else float("inf"))
                if strategy == "lowest_mileage": return (x["mileage_km"] is None, x["mileage_km"] if x["mileage_km"] is not None else float("inf"), x["price_eur"] if x["price_eur"] is not None else float("inf"))
                return (price_score + km_score, price_score, km_score)
            valid_pairs = []
            tolerance = max(0, min(year_tolerance, 20))
            for de_item in de:
                for es_item in es:
                    dy, sy = de_item["year"], es_item["year"]
                    if dy is not None and sy is not None and abs(dy - sy) > tolerance:
                        continue
                    year_gap = abs(dy - sy) if dy is not None and sy is not None else tolerance + 1
                    valid_pairs.append((item_score(de_item)[0] + item_score(es_item)[0] + year_gap * 0.05, de_item, es_item))
            if not valid_pairs:
                unmatched += 1
                continue
            _, best_de, best_es = min(valid_pairs, key=lambda pair: pair[0])
            de_price, es_price = best_de["price_eur"], best_es["price_eur"]
            de_km, es_km = best_de["mileage_km"], best_es["mileage_km"]
            pairs.append({
                "make": group["make"], "model": group["model"], "fuel": group["fuel"],
                "germany": best_de, "spain": best_es,
                "price_difference_eur": (es_price - de_price) if es_price is not None and de_price is not None else None,
                "mileage_difference_km": (es_km - de_km) if es_km is not None and de_km is not None else None,
                "germany_candidates": len(de), "spain_candidates": len(es),
                "year_difference": (abs(best_de["year"] - best_es["year"]) if best_de["year"] is not None and best_es["year"] is not None else None),
            })
        pairs.sort(key=lambda x: (x["price_difference_eur"] is None, -(x["price_difference_eur"] or 0)))
        return {"pairs": pairs[:max(1, min(limit, 200))], "matched_models": len(pairs),
                "unmatched_models": unmatched, "source_counts": {
                    "Germany": sum(1 for r in rows if r["market_country"] == "Germany"),
                    "Spain": sum(1 for r in rows if r["market_country"] == "Spain")},
                "strategy": strategy}
    finally:
        db.conn.close()


@app.get("/api/inventory")
def inventory(limit: int = 100):
    return _vehicle_query({}, limit=max(1, min(limit, 500)), offset=0, order_by="newest")


@app.get("/api/stats")
def stats():
    db = Database(DB_PATH)
    try:
        result = db.stats()
        result["markets"] = {row[0]: row[1] for row in db.conn.execute(
            "SELECT market_country,COUNT(*) FROM listings GROUP BY market_country"
        ).fetchall()}
        result["portals"] = {row[0]: row[1] for row in db.conn.execute(
            "SELECT portal,COUNT(*) FROM listings GROUP BY portal"
        ).fetchall()}
        return result
    finally:
        db.conn.close()
