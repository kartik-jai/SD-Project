"""Price suggester: a fair price range for a crop and grade, from today's mandi rates.

Rule-based and explainable. Steps:
  1. take every mandi row for the crop and use the middle (median) modal price
  2. shift it by grade (A +5%, B 0, C -8%). This shift is an assumption, not mandi data
  3. widen it into a range using how much the markets disagree (inter-quartile range)
"""
import re
import statistics

GRADE_FACTOR = {"A": 1.05, "B": 1.0, "C": 0.92}


def _base(name):
    return re.sub(r"\(.*?\)", "", str(name or "")).strip().lower()


def rows_for_crop(crop, rows):
    needle = _base(crop)
    if len(needle) < 3:
        return []
    out = []
    for r in rows:
        full = str(r.get("commodity", "")).strip().lower()
        base = _base(full)
        if needle == full or needle == base or needle in full or (base and base in needle):
            out.append(r)
    return out


def _half(x):
    return round(x * 2) / 2


def suggest_price(crop, grade, rows):
    grade = str(grade or "B").strip().upper()
    if grade not in GRADE_FACTOR:
        grade = "B"
    found = rows_for_crop(crop, rows)
    if not found:
        return {"available": False, "crop": crop, "grade": grade}

    modals = sorted(r["modal"] for r in found)
    mid = statistics.median(modals)
    if len(modals) >= 4:
        q = statistics.quantiles(modals, n=4)
        spread = (q[2] - q[0]) / 4
    else:
        spread = (modals[-1] - modals[0]) / 4
    centre = mid * GRADE_FACTOR[grade]
    half_band = max(centre * 0.04, spread)
    low, high = max(0.5, _half(centre - half_band)), _half(centre + half_band)
    if high <= low:
        high = low + 0.5

    n = len(found)
    confidence = "high" if n >= 8 else "medium" if n >= 3 else "low"
    dates = sorted({r.get("date", "") for r in found if r.get("date")})
    return {
        "available": True,
        "crop": found[0]["commodity"],
        "grade": grade,
        "low": low,
        "high": high,
        "mid": _half(centre),
        "mandi_modal": round(mid, 2),
        "mandi_low": min(r["min"] for r in found),
        "mandi_high": max(r["max"] for r in found),
        "markets": n,
        "confidence": confidence,
        "as_of": dates[-1] if dates else None,
        "grade_factor": GRADE_FACTOR[grade],
    }
