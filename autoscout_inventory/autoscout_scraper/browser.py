from playwright.sync_api import sync_playwright


def accept_cookies(page, timeout_ms=10000):
    """Accept AutoScout24's consent banner when it is present.

    Uses the site's real "accept all" button. If no banner is shown, it is a
    no-op. The function waits until the overlay is hidden before returning.
    """
    popup = page.locator("#as24-cmp-popup")
    try:
        if popup.count() == 0 or not popup.is_visible():
            return False

        accept_button = page.get_by_test_id("as24-cmp-accept-all-button")
        if accept_button.count() == 0 or not accept_button.is_visible():
            print("[COOKIES][AVISO] Hay un aviso de consentimiento, pero no se encontró el botón para aceptar todas.")
            return False

        print("[COOKIES] Aceptando todas las cookies...")
        accept_button.click(timeout=timeout_ms)
        popup.wait_for(state="hidden", timeout=timeout_ms)
        print("[COOKIES] Consentimiento aceptado.")
        return True
    except Exception as exc:
        # Do not silently continue with a blocking overlay: surface a useful
        # diagnostic so pagination failures are not misattributed.
        print(f"[COOKIES][DIAGNOSTICO] No se pudo cerrar el aviso: {exc}")
        return False


class Browser:
    def __init__(self, headless=True, timeout_ms=30000):
        self.headless = headless
        self.timeout_ms = timeout_ms
        self._pw = None
        self.browser = None
        self.context = None

    def __enter__(self):
        self._pw = sync_playwright().start()
        self.browser = self._pw.chromium.launch(headless=self.headless)
        self.context = self.browser.new_context(
            locale="de-DE",
            viewport={"width": 1440, "height": 1000},
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
        )
        self.page = self.context.new_page()
        self.page.set_default_timeout(self.timeout_ms)
        return self

    def accept_cookies(self, page=None):
        return accept_cookies(page or self.page)

    def open(self, url):
        self.page.goto(url, wait_until="domcontentloaded")
        try:
            self.page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:
            pass
        self.page.wait_for_timeout(1200)
        self.accept_cookies(self.page)
        return self.page

    def __exit__(self, exc_type, exc, tb):
        if self.context:
            self.context.close()
        if self.browser:
            self.browser.close()
        if self._pw:
            self._pw.stop()
