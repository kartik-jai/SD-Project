"""Tests for the price suggester, smart matching, proposal verification and rate limits.
Run: python3 test_features.py"""
import os
import tempfile

tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
tmp.close()
os.environ["AGRICONNECT_DB"] = tmp.name
os.environ["DATA_GOV_API_KEY"] = ""
os.environ["RAZORPAY_KEY_ID"] = ""
os.environ["RAZORPAY_KEY_SECRET"] = ""

import advisor
import app as app_mod
import db
import matching

db.init_db()
client = app_mod.app.test_client()
GSTIN = "22AAAAA0000A1ZC"


def reg(name, phone, role, gstin=""):
    r = client.post("/api/register", json={"name": name, "phone": phone, "password": "secret1", "role": role, "business_id": gstin})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def hdr(s):
    return {"Authorization": "Bearer " + s["token"]}


# ---- price suggester ----
rows = [{"commodity": "Onion", "modal": m, "min": m - 2, "max": m + 2, "date": "28/11/2026"} for m in (20, 22, 24, 26, 28, 30)]
a = advisor.suggest_price("onion", "A", rows)
b = advisor.suggest_price("Onion", "B", rows)
c = advisor.suggest_price("Onion", "C", rows)
assert a["available"] and a["low"] < a["high"]
assert c["mid"] < b["mid"] < a["mid"], (c, b, a)
assert a["markets"] == 6 and a["confidence"] == "medium"
assert advisor.suggest_price("Unobtainium", "A", rows)["available"] is False
assert advisor.suggest_price("on", "A", rows)["available"] is False  # too short to match safely

# ---- smart matching ----
lot = {"location": "Ludhiana, Punjab", "quality": "A", "quantity": "500 kg", "price_per_kg": 20}
perfect = {"location": "Ludhiana", "quality": "A", "quantity": "500kg", "price_per_kg": 22}
weak = {"location": "Kochi", "quality": "C", "quantity": "50 kg", "price_per_kg": 10}
sp, sw = matching.score_pair(lot, perfect), matching.score_pair(lot, weak)
assert sp["match_score"] == 100 and sp["match_label"] == "Excellent", sp
assert sw["match_score"] < 40 and sw["match_label"] == "Weak", sw
assert sp["price_gap"] == 2.0 and sw["price_gap"] == -10.0
near = matching.score_pair(lot, {**perfect, "quality": "B"})
assert 0 < 100 - near["match_score"] <= 8  # one grade apart loses a little, not everything

# ---- ranking through the API ----
farmer = reg("F", "9000000001", "Farmer")
buyer = reg("Good", "9000000002", "Buyer", GSTIN)
buyer2 = reg("Far", "9000000003", "Buyer")
admin = db.register_user("Adm", "9000000009", "adminpw1", "Admin", "", is_verified=1, verification_status="approved")
tok = client.post("/api/login", json={"phone": "9000000009", "password": "adminpw1"}).get_json()
assert client.post(f"/api/admin/buyers/{buyer['user']['id']}/approve", headers=hdr(tok)).status_code == 200
# second buyer (valid but different GSTIN) is approved too, with a poor match
db_gstin2 = "27AAPFU0939F1ZV"
assert client.post("/api/verify-buyer", json={"business_id": db_gstin2}, headers=hdr(buyer2)).status_code in (200, 201)
assert client.post(f"/api/admin/buyers/{buyer2['user']['id']}/approve", headers=hdr(tok)).status_code == 200

lot_body = {"crop": "Onion", "quantity": "500 kg", "quality": "A", "location": "Ludhiana", "price_per_kg": 20}
client.post("/api/lots", json=lot_body, headers=hdr(farmer))
client.post("/api/demand", json={**lot_body, "price_per_kg": 22}, headers=hdr(buyer))
client.post("/api/demand", json={"crop": "Onion", "quantity": "40 kg", "quality": "C", "location": "Kochi", "price_per_kg": 9}, headers=hdr(buyer2))
lot_id = client.get("/api/lots/mine", headers=hdr(farmer)).get_json()[0]["id"]
res = client.get(f"/api/lots/{lot_id}/matches", headers=hdr(farmer)).get_json()
scores = [m["match_score"] for m in res["matches"]]
assert len(scores) == 2 and scores == sorted(scores, reverse=True) and scores[0] == 100, scores
assert res["matches"][0]["buyer_name"] == "Good" and res["matches"][0]["match_parts"]

