import re
from urllib.parse import urlsplit, urlunsplit
import re

def canonical_url(url: str) -> str:
    """Normalize a listing URL, removing tracking/query parameters."""
    p = urlsplit((url or "").strip())
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", ""))


def external_listing_id(url: str) -> str | None:
    """Extract the UUID used by AutoScout24 at the end of offer URLs."""
    path = urlsplit((url or "").strip()).path
    match = re.search(
        r"([0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})(?:$|/)",
        path,
        re.IGNORECASE,
    )
    return match.group(1).lower() if match else None


def portal_from_url(url: str) -> str:
    host = urlsplit((url or "").strip()).netloc.lower()
    return host.removeprefix("www.")

def number(value):
    if value is None:
        return None
    s = str(value).strip().replace("\xa0", " ")
    s = re.sub(r"[^\d,.\-]", "", s)
    if not s:
        return None
    # German formatted values: 8.990,50 -> 8990.50
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    else:
        # A dot surrounded by three digits is likely a thousands separator
        s = re.sub(r"(?<=\d)\.(?=\d{3}(?:\D|$))", "", s)
    try:
        return float(s)
    except ValueError:
        return None

def integer(value):
    n = number(value)
    return int(n) if n is not None else None

def normalize_fuel(value: str) -> str:
    s = (value or "").lower()
    if any(x in s for x in ["diesel"]): return "diesel"
    if any(x in s for x in ["benzin", "petrol", "super"]): return "petrol"
    if any(x in s for x in ["elektro", "electric"]): return "electric"
    if any(x in s for x in ["hybrid", "plug-in", "plug in"]): return "hybrid"
    if "lpg" in s or "autogas" in s: return "lpg"
    if "cng" in s or "erdgas" in s: return "cng"
    return "other" if s else ""

def normalize_transmission(value: str) -> str:
    s = (value or "").lower()
    if any(x in s for x in ["automatik", "automatic", "dsg", "cvt"]): return "automatic"
    if any(x in s for x in ["schaltgetriebe", "manual", "handschaltung", "gang"]): return "manual"
    if any(x in s for x in ["halbautom", "semi-automatic"]): return "semi_automatic"
    return "other" if s else ""

def normalize_seller_type(value: str) -> str:
    s = (value or "").lower()
    if any(x in s for x in ["händler", "dealer", "gewerblich", "unternehmen"]): return "dealer"
    if any(x in s for x in ["privat", "private"]): return "private"
    return "unknown"


def market_from_portal(portal: str) -> str:
    """Return the country market associated with a source portal domain."""
    host = (portal or "").lower().removeprefix("www.")
    if host.endswith((".de",)) or host in {"autoscout24.de", "mobile.de"}:
        return "Germany"
    if host.endswith(("wallapop.com", "milanuncios.com", "coches.net")) or host in {"autoscout24.es"} or host.endswith(".es"):
        return "Spain"
    return "Unknown"
