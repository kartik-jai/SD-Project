import os
import tempfile

tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
tmp.close()
os.environ["AGRICONNECT_DB"] = tmp.name

import db
import app as app_mod

db.init_db()
client = app_mod.app.test_client()

VALID_GSTIN = "22AAAAA0000A1ZC"   # valid format + mod-36 checksum
BAD_CHECKSUM = "22AAAAA0000A1Z5"  # valid format, wrong checksum

# 1. Admin cannot register via website
r = client.post("/api/register", json={"name": "A", "phone": "9999999999", "password": "secret", "role": "Admin"})
assert r.status_code == 400, r.get_json()

# 2. Invalid checksum rejected
r = client.post("/api/register", json={"name": "B1", "phone": "9000000001", "password": "secret", "role": "Buyer", "business_id": BAD_CHECKSUM})
assert r.status_code == 400, r.get_json()

# 3. Valid GSTIN sets buyer to pending (not verified)
r = client.post("/api/register", json={"name": "B1", "phone": "9000000001", "password": "secret", "role": "Buyer", "business_id": VALID_GSTIN})
assert r.status_code == 201, r.get_json()
b1_tok = r.get_json()["token"]
b1_id = r.get_json()["user"]["id"]
assert r.get_json()["user"]["verification_status"] == "pending"
assert r.get_json()["user"]["is_verified"] is False

# 4. Duplicate GSTIN rejected
r = client.post("/api/register", json={"name": "B2", "phone": "9000000002", "password": "secret", "role": "Buyer", "business_id": VALID_GSTIN})
assert r.status_code == 409, r.get_json()

# 5. Farmer posts lot; pending buyer blocked from offers & excluded from matches
f_tok = client.post("/api/register", json={"name": "F1", "phone": "8000000001", "password": "secret", "role": "Farmer"}).get_json()["token"]
lot_id = client.post("/api/lots", headers={"Authorization": f"Bearer {f_tok}"}, json={"crop": "Wheat", "quantity": "500kg", "quality": "A", "location": "Ludhiana", "price_per_kg": 25}).get_json()["id"]
client.post("/api/demand", headers={"Authorization": f"Bearer {b1_tok}"}, json={"crop": "Wheat", "quantity": "500 kg", "quality": "A", "location": "Ludhiana", "price_per_kg": 26})

r = client.post("/api/offers", headers={"Authorization": f"Bearer {b1_tok}"}, json={"lot_id": lot_id, "offered_price": 25, "quantity": "500kg"})
assert r.status_code == 403 and "pending" in r.get_json()["error"].lower()
matches = client.get(f"/api/lots/{lot_id}/matches", headers={"Authorization": f"Bearer {f_tok}"}).get_json()["matches"]
assert len(matches) == 0

# 6. Admin created via script approves buyer -> offers & matches unlock
db.register_user("Admin", "7000000001", "adminpass", "Admin", "", is_verified=1, verification_status="approved")
a_tok = client.post("/api/login", json={"phone": "7000000001", "password": "adminpass"}).get_json()["token"]
pending = client.get("/api/admin/pending-buyers", headers={"Authorization": f"Bearer {a_tok}"}).get_json()
assert len(pending) == 1 and pending[0]["id"] == b1_id

r = client.post(f"/api/admin/buyers/{b1_id}/approve", headers={"Authorization": f"Bearer {a_tok}"})
assert r.status_code == 200 and r.get_json()["is_verified"] is True

r = client.post("/api/offers", headers={"Authorization": f"Bearer {b1_tok}"}, json={"lot_id": lot_id, "offered_price": 25, "quantity": "500kg"})
assert r.status_code == 201
matches = client.get(f"/api/lots/{lot_id}/matches", headers={"Authorization": f"Bearer {f_tok}"}).get_json()["matches"]
assert len(matches) == 1

os.unlink(tmp.name)
print("ALL ADMIN APPROVAL TESTS PASSED!")