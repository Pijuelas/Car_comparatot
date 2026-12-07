import json
import re
from bs4 import BeautifulSoup
from .models import ScrapedListing
from .normalize import number, integer, normalize_fuel, normalize_transmission, normalize_seller_type, canonical_url, external_listing_id, portal_from_url


def _clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _next_data(soup):
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag:
        return {}
    try:
        return json.loads(tag.string or tag.get_text() or "{}")
    except (TypeError, ValueError):
        return {}


def _jsonld_objects(soup):
    out = []
    for tag in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(tag.string or tag.get_text())
            stack = data if isinstance(data, list) else [data]
            while stack:
                item = stack.pop()
                if isinstance(item, dict):
                    out.append(item)
                    graph = item.get("@graph")
                    if isinstance(graph, list):
                        stack.extend(graph)
        except Exception:
            continue
    return out


def _meta(soup, *names):
    for name in names:
        tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
        if tag and tag.get("content"):
            return _clean(tag["content"])
    return ""


def _label_map(soup):
    result = {}
    for dt in soup.select("dt"):
        dd = dt.find_next("dd")
        if dd:
            result[_clean(dt.get_text(" ", strip=True)).lower()] = _clean(dd.get_text(" ", strip=True))
    for tr in soup.select("tr"):
        cells = tr.find_all(["th", "td"])
        if len(cells) >= 2:
            result[_clean(cells[0].get_text(" ", strip=True)).lower()] = _clean(cells[1].get_text(" ", strip=True))
    return result


def _find(labels, *terms):
    for key, value in labels.items():
        if any(term in key for term in terms) and value:
            return value
    return ""


def _bool_from_text(text, positive, negative=()):
    s = (text or "").lower()
    if any(x in s for x in negative):
        return False
    if any(x in s for x in positive):
        return True
    return None


def _equipment_items(equipment):
    out = []
    if isinstance(equipment, dict):
        for category, items in equipment.items():
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        name = item.get("id") or item.get("name") or item.get("formatted")
                        cat = item.get("categoryName") or category
                    else:
                        name, cat = item, category
                    if name:
                        out.append({"category": _clean(cat), "name": _clean(name)})
    elif isinstance(equipment, list):
        for item in equipment:
            if isinstance(item, dict):
                name = item.get("id") or item.get("name") or item.get("formatted")
                cat = item.get("categoryName") or item.get("category") or ""
                if name:
                    out.append({"category": _clean(cat), "name": _clean(name)})
    return out


def _extract_next_data(soup):
    data = _next_data(soup)
    props = data.get("props", {}).get("pageProps", {})
    details = props.get("listingDetails")
    if isinstance(details, dict):
        return details
    return None


