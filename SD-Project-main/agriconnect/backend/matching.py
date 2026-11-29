"""Smart matching: scores a farmer lot against a buyer demand from 0 to 100.

Both directions (best buyers for a lot, best lots for a demand) use the same score,
so the farmer and the buyer see the same number for the same pair.

  crop      30   same crop (already required to be a candidate)
  location  20   same village / district / state part
  grade     15   same grade; 7 if one step apart (A-B, B-C)
  quantity  20   full if within 10%, then falls in proportion to the gap
  price     15   full if the buyer's bid >= the farmer's ask; falls to 0 at a 25% gap
"""
import re

WEIGHTS = {"crop": 30, "location": 20, "grade": 15, "quantity": 20, "price": 15}
LABELS = [(80, "Excellent"), (60, "Good"), (40, "Fair"), (0, "Weak")]
GRADE_RANK = {"A": 0, "B": 1, "C": 2}


def parse_qty_kg(text):
    s = str(text or "").strip().lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([a-z]*)", s)
    if not m:
        return None
    val, unit = float(m.group(1)), m.group(2)
    if unit in ("q", "qtl", "quintal", "quintals"):
        return val * 100.0
    if unit in ("t", "ton", "tons", "tonne", "tonnes", "mt"):
        return val * 1000.0
    if unit in ("g", "gm", "gms", "gram", "grams"):
        return val / 1000.0
    return val


def same_place(a, b):
    a = re.sub(r"\s+", " ", str(a or "").strip().lower())
    b = re.sub(r"\s+", " ", str(b or "").strip().lower())
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    pa = {p.strip() for p in re.split(r"[,/-]+", a) if p.strip()}
    pb = {p.strip() for p in re.split(r"[,/-]+", b) if p.strip()}
    return bool(pa & pb)


def label_for(score):
    for floor, name in LABELS:
        if score >= floor:
            return name
    return "Weak"


def score_pair(lot, demand):
    """lot / demand are dicts with location, quality, quantity, price_per_kg."""
    parts = []

    def add(key, points, ok):
        parts.append({"key": key, "points": round(points, 1), "max": WEIGHTS[key], "ok": bool(ok)})

    add("crop", WEIGHTS["crop"], True)

    loc_ok = same_place(lot.get("location"), demand.get("location"))
    add("location", WEIGHTS["location"] if loc_ok else 0, loc_ok)

    gl = str(lot.get("quality") or "").strip().upper()
    gd = str(demand.get("quality") or "").strip().upper()
    if gl == gd and gl:
        add("grade", WEIGHTS["grade"], True)
    elif gl in GRADE_RANK and gd in GRADE_RANK and abs(GRADE_RANK[gl] - GRADE_RANK[gd]) == 1:
        add("grade", 7, False)
    else:
        add("grade", 0, False)

    kl, kd = parse_qty_kg(lot.get("quantity")), parse_qty_kg(demand.get("quantity"))
    if kl and kd:
        ratio = min(kl, kd) / max(kl, kd)
        pts = WEIGHTS["quantity"] if ratio >= 0.9 else WEIGHTS["quantity"] * ratio
        add("quantity", pts, ratio >= 0.9)
    else:
        add("quantity", 0, False)

    ask = float(lot.get("price_per_kg") or 0)
    bid = float(demand.get("price_per_kg") or 0)
    if ask > 0 and bid > 0:
        gap = (ask - bid) / ask
        pts = WEIGHTS["price"] if gap <= 0 else WEIGHTS["price"] * max(0.0, 1 - gap * 4)
        add("price", pts, gap <= 0)
    else:
        add("price", 0, False)

    score = int(round(sum(p["points"] for p in parts)))
    return {
        "match_score": score,
        "match_label": label_for(score),
        "match_parts": parts,
        "price_gap": round(bid - ask, 2),  # positive: buyer pays more than the farmer asks
    }
