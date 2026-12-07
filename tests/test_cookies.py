"""Offline smoke tests for the AutoScout24 consent helper."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autoscout_scraper.browser import accept_cookies


class FakePopup:
    def __init__(self):
        self.hidden = False

    def count(self): return 1
    def is_visible(self): return not self.hidden
    def wait_for(self, state, timeout):
        assert state == "hidden"
        self.hidden = True


class FakeButton:
    def __init__(self, popup):
        self.popup = popup

    def count(self): return 1
    def is_visible(self): return True
    def click(self, timeout):
        assert timeout == 10000
        self.popup.hidden = True


class FakePage:
    def __init__(self):
        self.popup = FakePopup()
        self.button = FakeButton(self.popup)

    def locator(self, selector):
        assert selector == "#as24-cmp-popup"
        return self.popup

    def get_by_test_id(self, test_id):
        assert test_id == "as24-cmp-accept-all-button"
        return self.button


def test_accept_all_cookies():
    page = FakePage()
    assert accept_cookies(page) is True
    assert page.popup.hidden is True


if __name__ == "__main__":
    test_accept_all_cookies()
    print("OK: aceptación de cookies simulada")