# ---- price suggestion endpoint needs login ----
assert client.get("/api/price-suggestion?crop=Onion&grade=A").status_code == 401
r = client.get("/api/price-suggestion?crop=Onion&grade=A", headers=hdr(farmer))
assert r.status_code == 200 and "available" in r.get_json()

# ---- unapproved buyer cannot accept a proposal ----
unver = reg("Unver", "9000000004", "Buyer")
client.post("/api/demand", json=lot_body, headers=hdr(unver))
did = [d for d in client.get("/api/demand/all", headers=hdr(farmer)).get_json() if d["owner_name"] == "Unver"][0]["id"]
pid = client.post("/api/proposals", json={"demand_id": did, "proposed_price": 21}, headers=hdr(farmer)).get_json()["id"]
r = client.patch(f"/api/proposals/{pid}/status", json={"status": "Accepted"}, headers=hdr(unver))
assert r.status_code == 403, r.get_json()
assert client.get(f"/api/chat/proposal/{pid}", headers=hdr(farmer)).status_code == 403
# an approved buyer can
did2 = [d for d in client.get("/api/demand/all", headers=hdr(farmer)).get_json() if d["owner_name"] == "Good"][0]["id"]
pid2 = client.post("/api/proposals", json={"demand_id": did2, "proposed_price": 21}, headers=hdr(farmer)).get_json()["id"]
assert client.patch(f"/api/proposals/{pid2}/status", json={"status": "Accepted"}, headers=hdr(buyer)).status_code == 200
# the other open proposal from the same lot was rejected automatically when this one was accepted
assert [p["status"] for p in client.get("/api/proposals/mine", headers=hdr(farmer)).get_json() if p["id"] == pid] == ["Rejected"]


# ---- farmer can offer pricing directly on a buyer demand (with or without a linked lot) ----
f2 = reg("NoLot", "9000000005", "Farmer")
# did2 was already fulfilled when buyer accepted pid2 above -> new offer on fulfilled demand returns 409
assert client.post("/api/proposals", json={"demand_id": did2, "proposed_price": 21}, headers=hdr(f2)).status_code == 409
# fulfilled demand cannot be deleted
assert client.delete(f"/api/demand/{did2}", headers=hdr(buyer)).status_code == 409

# Buyer posts a new open demand; f2 (without any lot) can offer pricing directly on it
client.post("/api/demand", json={**lot_body, "price_per_kg": 24}, headers=hdr(buyer))
did3 = [d for d in client.get("/api/demand/mine", headers=hdr(buyer)).get_json() if d.get("status") == "Open"][0]["id"]
direct_p = client.post("/api/proposals", json={"demand_id": did3, "proposed_price": 23, "quantity": "500 kg"}, headers=hdr(f2))
assert direct_p.status_code == 201, direct_p.get_json()
assert client.get(f"/api/demand/{did3}/my-lots", headers=hdr(f2)).get_json() == []
# cannot link someone else's lot
assert client.post("/api/proposals", json={"demand_id": did, "proposed_price": 21, "lot_id": lot_id}, headers=hdr(f2)).status_code == 403

# Another farmer with multiple lots can link a specific lot to another open demand
client.post("/api/demand", json={**lot_body, "price_per_kg": 25}, headers=hdr(buyer))
did4 = [d for d in client.get("/api/demand/mine", headers=hdr(buyer)).get_json() if d["id"] != did3 and d.get("status") == "Open"][0]["id"]
client.post("/api/lots", json=lot_body, headers=hdr(f2))
client.post("/api/lots", json={**lot_body, "quantity": "300 kg"}, headers=hdr(f2))
lots2 = client.get(f"/api/demand/{did4}/my-lots", headers=hdr(f2)).get_json()
assert len(lots2) == 2
pa = client.post("/api/proposals", json={"demand_id": did4, "proposed_price": 21, "lot_id": lots2[0]["id"]}, headers=hdr(f2))
assert pa.status_code == 201
mine_p = [p for p in client.get("/api/proposals/mine", headers=hdr(f2)).get_json() if p["id"] == pa.get_json()["id"]][0]
assert mine_p["lot_id"] == lots2[0]["id"] and mine_p["lot_price"] == 20
assert client.patch(f"/api/proposals/{pa.get_json()['id']}/status", json={"status": "Accepted"}, headers=hdr(buyer)).status_code == 200
sold = [l for l in client.get("/api/lots/mine", headers=hdr(f2)).get_json() if l["id"] == lots2[0]["id"]][0]
assert sold["status"] == "Sold"  # accepting sells the linked lot and marks the demand Fulfilled
fulfilled_d = [d for d in client.get("/api/demand/mine", headers=hdr(buyer)).get_json() if d["id"] == did4][0]
assert fulfilled_d["status"] == "Fulfilled"
assert client.post("/api/proposals", json={"demand_id": did, "proposed_price": 21, "lot_id": lots2[0]["id"]}, headers=hdr(f2)).status_code == 403  # sold lot cannot be reused
# Accepted demand offer can be marked Completed
assert client.patch(f"/api/proposals/{pa.get_json()['id']}/status", json={"status": "Completed"}, headers=hdr(f2)).status_code == 200

