"""Offline smoke test for the AutoScout24 pagination transition."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autoscout_scraper.search import click_next_page


class FakeButton:
    def __init__(self, page):
        self.page = page

    def count(self): return 1
    def is_visible(self): return True
    def is_disabled(self): return False
    def get_attribute(self, name):
        return {"aria-label": "Zu Seite 2", "aria-disabled": "false"}.get(name)
    def scroll_into_view_if_needed(self): pass
    def click(self):
        self.page.url = (
            "https://www.autoscout24.de/lst/bt_kombi?page=2&atype=C&"
            "search_id=test&source=listpage_pagination"
        )


class FakeLocator:
    def __init__(self, page):
        self.first = FakeButton(page)


class FakePage:
    def __init__(self):
        self.url = "https://www.autoscout24.de/lst/bt_kombi"

    def content(self):
        if "page=2" in self.url:
            return '<a href="/angebote/offer-two">Offer 2</a>'
        return '<a href="/angebote/offer-one">Offer 1</a>'

    def locator(self, selector): return FakeLocator(self)

    def wait_for_url(self, predicate, timeout):
        assert predicate(self.url)

    def wait_for_function(self, _script, arg, timeout):
        assert "/lst/" in self.url
        assert f"page={arg}" in self.url

    def wait_for_timeout(self, _ms): pass


def test_page_one_to_two():
    page = FakePage()
    assert click_next_page(page) is True
    assert "/lst/" in page.url
    assert "page=2" in page.url


if __name__ == "__main__":
    test_page_one_to_two()
    print("OK: paginación simulada página 1 -> página 2")
