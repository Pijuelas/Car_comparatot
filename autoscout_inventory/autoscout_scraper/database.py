import sqlite3, json
from pathlib import Path
from .normalize import canonical_url, external_listing_id, portal_from_url, market_from_portal

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS listings (
 id INTEGER PRIMARY KEY,
 source_url TEXT NOT NULL UNIQUE,
 portal TEXT NOT NULL DEFAULT 'autoscout24.de',
 market_country TEXT NOT NULL DEFAULT 'Unknown',
 external_id TEXT,
 title TEXT, make TEXT, model TEXT, trim TEXT, year INTEGER, registration TEXT,
 price_eur REAL, mileage_km INTEGER, fuel TEXT, transmission TEXT,
 power_kw INTEGER, power_hp INTEGER, body_type TEXT, color TEXT, engine_cc INTEGER,
 financing_available INTEGER, financing_monthly_eur REAL, leasing_available INTEGER,
 availability TEXT, description TEXT, scraped_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sellers (
 id INTEGER PRIMARY KEY, listing_id INTEGER NOT NULL UNIQUE REFERENCES listings(id) ON DELETE CASCADE,
 seller_type TEXT, name TEXT, address TEXT, phone TEXT, website TEXT,
 rating REAL, review_count INTEGER, recommendation_percent REAL,
 sale_to_private INTEGER, sale_to_trade INTEGER, export_only INTEGER
);
CREATE TABLE IF NOT EXISTS images (
 id INTEGER PRIMARY KEY, listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
 url TEXT NOT NULL, position INTEGER, alt TEXT, UNIQUE(listing_id, url)
);
CREATE TABLE IF NOT EXISTS equipment (
 id INTEGER PRIMARY KEY, listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
 category TEXT, name TEXT, UNIQUE(listing_id, category, name)
);
CREATE TABLE IF NOT EXISTS vehicle_history (
 id INTEGER PRIMARY KEY, listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
 label TEXT, value TEXT, warranty TEXT, accident_history TEXT, service_history TEXT,
 previous_owners INTEGER, inspection_valid_until TEXT, declared_condition TEXT
);
CREATE TABLE IF NOT EXISTS sale_conditions (
 id INTEGER PRIMARY KEY, listing_id INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
 label TEXT, value TEXT
);
CREATE TABLE IF NOT EXISTS scrape_events (
 id INTEGER PRIMARY KEY, source_url TEXT, status TEXT, reason TEXT,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

class Database:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self._migrate_schema()
        self.conn.commit()

    def _migrate_schema(self):
        """Add stable portal/listing identifiers to databases created by older versions."""
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(listings)")}
        if "portal" not in columns:
            self.conn.execute("ALTER TABLE listings ADD COLUMN portal TEXT NOT NULL DEFAULT 'autoscout24.de'")
        if "external_id" not in columns:
            self.conn.execute("ALTER TABLE listings ADD COLUMN external_id TEXT")
        if "market_country" not in columns:
            self.conn.execute("ALTER TABLE listings ADD COLUMN market_country TEXT NOT NULL DEFAULT 'Unknown'")
        rows = self.conn.execute("SELECT id, source_url FROM listings").fetchall()
        for row in rows:
            portal = portal_from_url(row["source_url"]) or "autoscout24.de"
            self.conn.execute(
                "UPDATE listings SET portal=?, external_id=?, market_country=? WHERE id=?",
                (portal, external_listing_id(row["source_url"]), market_from_portal(portal), row["id"]),
            )
        self.conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_listings_portal_external_id
            ON listings(portal, external_id) WHERE external_id IS NOT NULL AND external_id <> ''""")

    @staticmethod
    def _db_bool(v):
        return None if v is None else int(bool(v))

    def event(self, url, status, reason=""):
        self.conn.execute("INSERT INTO scrape_events(source_url,status,reason) VALUES(?,?,?)",
                          (canonical_url(url), status, reason))
        self.conn.commit()

    def save_listing(self, item):
        d = item.to_dict()
        cur = self.conn.cursor()
        source_url = canonical_url(d["source_url"])
        portal = d.get("portal") or portal_from_url(source_url) or "autoscout24.de"
        market_country = d.get("market_country") or market_from_portal(portal)
        external_id = d.get("external_id") or external_listing_id(source_url)
        existing = cur.execute("SELECT id, source_url FROM listings WHERE source_url=?", (source_url,)).fetchone()
        if existing is None and external_id:
            existing = cur.execute(
                "SELECT id, source_url FROM listings WHERE portal=? AND external_id=?", (portal, external_id)
            ).fetchone()
        was_existing = existing is not None
        # If the portal changes the slug but keeps its UUID, retain the first canonical
        # URL so the existing row is updated instead of colliding with the unique index.
        if existing is not None:
            source_url = existing["source_url"]

        cur.execute("""INSERT INTO listings(source_url,portal,market_country,external_id,title,make,model,trim,year,registration,
            price_eur,mileage_km,fuel,transmission,power_kw,power_hp,body_type,color,engine_cc,
            financing_available,financing_monthly_eur,leasing_available,availability,description)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(source_url) DO UPDATE SET
            portal=excluded.portal,market_country=excluded.market_country,external_id=excluded.external_id,title=excluded.title,
            make=excluded.make,model=excluded.model,trim=excluded.trim,year=excluded.year,
            registration=excluded.registration,price_eur=excluded.price_eur,
            mileage_km=excluded.mileage_km,fuel=excluded.fuel,transmission=excluded.transmission,
            power_kw=excluded.power_kw,power_hp=excluded.power_hp,body_type=excluded.body_type,
            color=excluded.color,engine_cc=excluded.engine_cc,
            financing_available=excluded.financing_available,
            financing_monthly_eur=excluded.financing_monthly_eur,
            leasing_available=excluded.leasing_available,availability=excluded.availability,
            description=excluded.description""",
            (source_url,portal,market_country,external_id,d["title"],d["make"],d["model"],d["trim"],d["year"],d["registration"],
             d["price_eur"],d["mileage_km"],d["fuel"],d["transmission"],d["power_kw"],d["power_hp"],
             d["body_type"],d["color"],d["engine_cc"],self._db_bool(d["financing_available"]),
             d["financing_monthly_eur"],self._db_bool(d["leasing_available"]),d["availability"],d["description"]))
        listing_id = cur.execute("SELECT id FROM listings WHERE source_url=?", (source_url,)).fetchone()["id"]

        cur.execute("""INSERT INTO sellers(listing_id,seller_type,name,address,phone,website,rating,
            review_count,recommendation_percent,sale_to_private,sale_to_trade,export_only)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(listing_id) DO UPDATE SET seller_type=excluded.seller_type,name=excluded.name,
            address=excluded.address,phone=excluded.phone,website=excluded.website,rating=excluded.rating,
            review_count=excluded.review_count,recommendation_percent=excluded.recommendation_percent,
            sale_to_private=excluded.sale_to_private,sale_to_trade=excluded.sale_to_trade,export_only=excluded.export_only""",
            (listing_id,d["seller_type"],d["seller_name"],d["seller_address"],d["seller_phone"],d["seller_website"],
             d["seller_rating"],d["seller_review_count"],d["seller_recommendation_percent"],
             self._db_bool(d["sale_to_private"]),self._db_bool(d["sale_to_trade"]),self._db_bool(d["export_only"])))

        for table in ("images","equipment","vehicle_history","sale_conditions"):
            cur.execute(f"DELETE FROM {table} WHERE listing_id=?", (listing_id,))
        for img in d["images"]:
            cur.execute("INSERT OR IGNORE INTO images(listing_id,url,position,alt) VALUES(?,?,?,?)",
                        (listing_id,img.get("url"),img.get("position"),img.get("alt","")))
        for eq in d["equipment"]:
            cur.execute("INSERT OR IGNORE INTO equipment(listing_id,category,name) VALUES(?,?,?)",
                        (listing_id,eq.get("category",""),eq.get("name","")))
        history = d["history_items"] or ([{"label":"declared_history","value":""}] if any(
            [d["warranty"],d["accident_history"],d["service_history"],d["declared_condition"]]) else [])
        for h in history:
            cur.execute("""INSERT INTO vehicle_history(listing_id,label,value,warranty,accident_history,
                service_history,previous_owners,inspection_valid_until,declared_condition)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (listing_id,h.get("label",""),h.get("value",""),d["warranty"],d["accident_history"],
                 d["service_history"],d["previous_owners"],d["inspection_valid_until"],d["declared_condition"]))
        for sc in d["sale_conditions"]:
            cur.execute("INSERT INTO sale_conditions(listing_id,label,value) VALUES(?,?,?)",
                        (listing_id,sc.get("label",""),sc.get("value","")))
        self.conn.commit()
        return listing_id, was_existing

    def stats(self):
        return {t: self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ["listings","sellers","images","equipment","vehicle_history","sale_conditions"]}
