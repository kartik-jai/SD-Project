"""AgriConnect API (Flask + SQLite). Run: python app.py  -> http://127.0.0.1:5000"""
import base64
import csv
import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from functools import wraps

from flask import Flask, g, jsonify, request, send_from_directory
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

import advisor
import db

HERE = os.path.dirname(__file__)
app = Flask(__name__)
SECRET = os.environ.get("AGRICONNECT_SECRET", "dev-secret-change-me")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "rzp_test_Tv3EkqknAYqtkQ").strip()
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "sm7f53m1NtbequWRwqyOxXQf").strip()
if SECRET == "dev-secret-change-me":
    print("WARNING: using the default AGRICONNECT_SECRET. Set your own before sharing this app.")

# Mandi price auto-sync config (data.gov.in)
DATA_GOV_API_KEY = os.environ.get("DATA_GOV_API_KEY", "").strip()
DATA_GOV_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"
MANDI_STATE = os.environ.get("MANDI_STATE", "Punjab").strip()
MANDI_SYNC_DAYS = 5
MANDI_AUTO_SYNC = os.environ.get("MANDI_AUTO_SYNC", "1").strip().lower() not in ("0", "false", "no", "off")
_last_mandi_attempt = 0.0

signer = URLSafeTimedSerializer(SECRET)
TOKEN_AGE = 60 * 60 * 24 * 7
ROLES = ("Farmer", "Buyer")
MAX_PRICE_PER_KG = 1000.0
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
VALID_TRANSITIONS = {
    "Offered": ("Accepted", "Rejected"),
    "Accepted": ("Completed",),
}
VALID_PROPOSAL_TRANSITIONS = {
    "Proposed": ("Accepted", "Rejected"),
    "Accepted": ("Completed",),
}
LANG_NAMES = {
    "en": "English",
    "hi": "Hindi (Devanagari script)",
    "pa": "Punjabi (Gurmukhi script)",
}


_hits = {}
_hits_lock = threading.Lock()


def too_many(bucket, limit, window):
    """True when `bucket` has already made `limit` calls in the last `window` seconds."""
    now = time.time()
    with _hits_lock:
        recent = [t for t in _hits.get(bucket, []) if now - t < window]
        if len(recent) >= limit:
            _hits[bucket] = recent
            return True
        recent.append(now)
        _hits[bucket] = recent
    return False


def clear_hits(bucket):
    with _hits_lock:
        _hits.pop(bucket, None)


def err(msg, code=400):
    return jsonify({"error": msg}), code


def auth(role=None):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            header = request.headers.get("Authorization", "")
            token = header[7:] if header.startswith("Bearer ") else ""
            try:
                uid = signer.loads(token, max_age=TOKEN_AGE)["uid"]
            except (BadSignature, SignatureExpired, KeyError):
                return err("Your session has expired. Log in again.", 401)
            user = db.get_user(uid)
            if not user:
                return err("Account not found. Log in again.", 401)
            if role and user["role"] != role:
                return err(f"Only {role.lower()}s can do this.", 403)
            g.user = user
            return fn(*a, **kw)
        return wrapper
    return deco


def verification_error(user):
    """Message + status code if this buyer is not an admin-approved buyer, else None."""
    status = user.get("verification_status", "unverified")
    if user.get("is_verified") and status == "approved":
        return None
    if status == "pending":
        return "Your GSTIN is pending admin approval. You can make offers once approved.", 403
    if status == "rejected":
        reason = user.get("rejection_reason") or "No reason given"
        return f"Your verification was rejected ({reason}). Submit a valid GSTIN to reapply.", 403
    return "Submit your GSTIN and wait for admin approval before making offers.", 403


def session_for(user):
    return {"token": signer.dumps({"uid": user["id"]}), "user": user}