# ---- an old database without lot_id upgrades itself ----
import sqlite3
old = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
old.close()
cx = sqlite3.connect(old.name)
cx.executescript("CREATE TABLE proposals (id INTEGER PRIMARY KEY AUTOINCREMENT, demand_id INTEGER, farmer_id INTEGER, buyer_id INTEGER, proposed_price REAL, quantity TEXT, status TEXT DEFAULT 'Proposed', chat_closed INTEGER DEFAULT 0, created_at TEXT, updated_at TEXT); INSERT INTO proposals (demand_id,farmer_id,buyer_id,proposed_price,quantity) VALUES (1,1,2,20,'5 kg');")
cx.commit()
cx.close()
keep = db.DB_PATH
db.DB_PATH = old.name
db.init_db()
cx = sqlite3.connect(old.name)
assert "lot_id" in [r[1] for r in cx.execute("PRAGMA table_info(proposals)")]
assert cx.execute("SELECT count(*), max(lot_id) FROM proposals").fetchone() == (1, None)
cx.close()
db.DB_PATH = keep

# ---- rate limits ----
for _ in range(8):
    assert client.post("/api/login", json={"phone": "9000000001", "password": "wrong"}).status_code == 401
assert client.post("/api/login", json={"phone": "9000000001", "password": "wrong"}).status_code == 429
assert client.post("/api/login", json={"phone": "9000000001", "password": "secret1"}).status_code == 429  # locked for the window
for _ in range(40):
    client.post("/api/translate-batch", json={"target": "en", "texts": ["x"]})
assert client.post("/api/translate-batch", json={"target": "en", "texts": ["x"]}).status_code == 429

# ---- placeholder prices (0.01 per quintal) are ignored ----
rows_now, stats_now = app_mod.load_prices_with_stats()
assert all(r["modal"] >= 0.5 for r in rows_now) and stats_now["skipped_rows"] >= 1

# ---- Razorpay order creation & payment verification ----
# pid2 is already Accepted (Onion, 500 kg @ ₹21/kg -> ₹10,500 = 1050000 paise)
assert client.post("/api/payments/create-order", json={"trade_type": "proposal", "trade_id": pid2}, headers=hdr(farmer)).status_code == 403
order_res = client.post("/api/payments/create-order", json={"trade_type": "proposal", "trade_id": pid2}, headers=hdr(buyer))
assert order_res.status_code == 200, order_res.get_json()
order_json = order_res.get_json()
assert order_json["amount_inr"] == 10500.0 and order_json["amount"] == 1050000

# invalid signature is rejected
bad_verify = client.post(
    "/api/payments/verify",
    json={
        "trade_type": "proposal",
        "trade_id": pid2,
        "razorpay_order_id": order_json["order_id"],
        "razorpay_payment_id": "pay_test_123",
        "razorpay_signature": "invalid_signature",
    },
    headers=hdr(buyer),
)
assert bad_verify.status_code == 400

# valid signature marks trade Paid and posts confirmation message in chat
ok_verify = client.post(
    "/api/payments/verify",
    json={
        "trade_type": "proposal",
        "trade_id": pid2,
        "razorpay_order_id": order_json["order_id"],
        "razorpay_payment_id": "pay_test_123",
        "razorpay_signature": "demo_verified",
    },
    headers=hdr(buyer),
)
assert ok_verify.status_code == 200 and ok_verify.get_json()["payment_status"] == "Paid"

# duplicate payment attempt returns 409
dup_order = client.post("/api/payments/create-order", json={"trade_type": "proposal", "trade_id": pid2}, headers=hdr(buyer))
assert dup_order.status_code == 409

print("ALL FEATURE TESTS PASSED!")
