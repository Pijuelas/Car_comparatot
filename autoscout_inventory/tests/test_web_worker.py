"""Unit test for the web collector's result-tab/detail-tab workflow."""
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as appmod


class FakeDetailPage:
    def __init__(self):
        self.url = ""
    def set_default_timeout(self, _timeout): pass
    def goto(self, url, wait_until=None): self.url = url
    def wait_for_load_state(self, *args, **kwargs): pass
    def wait_for_timeout(self, _ms): pass
    def close(self): pass


class FakeContext:
    def new_page(self): return FakeDetailPage()


class FakeSearchPage:
    def __init__(self, url): self.url = url
    def close(self): pass


class FakeBrowser:
    def __init__(self, headless=True):
        self.timeout_ms = 30000
        self.context = FakeContext()
        self.page = None
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def open(self, url):
        self.page = FakeSearchPage(url)
        return self.page
    def accept_cookies(self, _page=None): return False


class FakeDB:
    def __init__(self, _path):
        self.conn = SimpleNamespace(close=lambda: None)
        self.events = []
        self.saved = []
    def event(self, *args): self.events.append(args)
    def save_listing(self, item):
        self.saved.append(item.source_url)
        return len(self.saved), False


class FakeItem:
    def __init__(self, url):
        self.source_url = url
        self.title = "Audi A4"
        self.make = "Audi"
        self.model = "A4"
    def to_dict(self):
        return {"make": self.make, "price_eur": 9000, "mileage_km": 100000}


def test_web_worker_keeps_search_tab_and_deduplicates(monkeypatch):
    databases = []
    monkeypatch.setattr(appmod, "Browser", FakeBrowser)
    def db_factory(path):
        db = FakeDB(path); databases.append(db); return db
    monkeypatch.setattr(appmod, "Database", db_factory)
    monkeypatch.setattr(appmod, "extract_listing", lambda page, url: FakeItem(url))
    monkeypatch.setattr(appmod.time, "sleep", lambda _seconds: None)

    def fake_listing_urls(page, current, selectors):
        if "page=2" in page.url:
            return [
                "https://www.autoscout24.de/angebote/audi-a",
                "https://www.autoscout24.de/angebote/audi-c",
            ]
        return [
            "https://www.autoscout24.de/angebote/audi-a",
            "https://www.autoscout24.de/angebote/audi-b",
        ]
    monkeypatch.setattr(appmod, "listing_urls", fake_listing_urls)

    def fake_next(page, selectors):
        page.url = "https://www.autoscout24.de/lst/audi?page=2"
        return True
    monkeypatch.setattr(appmod, "click_next_page", fake_next)

    job_id = "worker-test"
    appmod.JOBS[job_id] = {
        "id": job_id, "status": "queued", "message": "",
        "found": 0, "saved": 0, "updated": 0, "filtered": 0,
        "errors": 0, "pages_done": 0, "logs": [],
    }
    appmod.ACTIVE_JOB = job_id
    req = appmod.SearchRequest(brands=["Audi"], max_pages=2)
    appmod._worker(job_id, req)

    job = appmod.JOBS[job_id]
    assert job["status"] == "completed"
    assert job["found"] == 3
    assert job["saved"] == 3
    assert job["pages_done"] == 2
    assert len(databases[0].saved) == 3
    assert appmod.ACTIVE_JOB is None