def is_valid_gstin(gstin):
    if not GSTIN_RE.fullmatch(gstin):
        return False
    total = 0
    for i, ch in enumerate(gstin[:14]):
        prod = GSTIN_CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += (prod // 36) + (prod % 36)
    expected = GSTIN_CHARS[(36 - (total % 36)) % 36]
    return gstin[14] == expected


def validate_price(raw):
    try:
        price = float(raw)
    except (TypeError, ValueError):
        return None, "Enter a valid numeric price per kg."
    if price <= 0:
        return None, "Enter a price above ₹0 per kg."
    if price > MAX_PRICE_PER_KG:
        return None, f"Unreasonable price (₹{price:g}/kg). Enter a realistic rate up to ₹{int(MAX_PRICE_PER_KG)}/kg."
    return round(price, 2), None


def parse_ts(ts_str):
    if not ts_str:
        return None
    try:
        return datetime.strptime(ts_str[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def compute_time_to_match_hours(lot_created_at, matches):
    """Time (hours) from lot creation until the first verified matching buyer demand appeared."""
    if not matches:
        return None
    lot_dt = parse_ts(lot_created_at)
    match_dts = [dt for dt in (parse_ts(m.get("created_at")) for m in matches) if dt]
    if not lot_dt or not match_dts:
        return None
    earliest_match = min(match_dts)
    delta = (earliest_match - lot_dt).total_seconds()
    return round(max(delta, 0.0) / 3600.0, 2)


def crop_has_mandi_match(crop, mandi_rows):
    """Loose crop match so 'Ginger' matches 'Ginger(Green)' just like the frontend."""
    needle = re.sub(r"\(.*?\)", "", str(crop or "")).strip().lower()
    if not needle:
        return False
    for r in mandi_rows:
        comm = str(r.get("commodity", "")).strip().lower()
        base = re.sub(r"\(.*?\)", "", comm).strip()
        if needle == comm or needle == base or needle in comm or base in needle:
            return True
    return False


# ---------- AI / Auto Translation (English <-> Hindi <-> Punjabi) ----------
def _translate_via_gemini(texts, target_lang):
    api_key = os.environ.get("GEMINI_API_KEY", GEMINI_API_KEY).strip()
    if not api_key or not texts:
        return None
    lang_label = LANG_NAMES.get(target_lang, target_lang)
    prompt = (
        f"Translate each UI string in the following JSON array into natural, farmer-friendly {lang_label} "
        f"for an Indian agricultural marketplace app called AgriConnect. "
        f"Keep numbers, ₹ symbols, units (kg), GSTIN codes, and the brand name 'AgriConnect' intact. "
        f"Return ONLY a JSON array of translated strings of the exact same length and order.\n"
        f"{json.dumps(texts, ensure_ascii=False)}"
    )
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-3.5-flash-lite:generateContent?key={urllib.parse.quote(api_key)}"
    )
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw = data["candidates"][0]["content"]["parts"][0]["text"]
        arr = json.loads(raw)
        if isinstance(arr, list) and len(arr) == len(texts):
            return {src: str(dst) for src, dst in zip(texts, arr)}
    except Exception:
        return None
    return None


def _translate_single_gtx(text, target_lang):
    q = urllib.parse.quote(text)
    url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl={target_lang}&dt=t&q={q}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return "".join(part[0] for part in data[0] if part and part[0])
    except Exception:
        return text


def _translate_via_gtx(texts, target_lang):
    """Free fallback translator using batched chunks so no API key is required."""
    out = {}
    sep = "\n###\n"
    chunk_size = 15
    for i in range(0, len(texts), chunk_size):
        chunk = texts[i : i + chunk_size]
        joined = sep.join(chunk)
        translated_joined = _translate_single_gtx(joined, target_lang)
        parts = [p.strip() for p in re.split(r"\n\s*#{2,4}\s*\n", translated_joined)]
        if len(parts) == len(chunk):
            for src, dst in zip(chunk, parts):
                out[src] = dst or src
        else:
            for src in chunk:
                out[src] = _translate_single_gtx(src, target_lang)
    return out


@app.post("/api/translate-batch")
def translate_batch():
    d = request.get_json(silent=True) or {}
    target = str(d.get("target", "en")).strip().lower()
    raw_texts = d.get("texts") or []
    if target not in LANG_NAMES:
        return err("Supported languages are en, hi, and pa.")
    if too_many(("translate", request.remote_addr), 40, 60):
        return err("Too many translation requests. Wait a minute and try again.", 429)
    if not isinstance(raw_texts, list):
        return err("texts must be a list.")

    unique = []
    seen = set()
    for t in raw_texts[:60]:
        s = str(t or "").strip()
        if s and len(s) <= 300 and s not in seen:
            seen.add(s)
            unique.append(s)

    if target == "en" or not unique:
        return jsonify({"translations": {s: s for s in unique}, "engine": "identity"})

    cached = db.get_cached_translations(unique, target)
    missing = [s for s in unique if s not in cached]
    engine = "cache"

    if missing:
        fresh = _translate_via_gemini(missing, target)
        if fresh:
            engine = "gemini"
        else:
            fresh = _translate_via_gtx(missing, target)
            engine = "google"
        to_save = {k: v for k, v in fresh.items() if v}
        db.save_cached_translations(to_save, target)
        cached.update(to_save)

    return jsonify({
        "translations": {s: cached.get(s, s) for s in unique},
        "engine": engine,
    })


# ---------- auth & buyer verification ----------
@app.post("/api/register")
def register():
    d = request.get_json(silent=True) or {}
    name = str(d.get("name", "")).strip()
    phone = re.sub(r"\s+", "", str(d.get("phone", "")))
    password = str(d.get("password", ""))
    role = d.get("role")
    business_id = str(d.get("business_id", "")).strip().upper() if role == "Buyer" else ""

    if not name:
        return err("Enter your name.")
    if not re.fullmatch(r"\+?\d{10,13}", phone):
        return err("Enter a valid phone number with 10 digits.")
    if len(password) < 6:
        return err("Use a password with at least 6 characters.")
    if role not in ROLES:
        return err("Choose whether you are a farmer or a buyer.")
    if db.phone_exists(phone):
        return err("This phone number is already registered. Log in instead.", 409)

    is_verified = 1 if role == "Farmer" else 0
    v_status = "approved" if role == "Farmer" else "unverified"
    if role == "Buyer" and business_id:
        if not is_valid_gstin(business_id):
            return err("Invalid GSTIN format or checksum. Double-check your 15-character GSTIN.")
        if db.gstin_exists(business_id):
            return err("This GSTIN is already registered to another account.", 409)
        v_status = "pending"

    uid = db.register_user(name, phone, password, role, business_id, is_verified, v_status)
    return jsonify(session_for(db.get_user(uid))), 201


@app.post("/api/verify-buyer")
@auth("Buyer")
def verify_buyer():
    d = request.get_json(silent=True) or {}
    business_id = str(d.get("business_id", "")).strip().upper()
    if not is_valid_gstin(business_id):
        return err("Invalid GSTIN format or checksum. Double-check your 15-character GSTIN.")
    if db.gstin_exists(business_id, exclude_uid=g.user["id"]):
        return err("This GSTIN is already registered to another account.", 409)
    return jsonify(db.submit_buyer_gstin(g.user["id"], business_id))


@app.get("/api/admin/pending-buyers")
@auth("Admin")
def admin_pending_buyers():
    return jsonify(db.pending_buyers())


@app.post("/api/admin/buyers/<int:uid>/approve")
@auth("Admin")
def admin_approve_buyer(uid):
    user = db.approve_buyer(uid)
    if not user:
        return err("Buyer not found or not pending approval.", 404)
    return jsonify(user)


@app.post("/api/admin/buyers/<int:uid>/reject")
@auth("Admin")
def admin_reject_buyer(uid):
    reason = str((request.get_json(silent=True) or {}).get("reason", "")).strip()
    if not reason:
        return err("Provide a short reason for rejection.")
    user = db.reject_buyer(uid, reason)
    if not user:
        return err("Buyer not found or not pending approval.", 404)
    return jsonify(user)


@app.post("/api/login")
def login():
    d = request.get_json(silent=True) or {}
    phone = re.sub(r"\s+", "", str(d.get("phone", "")))
    bucket = ("login", request.remote_addr, phone)
    if too_many(bucket, 8, 300):
        return err("Too many failed log-in attempts. Wait 5 minutes and try again.", 429)
    user = db.check_login(phone, str(d.get("password", "")))
    if not user:
        return err("Phone number or password is wrong. Check both and try again.", 401)
    clear_hits(bucket)
    return jsonify(session_for(user))


@app.get("/api/me")
@auth()
def me():
    return jsonify(g.user)


# ---------- listings ----------
def clean_listing(d):
    crop = str(d.get("crop", "")).strip()
    quantity = str(d.get("quantity", "")).strip()
    location = str(d.get("location", "")).strip()
    quality = d.get("quality")
    price, price_err = validate_price(d.get("price_per_kg"))
    if not crop or not quantity or not location:
        return None, "Fill in crop, quantity and location."
    if quality not in ("A", "B", "C"):
        return None, "Choose a quality grade: A, B or C."
    if price_err:
        return None, price_err
    return {"crop": crop, "quantity": quantity, "quality": quality, "location": location, "price_per_kg": price}, None


def listing_routes(name, create, mine, everyone, delete, role):
    def post():
        item, e = clean_listing(request.get_json(silent=True) or {})
        if e:
            return err(e)
        item_id = create(g.user["id"], item)
        mandi_rows, _ = load_prices_with_stats()
        resp = {"id": item_id}
        if not mandi_rows:
            resp["mandi_warning"] = "Mandi price data is currently unavailable."
        elif not crop_has_mandi_match(item["crop"], mandi_rows):
            resp["mandi_warning"] = f"No mandi reference price found for '{item['crop']}'."
        return jsonify(resp), 201

    def get_mine():
        return jsonify(mine(g.user["id"]))

    def get_all():
        return jsonify(everyone())

    def remove(item_id):
        res = delete(item_id, g.user["id"])
        if res == "locked":
            kind = "lot" if name == "lots" else "demand"
            return err(f"Cannot delete a {kind} that already has an accepted or completed offer.", 409)
        if res != "ok":
            return err("Listing not found, or it belongs to someone else.", 404)
        return jsonify({"ok": True})

    app.add_url_rule(f"/api/{name}", f"post_{name}", auth(role)(post), methods=["POST"])
    app.add_url_rule(f"/api/{name}/mine", f"mine_{name}", auth(role)(get_mine))
    app.add_url_rule(f"/api/{name}/all", f"all_{name}", auth()(get_all))
    app.add_url_rule(f"/api/{name}/<int:item_id>", f"del_{name}", auth(role)(remove), methods=["DELETE"])


listing_routes("lots", db.create_lot, db.my_lots, db.all_lots, db.delete_lot, "Farmer")
listing_routes("demand", db.create_demand, db.my_demand, db.all_demand, db.delete_demand, "Buyer")


# ---------- offers & transactions ----------
@app.post("/api/offers")
@auth("Buyer")
def create_offer():
    problem = verification_error(g.user)
    if problem:
        return err(*problem)

    d = request.get_json(silent=True) or {}
    try:
        lot_id = int(d.get("lot_id"))
    except (TypeError, ValueError):
        return err("Invalid lot ID.")
    lot = db.get_lot(lot_id)
    if not lot:
        return err("Lot not found.", 404)
    if lot.get("status") == "Sold":
        return err("This lot has already been sold.", 409)
    if db.has_open_offer(lot_id, g.user["id"]):
        return err("You already have an open offer on this lot.", 409)

    price, price_err = validate_price(d.get("offered_price"))
    if price_err:
        return err(price_err)
    quantity = str(d.get("quantity", lot["quantity"])).strip()
    if not quantity:
        return err("Enter a quantity for your offer.")

    offer_id = db.create_offer(lot_id, g.user["id"], price, quantity)
    return jsonify({"id": offer_id, "status": "Offered"}), 201


@app.get("/api/offers/mine")
@auth()
def my_offers():
    if g.user["role"] == "Farmer":
        return jsonify(db.offers_for_farmer(g.user["id"]))
    return jsonify(db.offers_for_buyer(g.user["id"]))


@app.patch("/api/offers/<int:offer_id>/status")
@auth()
def update_offer(offer_id):
    offer = db.get_offer(offer_id)
    if not offer or g.user["id"] not in (offer["farmer_id"], offer["buyer_id"]):
        return err("Offer not found, or you are not part of this trade.", 404)
    new_status = (request.get_json(silent=True) or {}).get("status")
    if new_status != "Completed" and offer["farmer_id"] != g.user["id"]:
        return err("Only the farmer who posted the lot can accept or reject this offer.", 403)
    allowed = VALID_TRANSITIONS.get(offer["status"], ())
    if new_status not in allowed:
        return err(f"Cannot move offer from {offer['status']} to {new_status}.")
    if new_status == "Accepted" and offer.get("lot_status") == "Sold":
        return err("This lot already has an accepted offer.", 409)
    db.update_offer_status(offer_id, offer["lot_id"], new_status)
    return jsonify({"id": offer_id, "status": new_status})


# ---------- farmer proposals on buyer demands ----------
@app.post("/api/proposals")
@auth("Farmer")
def create_proposal():
    d = request.get_json(silent=True) or {}
    try:
        demand_id = int(d.get("demand_id"))
    except (TypeError, ValueError):
        return err("Invalid demand ID.")
    demand = db.get_demand(demand_id)
    if not demand:
        return err("Demand listing not found.", 404)
    if demand.get("status") in ("Fulfilled", "Sold"):
        return err("This demand has already been fulfilled.", 409)
    if db.has_open_proposal(demand_id, g.user["id"]):
        return err("You already have an open offer for this demand.", 409)

    raw_price = d.get("proposed_price") if d.get("proposed_price") is not None else d.get("offered_price")
    price, price_err = validate_price(raw_price)
    if price_err:
        return err(price_err)
    quantity = str(d.get("quantity", demand["quantity"])).strip()
    if not quantity:
        return err("Enter a quantity for your proposal.")

    # Farmers can offer a price directly on any open buyer demand (just like buyers offer on lots),
    # or optionally link one of their open lots of the same crop.
    open_lots = db.open_lots_for_crop(g.user["id"], demand["crop"])
    raw_lot_id = d.get("lot_id")
    if raw_lot_id not in (None, ""):
        try:
            lot_id = int(raw_lot_id)
        except (TypeError, ValueError):
            return err("Invalid lot ID.")
        lot = next((x for x in open_lots if x["id"] == lot_id), None)
        if lot is None:
            return err("Choose one of your open lots of this crop.", 403)
        selected_lot_id = lot["id"]
    else:
        selected_lot_id = open_lots[0]["id"] if len(open_lots) == 1 else None

    pid = db.create_proposal(demand_id, g.user["id"], demand["buyer_id"], price, quantity, selected_lot_id)
    return jsonify({"id": pid, "status": "Proposed"}), 201


@app.get("/api/proposals/mine")
@auth()
def my_proposals():
    if g.user["role"] == "Farmer":
        return jsonify(db.proposals_for_farmer(g.user["id"]))
    return jsonify(db.proposals_for_buyer(g.user["id"]))


@app.patch("/api/proposals/<int:proposal_id>/status")
@auth()
def update_proposal(proposal_id):
    prop = db.get_proposal(proposal_id)
    if not prop or g.user["id"] not in (prop["buyer_id"], prop["farmer_id"]):
        return err("Proposal not found, or you are not part of this trade.", 404)
    new_status = (request.get_json(silent=True) or {}).get("status")
    if new_status != "Completed" and prop["buyer_id"] != g.user["id"]:
        return err("Only the buyer who posted the demand can accept or reject this offer.", 403)
    if new_status == "Accepted":
        problem = verification_error(g.user)
        if problem:
            return err(*problem)
        if prop.get("demand_status") in ("Fulfilled", "Sold"):
            return err("This demand already has an accepted offer.", 409)
        if prop.get("lot_id"):
            lot = db.get_lot(prop["lot_id"])
            if not lot or lot.get("status") == "Sold":
                return err("This lot has already been sold.", 409)
    allowed = VALID_PROPOSAL_TRANSITIONS.get(prop["status"], ())
    if new_status not in allowed:
        return err(f"Cannot move proposal from {prop['status']} to {new_status}.")
    db.update_proposal_status(proposal_id, new_status)
    return jsonify({"id": proposal_id, "status": new_status})


# ---------- trade chat (only after offer/proposal is accepted) ----------
def _check_chat_access(thread_type, thread_id, uid, for_sending=False):
    if thread_type == "offer":
        item = db.get_offer(thread_id)
        if not item:
            return "Offer not found.", 404
        if uid not in (item["farmer_id"], item["buyer_id"]):
            return "You are not part of this trade.", 403
        if item["status"] not in ("Accepted", "Completed"):
            return "Chat unlocks only after the offer is accepted.", 403
        if for_sending and (item["status"] == "Completed" or item.get("chat_closed")):
            return "This trade is marked done. Chat is closed.", 403
        return None, 200
    if thread_type == "proposal":
        item = db.get_proposal(thread_id)
        if not item:
            return "Proposal not found.", 404
        if uid not in (item["farmer_id"], item["buyer_id"]):
            return "You are not part of this trade.", 403
        if item["status"] not in ("Accepted", "Completed"):
            return "Chat unlocks only after the proposal is accepted.", 403
        if for_sending and (item["status"] == "Completed" or item.get("chat_closed")):
            return "This trade is marked done. Chat is closed.", 403
        return None, 200
    return "Invalid chat thread type.", 400


@app.get("/api/chat/<thread_type>/<int:thread_id>")
@auth()
def list_chat(thread_type, thread_id):
    msg, code = _check_chat_access(thread_type, thread_id, g.user["id"], for_sending=False)
    if msg:
        return err(msg, code)
    return jsonify(db.get_messages(thread_type, thread_id))


@app.post("/api/chat/<thread_type>/<int:thread_id>")
@auth()
def send_chat(thread_type, thread_id):
    msg, code = _check_chat_access(thread_type, thread_id, g.user["id"], for_sending=True)
    if msg:
        return err(msg, code)
    body = str((request.get_json(silent=True) or {}).get("body", "")).strip()
    if not body:
        return err("Message cannot be empty.")
    if len(body) > 1000:
        return err("Message is too long (max 1000 characters).")
    return jsonify(db.add_message(thread_type, thread_id, g.user["id"], body)), 201


@app.post("/api/chat/<thread_type>/<int:thread_id>/close")
@auth()
def close_chat(thread_type, thread_id):
    msg, code = _check_chat_access(thread_type, thread_id, g.user["id"], for_sending=False)
    if msg:
        return err(msg, code)
    item = db.get_offer(thread_id) if thread_type == "offer" else db.get_proposal(thread_id)
    if item["status"] != "Completed":
        return err("Mark the trade as completed before closing the chat.", 400)
    db.close_chat_thread(thread_type, thread_id)
    return jsonify({"ok": True, "chat_closed": True})


# ---------- Razorpay payments (live API when keys set, built-in test checkout fallback) ----------
def _get_payable_trade(trade_type, trade_id, buyer_uid):
    if trade_type not in ("offer", "proposal"):
        return None, ("Invalid trade type. Use 'offer' or 'proposal'.", 400)
    try:
        tid = int(trade_id)
    except (TypeError, ValueError):
        return None, ("Invalid trade ID.", 400)
    item = db.get_offer(tid) if trade_type == "offer" else db.get_proposal(tid)
    if not item:
        return None, (f"{trade_type.capitalize()} not found.", 404)
    if item.get("buyer_id") != buyer_uid:
        return None, ("Only the buyer in this trade can make a payment.", 403)
    if item.get("status") not in ("Accepted", "Completed"):
        return None, ("Payment is only available after the trade is accepted.", 400)
    if item.get("payment_status") == "Paid":
        return None, ("This trade has already been paid.", 409)
    return item, None


def _create_razorpay_order_remote(key_id, key_secret, amount_paise, receipt, notes):
    payload = json.dumps({
        "amount": amount_paise,
        "currency": "INR",
        "receipt": receipt,
        "notes": notes,
    }).encode("utf-8")
    creds = base64.b64encode(f"{key_id}:{key_secret}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        "https://api.razorpay.com/v1/orders",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Basic {creds}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _razorpay_hmac(secret, order_id, payment_id):
    msg = f"{order_id}|{payment_id}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


@app.post("/api/payments/create-order")
@auth("Buyer")
def create_payment_order():
    d = request.get_json(silent=True) or {}
    trade_type = str(d.get("trade_type", "")).strip().lower()
    trade_id = d.get("trade_id")
    item, problem = _get_payable_trade(trade_type, trade_id, g.user["id"])
    if problem:
        return err(*problem)

    amount_inr = float(item["total_amount"])
    amount_paise = max(int(round(amount_inr * 100)), 100)
    receipt = f"agri_{trade_type}_{item['id']}_{int(time.time())}"
    notes = {
        "trade_type": trade_type,
        "trade_id": str(item["id"]),
        "crop": str(item.get("crop", "")),
        "quantity": str(item.get("quantity", "")),
    }

    key_id = os.environ.get("RAZORPAY_KEY_ID", RAZORPAY_KEY_ID).strip()
    key_secret = os.environ.get("RAZORPAY_KEY_SECRET", RAZORPAY_KEY_SECRET).strip()

    if key_id and key_secret:
        try:
            remote_order = _create_razorpay_order_remote(key_id, key_secret, amount_paise, receipt, notes)
            order_id = remote_order["id"]
            mode = "live"
        except Exception:
            # Fall back to built-in Razorpay test checkout if key is inactive or offline
            order_id = f"order_test_{trade_type}_{item['id']}_{int(time.time() * 1000)}"
            mode = "demo"
    else:
        order_id = f"order_test_{trade_type}_{item['id']}_{int(time.time() * 1000)}"
        key_id = "rzp_test_agriconnect_demo"
        mode = "demo"

    db.save_payment_order(trade_type, item["id"], order_id)
    farmer = db.get_user(item.get("farmer_id")) or {}

    return jsonify({
        "order_id": order_id,
        "amount": amount_paise,
        "amount_inr": amount_inr,
        "currency": "INR",
        "key_id": key_id,
        "mode": mode,
        "trade_type": trade_type,
        "trade_id": item["id"],
        "crop": item.get("crop", ""),
        "quantity": item.get("quantity", ""),
        "price_per_kg": item.get("offered_price") or item.get("proposed_price") or 0,
        "farmer_name": farmer.get("name", "Farmer"),
        "buyer": {
            "name": g.user.get("name", ""),
            "phone": g.user.get("phone", ""),
        },
    })


@app.post("/api/payments/verify")
@auth("Buyer")
def verify_payment():
    d = request.get_json(silent=True) or {}
    trade_type = str(d.get("trade_type", "")).strip().lower()
    trade_id = d.get("trade_id")
    order_id = str(d.get("razorpay_order_id", "")).strip()
    payment_id = str(d.get("razorpay_payment_id", "")).strip()
    signature = str(d.get("razorpay_signature", "")).strip()

    item, problem = _get_payable_trade(trade_type, trade_id, g.user["id"])
    if problem:
        return err(*problem)

    if not order_id or not payment_id or not signature:
        return err("Missing Razorpay order ID, payment ID, or signature.")
    if item.get("razorpay_order_id") != order_id:
        return err("Order ID does not match the active order for this trade.", 400)

    key_id = os.environ.get("RAZORPAY_KEY_ID", RAZORPAY_KEY_ID).strip()
    key_secret = os.environ.get("RAZORPAY_KEY_SECRET", RAZORPAY_KEY_SECRET).strip()

    if key_id and key_secret and not order_id.startswith("order_test_"):
        expected = _razorpay_hmac(key_secret, order_id, payment_id)
        if not hmac.compare_digest(expected, signature):
            return err("Razorpay payment signature verification failed.", 400)
    else:
        expected_demo = _razorpay_hmac(SECRET, order_id, payment_id)
        if signature != "demo_verified" and not hmac.compare_digest(expected_demo, signature):
            return err("Payment signature verification failed.", 400)

    amount_inr = float(item["total_amount"])
    db.mark_trade_paid(trade_type, item["id"], order_id, payment_id, amount_inr)

    if not item.get("chat_closed"):
        db.add_message(
            trade_type,
            item["id"],
            g.user["id"],
            f"Paid ₹{amount_inr:,.2f} via Razorpay (Payment ID: {payment_id}).",
        )

    updated = db.get_offer(item["id"]) if trade_type == "offer" else db.get_proposal(item["id"])
    return jsonify({
        "ok": True,
        "payment_status": "Paid",
        "razorpay_order_id": order_id,
        "razorpay_payment_id": payment_id,
        "paid_amount": amount_inr,
        "paid_at": updated.get("paid_at", ""),
    })


# ---------- matching (approved buyers <-> open lots) ----------
@app.get("/api/lots/<int:lot_id>/matches")
@auth("Farmer")
def lot_matches(lot_id):
    lot = db.get_lot(lot_id)
    if not lot or lot["farmer_id"] != g.user["id"]:
        return err("Lot not found, or it belongs to someone else.", 404)
    matches = db.matching_demands_for_lot(lot)
    return jsonify({
        "lot_id": lot_id,
        "matches": matches,
        "time_to_match_hours": compute_time_to_match_hours(lot.get("created_at"), matches),
    })


@app.get("/api/demand/<int:demand_id>/matches")
@auth("Buyer")
def demand_matches(demand_id):
    demand = db.get_demand(demand_id)
    if not demand or demand["buyer_id"] != g.user["id"]:
        return err("Demand listing not found, or it belongs to someone else.", 404)
    return jsonify({
        "demand_id": demand_id,
        "matches": db.matching_lots_for_demand(demand),
    })


# ---------- mandi prices (prices.csv + 5-day auto-sync from data.gov.in for Punjab) ----------
def _mandi_sync_enabled():
    flag = os.environ.get("MANDI_AUTO_SYNC", "1" if MANDI_AUTO_SYNC else "0").strip().lower()
    key = os.environ.get("DATA_GOV_API_KEY", DATA_GOV_API_KEY).strip()
    return bool(key) and flag not in ("0", "false", "no", "off")


def sync_mandi_prices_from_gov(force=False):
    """Fetches Punjab mandi prices from data.gov.in and atomically replaces prices.csv."""
    global _last_mandi_attempt
    key = os.environ.get("DATA_GOV_API_KEY", DATA_GOV_API_KEY).strip()
    if not key:
        return False, "DATA_GOV_API_KEY is not set."

    path = os.path.join(HERE, "prices.csv")
    now = time.time()
    max_age_sec = MANDI_SYNC_DAYS * 86400

    if not force:
        if not _mandi_sync_enabled():
            return False, "Auto-sync disabled."
        if os.path.exists(path) and (now - os.path.getmtime(path)) < max_age_sec:
            return False, "prices.csv is still fresh (< 5 days old)."
        if (now - _last_mandi_attempt) < 600:
            return False, "Recent sync attempt cooldown."

    _last_mandi_attempt = now
    params = {
        "api-key": key,
        "format": "json",
        "limit": "1000",
    }
    state = os.environ.get("MANDI_STATE", MANDI_STATE).strip()
    if state:
        params["filters[state]"] = state

    url = f"https://api.data.gov.in/resource/{DATA_GOV_RESOURCE_ID}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "AgriConnect/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        records = data.get("records") or []
        if not records:
            return False, "API returned 0 records; kept existing prices.csv."

        fieldnames = [
            "State", "District", "Market", "Commodity", "Variety",
            "Grade", "Arrival_Date", "Min_Price", "Max_Price", "Modal_Price",
        ]
        tmp_path = path + ".tmp"
        with open(tmp_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for rec in records:
                low = {k.lower(): v for k, v in rec.items()}
                writer.writerow({
                    "State": low.get("state", ""),
                    "District": low.get("district", ""),
                    "Market": low.get("market", ""),
                    "Commodity": low.get("commodity", ""),
                    "Variety": low.get("variety", ""),
                    "Grade": low.get("grade", ""),
                    "Arrival_Date": low.get("arrival_date", ""),
                    "Min_Price": low.get("min_price", ""),
                    "Max_Price": low.get("max_price", ""),
                    "Modal_Price": low.get("modal_price", ""),
                })
        os.replace(tmp_path, path)
        return True, f"Updated prices.csv with {len(records)} {state or 'all-India'} records."
    except Exception as exc:
        return False, f"Sync failed (kept existing prices.csv): {exc}"


_sync_thread = None


def _sync_in_background():
    """Refresh stale prices without making the person who opened the page wait for data.gov.in."""
    global _sync_thread
    if _sync_thread is not None and _sync_thread.is_alive():
        return
    _sync_thread = threading.Thread(target=sync_mandi_prices_from_gov, daemon=True)
    _sync_thread.start()


def load_prices_with_stats():
    if _mandi_sync_enabled():
        _sync_in_background()
    path = os.path.join(HERE, "prices.csv")
    if not os.path.exists(path):
        return [], {"missing_file": True, "skipped_rows": 0, "last_updated": None}
    out = []
    skipped = 0
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {k.replace("_x0020_", "_"): v for k, v in r.items()}
            try:
                lo, hi, mo = (float(r[k]) / 100 for k in ("Min_Price", "Max_Price", "Modal_Price"))
            except (KeyError, TypeError, ValueError):
                skipped += 1
                continue
            if mo < 0.5 or hi < 0.5 or lo < 0:  # Agmarknet placeholder rows such as 0.01 per quintal
                skipped += 1
                continue
            out.append({
                "state": r.get("State", ""), "district": r.get("District", ""), "market": r.get("Market", ""),
                "commodity": r.get("Commodity", ""), "variety": r.get("Variety", ""), "grade": r.get("Grade", ""),
                "date": r.get("Arrival_Date", ""), "min": round(lo, 2), "max": round(hi, 2), "modal": round(mo, 2),
            })
    mtime = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M:%S")
    return out, {"missing_file": False, "skipped_rows": skipped, "last_updated": mtime}


@app.get("/api/prices")
def prices():
    rows, _ = load_prices_with_stats()
    return jsonify(rows)


@app.get("/api/price-suggestion")
@auth()
def price_suggestion():
    """Fair price range for a crop and grade, from the current mandi rates."""
    rows, _ = load_prices_with_stats()
    crop = request.args.get("crop", "")
    grade = request.args.get("grade", "B")
    return jsonify(advisor.suggest_price(crop, grade, rows))


@app.get("/api/demand/<int:demand_id>/my-lots")
@auth("Farmer")
def my_lots_for_demand(demand_id):
    """The farmer's open lots of the crop a buyer wants, so they can propose from one of them."""
    demand = db.get_demand(demand_id)
    if not demand:
        return err("Demand listing not found.", 404)
    return jsonify(db.open_lots_for_crop(g.user["id"], demand["crop"]))


@app.get("/api/prices/status")
def prices_status():
    rows, stats = load_prices_with_stats()
    return jsonify({
        "available": len(rows) > 0,
        "count": len(rows),
        "missing_file": stats["missing_file"],
        "skipped_rows": stats["skipped_rows"],
        "last_updated": stats["last_updated"],
        "auto_sync_enabled": _mandi_sync_enabled(),
        "sync_interval_days": MANDI_SYNC_DAYS,
        "state_filter": os.environ.get("MANDI_STATE", MANDI_STATE),
    })


@app.post("/api/prices/refresh")
@auth("Admin")
def refresh_prices():
    ok, msg = sync_mandi_prices_from_gov(force=True)
    if not ok:
        return err(msg, 400)
    return jsonify({"ok": True, "message": msg})


FRONTEND_DIST = os.path.abspath(os.path.join(HERE, "..", "frontend", "dist"))


@app.get("/", defaults={"path": ""})
@app.get("/<path:path>")
def serve_frontend(path):
    if path.startswith("api/"):
        return err("API endpoint not found.", 404)
    if os.path.isdir(FRONTEND_DIST):
        target = os.path.join(FRONTEND_DIST, path)
        if path and os.path.isfile(target):
            return send_from_directory(FRONTEND_DIST, path)
        index_file = os.path.join(FRONTEND_DIST, "index.html")
        if os.path.isfile(index_file):
            return send_from_directory(FRONTEND_DIST, "index.html")
    return jsonify({"status": "ok", "service": "AgriConnect API"}), 200


if __name__ == "__main__":
    db.init_db()
    app.run(host="127.0.0.1", port=5000, debug=True)
else:
    db.init_db()
