import json
import re
import time
from urllib.parse import urljoin, urlsplit, parse_qs
from bs4 import BeautifulSoup
from .normalize import canonical_url


def _next_data(html: str):
    """Return AutoScout24's Next.js page data, when present."""
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag:
        return {}
    try:
        return json.loads(tag.string or tag.get_text() or "{}")
    except (TypeError, ValueError):
        return {}


def listing_urls(page, base_url, selectors=None):
    """Extract unique offer URLs from the page data, then from DOM anchors."""
    html = page.content()
    data = _next_data(html)
    props = data.get("props", {}).get("pageProps", {})
    found = []

    for item in props.get("listings", []) or []:
        path = item.get("url") if isinstance(item, dict) else None
        if path:
            full = urljoin(base_url, path)
            if "/angebote/" in full and full not in found:
                found.append(full)

    soup = BeautifulSoup(html, "html.parser")
    selectors = selectors or {}
    for selector in selectors.get("listing_link", ["a[href*='/angebote/']"]):
        for anchor in soup.select(selector):
            href = anchor.get("href")
            if href:
                full = urljoin(base_url, href)
                if "/angebote/" in full and full not in found:
                    found.append(full)
    return found


def _page_number(url: str) -> int:
    """AutoScout24 uses page=2 for the second results page; page 1 is implicit."""
    try:
        values = parse_qs(urlsplit(url).query).get("page", ["1"])
        return max(1, int(values[0]))
    except (TypeError, ValueError, IndexError):
        return 1


def click_next_page(page, selectors=None):
    """Click AutoScout24's next button and verify the actual /lst/ page URL.

    The search tab must remain on the results page while detail pages are
    scraped in separate tabs. AutoScout24's current button announces its
    destination with aria-label, e.g. ``Zu Seite 2``.
    """
    selectors = selectors or {}
    old_url = page.url
    previous_listing_urls = {
        canonical_url(url) for url in listing_urls(page, old_url, selectors)
    }
    parsed = urlsplit(old_url)
    if "/lst/" not in parsed.path:
        return False

    current_page = _page_number(old_url)
    button_selectors = selectors.get(
        "next_page_button",
        ["button.sr-pagination-button--next", "button[aria-label^='Zu Seite ']"],
    )

    for selector in button_selectors:
        button = page.locator(selector).first
        clicked = False
        try:
            if button.count() == 0 or not button.is_visible():
                continue
            if button.is_disabled() or button.get_attribute("aria-disabled") == "true":
                return False

            label = button.get_attribute("aria-label") or ""
            match = re.search(r"Zu Seite\s+(\d+)", label)
            target_page = int(match.group(1)) if match else current_page + 1
            if target_page <= current_page:
                target_page = current_page + 1

            button.scroll_into_view_if_needed()
            button.click()
            clicked = True

            # Confirm both that navigation stayed in search results and that
            # AutoScout24 changed to the exact page announced by the button.
            # AutoScout24 changes the results URL through client-side routing.
            # wait_for_url observes that transition directly; wait_for_function
            # is retained as a fallback for Playwright/browser combinations
            # where the URL event is not surfaced consistently.
            def is_expected_results_url(candidate):
                candidate = str(candidate)
                candidate_parts = urlsplit(candidate)
                return (
                    "/lst/" in candidate_parts.path
                    and _page_number(candidate) == target_page
                )

            wait_error = None
            try:
                page.wait_for_url(is_expected_results_url, timeout=15000)
            except Exception as exc:
                wait_error = exc
                try:
                    page.wait_for_function(
                        """(targetPage) => {
                            const u = new URL(window.location.href);
                            return u.pathname.includes('/lst/') &&
                                   Number(u.searchParams.get('page') || '1') === targetPage;
                        }""",
                        arg=target_page,
                        timeout=5000,
                    )
                except Exception as fallback_exc:
                    # Include the observed URL and both wait errors in the
                    # diagnostic rather than silently hiding the real cause.
                    raise RuntimeError(
                        f"No se confirmó page={target_page}. URL observada: {page.url}. "
                        f"wait_for_url: {wait_error}; wait_for_function: {fallback_exc}"
                    ) from fallback_exc

            page.wait_for_timeout(1000)
            new_url = page.url
            new_parsed = urlsplit(new_url)
            if "/lst/" not in new_parsed.path or _page_number(new_url) != target_page:
                raise RuntimeError(
                    f"La URL final no corresponde a la página {target_page}: {new_url}"
                )

            # AutoScout24 puede actualizar la URL antes de terminar de renderizar
            # las tarjetas de la nueva página. Esperamos a que cambie el conjunto
            # de anuncios, no solo el parámetro page= de la URL.
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                current_listing_urls = {
                    canonical_url(url) for url in listing_urls(page, new_url, selectors)
                }
                if current_listing_urls and current_listing_urls != previous_listing_urls:
                    return new_url != old_url
                page.wait_for_timeout(300)

            print(
                f"[PAGINACION][AVISO] La URL cambió a page={target_page}, "
                "pero los anuncios visibles no cambiaron tras 15 segundos."
            )
            return False
        except Exception as exc:
            # Once a click has been dispatched, do not try a second selector:
            # the first click may still be navigating and a second click could
            # skip a page. Report the exact failure instead of hiding it.
            if clicked:
                print(f"[PAGINACION][DIAGNOSTICO] {exc}")
                return False
            continue

    # Older markup may expose a regular next link. It is still accepted only
    # if it navigates to another /lst/ URL with the expected page number.
    for selector in selectors.get(
        "next_page", ["a[rel='next']", "a[aria-label*='Next']", "a[aria-label*='Weiter']"]
    ):
        link = page.locator(selector).first
        try:
            if not link.count() or not link.is_visible():
                continue
            href = link.get_attribute("href")
            if not href:
                continue
            target_url = urljoin(old_url, href)
            target = urlsplit(target_url)
            if "/lst/" not in target.path or _page_number(target_url) <= current_page:
                continue
            page.goto(target_url, wait_until="domcontentloaded")
            page.wait_for_timeout(1200)
            if "/lst/" in urlsplit(page.url).path and _page_number(page.url) > current_page:
                return True
        except Exception:
            continue

    return False