def extract_listing(page, url):
    html = page.content()
    soup = BeautifulSoup(html, "html.parser")
    text = _clean(soup.get_text(" ", strip=True))
    labels = _label_map(soup)
    detail = _extract_next_data(soup)

    # AutoScout24's detail page has the authoritative vehicle/seller/images in
    # Next.js pageProps.listingDetails. Use it before the less reliable DOM.
    if detail:
        vehicle = detail.get("vehicle") or {}
        seller = detail.get("seller") or {}
        location = detail.get("location") or {}
        ratings = detail.get("ratings") or {}
        prices = detail.get("prices") or {}
        public_price = prices.get("public") or {}
        price = public_price.get("priceRaw")
        if price is None:
            price = number(public_price.get("price") or detail.get("price", {}).get("priceFormatted"))
        mileage = vehicle.get("mileageInKmRaw")
        if mileage is None:
            mileage = integer(vehicle.get("mileageInKm"))
        registration = vehicle.get("firstRegistrationDate") or vehicle.get("firstRegistrationDateRaw") or ""
        year_match = re.search(r"(19|20)\d{2}", str(registration))
        power_kw = integer(vehicle.get("powerInKw"))
        power_hp = integer(vehicle.get("powerInHp"))
        phone_items = seller.get("phones") or []
        phone = next((p.get("formattedNumber") for p in phone_items if p.get("formattedNumber")), "")
        street = location.get("street", "")
        zip_city = " ".join(x for x in [location.get("zip", ""), location.get("city", "")] if x)
        address = ", ".join(x for x in [street, zip_city, location.get("countryCode", "")] if x)
        seller_name = seller.get("companyName") or seller.get("contactName") or ""
        seller_type = normalize_seller_type(seller.get("type") or ("dealer" if seller.get("isDealer") else ""))
        description_html = detail.get("description") or ""
        description_soup = BeautifulSoup(description_html, "html.parser")
        description = _clean(description_soup.get_text(" ", strip=True))
        title = detail.get("title") or _meta(soup, "og:title") or (soup.title.get_text(" ", strip=True) if soup.title else "")

        listing = ScrapedListing(
            source_url=canonical_url(detail.get("webPage") or url),
            portal=portal_from_url(detail.get("webPage") or url),
            external_id=external_listing_id(detail.get("webPage") or url) or "",
            title=_clean(title),
            make=_clean(vehicle.get("make")),
            model=_clean(vehicle.get("model")),
            trim=_clean(vehicle.get("modelVersionInput") or vehicle.get("variant")),
            year=int(year_match.group(0)) if year_match else None,
            registration=_clean(registration),
            price_eur=number(price),
            mileage_km=integer(mileage),
            fuel=normalize_fuel((vehicle.get("fuelCategory") or {}).get("formatted") or vehicle.get("primaryFuel", {}).get("formatted") or ""),
            transmission=normalize_transmission(vehicle.get("transmissionType") or ""),
            power_kw=power_kw,
            power_hp=power_hp,
            body_type=_clean(vehicle.get("bodyType")),
            color=_clean(vehicle.get("bodyColor")),
            engine_cc=integer(vehicle.get("displacementInCCM")),
            description=description,
            raw_text=text,
        )
        listing.seller_name = _clean(seller_name)
        listing.seller_type = seller_type
        listing.seller_address = _clean(address)
        listing.seller_phone = _clean(phone or detail.get("whatsappNumber"))
        listing.seller_website = (seller.get("links") or {}).get("infoPage", "")
        listing.seller_rating = number(ratings.get("ratingsAverage") or ratings.get("ratingsStars"))
        listing.seller_review_count = integer(ratings.get("ratingsCount"))
        listing.seller_recommendation_percent = number(ratings.get("recommendPercentage"))
        listing.financing_available = _bool_from_text(text, ["finanzierung", "finanzierbar"], ["keine finanzierung"])
        listing.leasing_available = _bool_from_text(text, ["leasing"], ["kein leasing"])
        listing.sale_to_private = _bool_from_text(description, ["privatverkauf", "privatkunden willkommen"], ["nur an händler", "nur gewerbe", "kein privatverkauf"])
        listing.sale_to_trade = _bool_from_text(description, ["nur an händler", "gewerbe", "handel/export"], ["nicht an händler"])
        listing.export_only = _bool_from_text(description, ["nur export", "export only"], ["kein export"])
        listing.warranty = _clean(detail.get("warranty") or ("Garantía indicada en descripción" if re.search(r"garantie|gewährleistung", description, re.I) else ""))
        had_accident = vehicle.get("hadAccident")
        listing.accident_history = "Accidentado" if had_accident is True else ("Sin accidente declarado" if had_accident is False else "")
        listing.service_history = "Historial de mantenimiento completo" if vehicle.get("hasFullServiceHistory") else ""
        listing.previous_owners = integer(vehicle.get("noOfPreviousOwners"))
        listing.inspection_valid_until = _clean(vehicle.get("nextVehicleSafetyInspection") or ("HU/AU nueva" if vehicle.get("newInspection") else ""))
        listing.declared_condition = _clean(vehicle.get("offerType") or detail.get("status"))

        for i, image_url in enumerate(detail.get("images") or [], 1):
            if isinstance(image_url, str) and image_url.startswith("http"):
                listing.images.append({"url": image_url, "position": i, "alt": _clean(detail.get("imgAltText") or title)})
        listing.equipment.extend(_equipment_items(vehicle.get("equipment")))
        for key, value in {
            "hadAccident": listing.accident_history,
            "hasFullServiceHistory": listing.service_history,
            "noOfPreviousOwners": listing.previous_owners,
            "nextVehicleSafetyInspection": listing.inspection_valid_until,
            "newInspection": vehicle.get("newInspection"),
        }.items():
            if value not in (None, ""):
                listing.history_items.append({"label": key, "value": str(value)})
        for key, value in {"financing": listing.financing_available, "leasing": listing.leasing_available,
                           "sale_to_private": listing.sale_to_private, "sale_to_trade": listing.sale_to_trade,
                           "export_only": listing.export_only}.items():
            if value is not None:
                listing.sale_conditions.append({"label": key, "value": str(value)})
        return listing

    # Fallback for older page versions / pages without listingDetails.
    ld = _jsonld_objects(soup)
    product = next((x for x in ld if str(x.get("@type", "")).lower() in ("car", "vehicle", "product")), {})
    offer = product.get("offers", {}) if isinstance(product.get("offers"), dict) else {}
    seller = offer.get("seller", {}) if isinstance(offer.get("seller"), dict) else {}
    title = _meta(soup, "og:title", "twitter:title") or (soup.title.get_text(" ", strip=True) if soup.title else "")
    if not title:
        h1 = soup.find("h1")
        title = _clean(h1.get_text(" ", strip=True)) if h1 else ""
    price_text = str(offer.get("price", "")) or _find(labels, "preis", "price")
    if not price_text:
        m = re.search(r"(\d[\d.]*,\d{2})\s*€", text)
        price_text = m.group(1) if m else ""
    mileage_text = _find(labels, "kilometer", "laufleistung", "mileage")
    if not mileage_text:
        m = re.search(r"([\d.]+)\s*km\b", text, re.I)
        mileage_text = m.group(1) if m else ""
    fuel_text = _find(labels, "kraftstoff", "fuel", "energie")
    transmission_text = _find(labels, "getriebe", "transmission")
    year_text = _find(labels, "erstzulassung", "registration", "baujahr")
    year_match = re.search(r"(19|20)\d{2}", year_text)
    make = product.get("brand", "")
    if isinstance(make, dict):
        make = make.get("name", "")
    if not make and title:
        make = title.split(" ")[0]
    listing = ScrapedListing(source_url=canonical_url(url), portal=portal_from_url(url),
        external_id=external_listing_id(url) or "", title=title, make=_clean(make),
        model=_find(labels, "modell", "model"), year=int(year_match.group(0)) if year_match else None,
        registration=year_text, price_eur=number(price_text), mileage_km=integer(mileage_text),
        fuel=normalize_fuel(fuel_text), transmission=normalize_transmission(transmission_text),
        power_kw=integer(_find(labels, "leistung", "power")), body_type=_find(labels, "karosserie", "body"),
        color=_find(labels, "farbe", "color"), engine_cc=integer(_find(labels, "hubraum", "displacement")),
        description=_meta(soup, "og:description", "description"), raw_text=text)
    listing.seller_name = _clean(seller.get("name") or _find(labels, "anbieter", "verkäufer", "seller"))
    listing.seller_type = normalize_seller_type(_find(labels, "anbieterart", "verkäufertyp", "seller type") or listing.seller_name)
    listing.seller_address = _find(labels, "adresse", "standort", "address")
    listing.seller_phone = _find(labels, "telefon", "phone", "tel.")
    listing.seller_website = seller.get("url", "")
    listing.seller_rating = number(_find(labels, "bewertung", "rating"))
    listing.seller_review_count = integer(_find(labels, "bewertungen", "rezensionen", "reviews"))
    listing.seller_recommendation_percent = number(_find(labels, "weiterempfehlung", "recommendation"))
    for i, img in enumerate(soup.select("img"), 1):
        src = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
        if not src and img.get("srcset"):
            src = img["srcset"].split(",")[0].strip().split(" ")[0]
        if src and src.startswith("//"):
            src = "https:" + src
        if src and src.startswith("http") and not any(x["url"] == src for x in listing.images):
            listing.images.append({"url": src, "position": len(listing.images) + 1, "alt": _clean(img.get("alt", ""))})
    for li in soup.select("li"):
        val = _clean(li.get_text(" ", strip=True))
        if val and len(val) < 100 and any(k in val.lower() for k in ["klima", "sitzheizung", "tempomat", "led", "navigation", "kamera", "park", "bluetooth", "airbag", "assistent", "licht", "radio"]):
            listing.equipment.append({"category": "Uncategorised", "name": val})
    return listing
