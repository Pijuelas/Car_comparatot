import argparse, json, time
from pathlib import Path
from autoscout_scraper.browser import Browser
from autoscout_scraper.extractor import extract_listing
from autoscout_scraper.filters import load_filters, evaluate
from autoscout_scraper.database import Database
from autoscout_scraper.search import listing_urls, click_next_page
from autoscout_scraper.normalize import canonical_url

ROOT = Path(__file__).resolve().parent

def run_one(browser, db, url, filters):
    """Scrape one offer in its own tab, keeping the search tab untouched."""
    detail_page = browser.context.new_page()
    try:
        detail_page.set_default_timeout(browser.timeout_ms)
        detail_page.goto(url, wait_until="domcontentloaded")
        try:
            detail_page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:
            pass
        detail_page.wait_for_timeout(1200)
        # Consent is shared by the browser context, but check each detail tab
        # as well in case the site presents the banner again.
        browser.accept_cookies(detail_page)

        item = extract_listing(detail_page, url)
        # Do not store browser/network error pages as if they were vehicle ads.
        title_check = (item.title or "").strip().casefold()
        error_phrases = ("keine internetverbindung", "keine verbindung", "seite nicht gefunden", "not found")
        if any(phrase in title_check for phrase in error_phrases) or not (item.make or item.model):
            reason = "No parece un anuncio de vehículo válido"
            db.event(url, "invalid", reason)
            print(f"[IGNORADO] {item.title or url} | {reason}")
            return

        passed, reason = evaluate(item, filters)
        if passed:
            _, was_existing = db.save_listing(item)
            status = "updated" if was_existing else "saved"
            db.event(url, status, reason)
            label = "ACTUALIZADO" if was_existing else "GUARDADO"
            print(f"[{label}] {item.title or url} | {reason}")
        else:
            db.event(url, "filtered", reason)
            print(f"[DESCARTADO] {item.title or url} | {reason}")
    except Exception as exc:
        db.event(url, "error", str(exc)[:500])
        print(f"[ERROR] {url}: {exc}")
    finally:
        detail_page.close()

def main():
    parser = argparse.ArgumentParser(description="AutoScout24 scraper + SQLite inventory")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("scrape", "search"):
        p = sub.add_parser(name)
        p.add_argument("--url", required=True)
        p.add_argument("--filters", default=str(ROOT / "config/filters.json"))
        p.add_argument("--selectors", default=str(ROOT / "config/selectors.json"))
        p.add_argument("--db", default=str(ROOT / "data/autoscout.db"))
        p.add_argument("--headed", action="store_true", help="Mostrar ventana del navegador")
        if name == "search":
            p.add_argument("--max-pages", type=int, default=1)
    sub.add_parser("stats").add_argument("--db", default=str(ROOT / "data/autoscout.db"))
    args = parser.parse_args()

    db = Database(args.db if args.command != "stats" else args.db)
    if args.command == "stats":
        print(json.dumps(db.stats(), indent=2, ensure_ascii=False))
        return
    filters = load_filters(args.filters)
    selectors = json.loads(Path(args.selectors).read_text(encoding="utf-8"))

    with Browser(headless=not args.headed) as browser:
        if args.command == "scrape":
            run_one(browser, db, args.url, filters)
        else:
            if "/lst/" not in args.url:
                raise SystemExit(
                    "El comando search necesita una URL de resultados de AutoScout24 "
                    "(ruta /lst/...). Has proporcionado una ficha individual /angebote/. "
                    "Usa 'scrape' para una ficha o 'search' para una página /lst/."
                )
            seen = set()
            page = browser.open(args.url)
            for page_no in range(args.max_pages):
                current = page.url
                urls = listing_urls(page, current, selectors)
                # The DOM can contain repeated offer links (e.g. desktop/mobile
                # markup or recommendation sections). Report raw, canonical and
                # genuinely new counts separately so the page counter is clear.
                unique_urls = {}
                for url in urls:
                    unique_urls.setdefault(canonical_url(url), url)
                new_urls = [(key, url) for key, url in unique_urls.items() if key not in seen]
                print(
                    f"[BUSQUEDA] Página {page_no+1}: {len(urls)} enlaces detectados, "
                    f"{len(unique_urls)} anuncios únicos, {len(new_urls)} nuevos | {current}"
                )
                if not urls:
                    print("[AVISO] No se han encontrado anuncios en esta página. Comprueba si AutoScout24 ha mostrado un aviso o si ha cambiado la estructura.")
                elif not new_urls:
                    print("[AVISO] Esta página no contiene anuncios nuevos respecto a las páginas anteriores.")
                for key, url in new_urls:
                    seen.add(key)
                    run_one(browser, db, url, filters)
                    time.sleep(1.0)
                if page_no + 1 >= args.max_pages:
                    break
                # Detail pages are opened in separate tabs, so this search page
                # remains on /lst/ and can paginate without being reloaded.
                # Make sure the consent overlay cannot intercept the pagination
                # button. This is a no-op once consent has been stored.
                browser.accept_cookies(page)
                if not click_next_page(page, selectors):
                    print("[PAGINACION] No se pudo confirmar el cambio a la siguiente página de resultados. Fin de la búsqueda.")
                    break
                print(f"[PAGINACION] Página siguiente confirmada: {page.url}")
    db.conn.close()

if __name__ == "__main__":
    main()
