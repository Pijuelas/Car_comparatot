import json
from pathlib import Path

def load_filters(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def evaluate(listing, config):
    criteria = config.get("criteria", {})
    mode = config.get("mode", "all").lower()
    unknown_policy = config.get("unknown_policy", "reject")
    data = listing.to_dict()
    checks = []

    for field, expected in criteria.items():
        actual = data.get(field)
        if actual is None or actual == "" or actual == []:
            checks.append((field, False if unknown_policy == "reject" else True, "unknown"))
            continue

        ok = True
        if isinstance(expected, dict) and any(k in expected for k in ("min", "max")):
            try:
                val = float(actual)
                if "min" in expected: ok = ok and val >= float(expected["min"])
                if "max" in expected: ok = ok and val <= float(expected["max"])
            except (TypeError, ValueError):
                ok = False
        elif isinstance(expected, list):
            ok = str(actual).lower() in [str(x).lower() for x in expected]
        elif isinstance(expected, bool):
            ok = actual is expected
        else:
            ok = str(actual).lower() == str(expected).lower()
        checks.append((field, ok, actual))

    for field in config.get("require_fields", []):
        actual = data.get(field)
        ok = actual is not None and actual != "" and actual != []
        checks.append((f"required:{field}", ok, actual))

    if not checks:
        return True, "No filters configured"
    passed = all(x[1] for x in checks) if mode == "all" else any(x[1] for x in checks)
    reason = "; ".join(f"{f}={v!r} ({'OK' if ok else 'FAIL'})" for f, ok, v in checks)
    return passed, reason
