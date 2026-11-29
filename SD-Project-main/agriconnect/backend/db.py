"""SQLite access for AgriConnect. Schema matches the original Streamlit project's table.db."""
import os
import re
import sqlite3
import matching
from werkzeug.security import check_password_hash, generate_password_hash

DB_PATH = os.environ.get("AGRICONNECT_DB", os.path.join(os.path.dirname(__file__), "table.db"))


def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT, phone TEXT UNIQUE, password TEXT, role TEXT,
                business_id TEXT DEFAULT '',
                is_verified INTEGER DEFAULT 0,
                verification_status TEXT DEFAULT 'unverified',
                rejection_reason TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS lots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                farmer_id INTEGER, crop TEXT, quantity TEXT, quality TEXT, location TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP, price_per_kg REAL DEFAULT 0,
                status TEXT DEFAULT 'Open');
            CREATE TABLE IF NOT EXISTS demand (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                buyer_id INTEGER, crop TEXT, quantity TEXT, quality TEXT, location TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP, price_per_kg REAL DEFAULT 0,
                status TEXT DEFAULT 'Open');
            CREATE TABLE IF NOT EXISTS offers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lot_id INTEGER NOT NULL,
                buyer_id INTEGER NOT NULL,
                offered_price REAL NOT NULL,
                quantity TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Offered',
                chat_closed INTEGER DEFAULT 0,
                payment_status TEXT DEFAULT 'Unpaid',
                razorpay_order_id TEXT DEFAULT '',
                razorpay_payment_id TEXT DEFAULT '',
                paid_amount REAL DEFAULT 0,
                paid_at TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS proposals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                demand_id INTEGER NOT NULL,
                farmer_id INTEGER NOT NULL,
                buyer_id INTEGER NOT NULL,
                proposed_price REAL NOT NULL,
                quantity TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Proposed',
                chat_closed INTEGER DEFAULT 0,
                payment_status TEXT DEFAULT 'Unpaid',
                razorpay_order_id TEXT DEFAULT '',
                razorpay_payment_id TEXT DEFAULT '',
                paid_amount REAL DEFAULT 0,
                paid_at TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_type TEXT NOT NULL CHECK(thread_type IN ('offer', 'proposal')),
                thread_id INTEGER NOT NULL,
                sender_id INTEGER NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (sender_id) REFERENCES users(id));
            CREATE INDEX IF NOT EXISTS idx_messages_thread
                ON messages (thread_type, thread_id, id);
            CREATE TABLE IF NOT EXISTS translations (
                source_text TEXT NOT NULL,
                target_lang TEXT NOT NULL,
                translated_text TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (source_text, target_lang));
            """
        )
        user_cols = {r["name"] for r in c.execute("PRAGMA table_info(users)").fetchall()}
        if "business_id" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN business_id TEXT DEFAULT ''")
        if "is_verified" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN is_verified INTEGER DEFAULT 0")
        if "verification_status" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN verification_status TEXT DEFAULT 'unverified'")
            c.execute("UPDATE users SET verification_status='approved' WHERE role!='Buyer' OR is_verified=1")
        if "rejection_reason" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN rejection_reason TEXT DEFAULT ''")

        lot_cols = {r["name"] for r in c.execute("PRAGMA table_info(lots)").fetchall()}
        if "status" not in lot_cols:
            c.execute("ALTER TABLE lots ADD COLUMN status TEXT DEFAULT 'Open'")
            c.execute("UPDATE lots SET status='Open' WHERE status IS NULL")

        demand_cols = {r["name"] for r in c.execute("PRAGMA table_info(demand)").fetchall()}
        if "status" not in demand_cols:
            c.execute("ALTER TABLE demand ADD COLUMN status TEXT DEFAULT 'Open'")
            c.execute("UPDATE demand SET status='Open' WHERE status IS NULL")

        offer_cols = {r["name"] for r in c.execute("PRAGMA table_info(offers)").fetchall()}
        if "chat_closed" not in offer_cols:
            c.execute("ALTER TABLE offers ADD COLUMN chat_closed INTEGER DEFAULT 0")
        for col, ddl in (
            ("payment_status", "TEXT DEFAULT 'Unpaid'"),
            ("razorpay_order_id", "TEXT DEFAULT ''"),
            ("razorpay_payment_id", "TEXT DEFAULT ''"),
            ("paid_amount", "REAL DEFAULT 0"),
            ("paid_at", "TEXT DEFAULT ''"),
        ):
            if col not in offer_cols:
                c.execute(f"ALTER TABLE offers ADD COLUMN {col} {ddl}")

        prop_cols = {r["name"] for r in c.execute("PRAGMA table_info(proposals)").fetchall()}
        if "chat_closed" not in prop_cols:
            c.execute("ALTER TABLE proposals ADD COLUMN chat_closed INTEGER DEFAULT 0")
        if "lot_id" not in prop_cols:  # which lot the farmer proposes from (old rows stay empty)
            c.execute("ALTER TABLE proposals ADD COLUMN lot_id INTEGER")
        for col, ddl in (
            ("payment_status", "TEXT DEFAULT 'Unpaid'"),
            ("razorpay_order_id", "TEXT DEFAULT ''"),
            ("razorpay_payment_id", "TEXT DEFAULT ''"),
            ("paid_amount", "REAL DEFAULT 0"),
            ("paid_at", "TEXT DEFAULT ''"),
        ):
            if col not in prop_cols:
                c.execute(f"ALTER TABLE proposals ADD COLUMN {col} {ddl}")


# ---- parsing helpers for loose matching ----
def parse_qty_kg(text):
    """Converts strings like '500kg', '500 kg', '5 quintal', '1.5 ton' into kg."""
    s = str(text or "").strip().lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([a-z]*)", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2)
    if unit in ("", "kg", "kgs", "kilogram", "kilograms"):
        return val
    if unit in ("q", "qtl", "quintal", "quintals"):
        return val * 100.0
    if unit in ("t", "ton", "tons", "tonne", "tonnes", "mt"):
        return val * 1000.0
    if unit in ("g", "gm", "gms", "gram", "grams"):
        return val / 1000.0
    return val


def locations_match(loc_a, loc_b):
    """Loose location check: 'Ludhiana, Punjab' matches 'Ludhiana'."""
    a = re.sub(r"\s+", " ", str(loc_a or "").strip().lower())
    b = re.sub(r"\s+", " ", str(loc_b or "").strip().lower())
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    parts_a = {p.strip() for p in re.split(r"[,/-]+", a) if p.strip()}
    parts_b = {p.strip() for p in re.split(r"[,/-]+", b) if p.strip()}
    return bool(parts_a & parts_b)


def quantities_match(qty_a, qty_b):
    """Matches if parsed kg values are within 10% of each other (or equal strings)."""
    ka, kb = parse_qty_kg(qty_a), parse_qty_kg(qty_b)
    if ka is not None and kb is not None and max(ka, kb) > 0:
        return abs(ka - kb) / max(ka, kb) <= 0.10
    return str(qty_a or "").strip().lower() == str(qty_b or "").strip().lower()


# ---- users & admin approvals ----
def phone_exists(phone):
    with conn() as c:
        return c.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone() is not None


def gstin_exists(business_id, exclude_uid=None):
    with conn() as c:
        if exclude_uid is not None:
            row = c.execute(
                "SELECT 1 FROM users WHERE UPPER(business_id)=UPPER(?) "
                "AND verification_status IN ('pending', 'approved') AND id!=?",
                (business_id, exclude_uid),
            ).fetchone()
        else:
            row = c.execute(
                "SELECT 1 FROM users WHERE UPPER(business_id)=UPPER(?) "
                "AND verification_status IN ('pending', 'approved')",
                (business_id,),
            ).fetchone()
        return row is not None


def register_user(name, phone, password, role, business_id="", is_verified=0, verification_status="unverified"):
    with conn() as c:
        cur = c.execute(
            "INSERT INTO users (name, phone, password, role, business_id, is_verified, verification_status) "
            "VALUES (?,?,?,?,?,?,?)",
            (name, phone, generate_password_hash(password), role, business_id, int(is_verified), verification_status),
        )
        return cur.lastrowid


def submit_buyer_gstin(uid, business_id):
    with conn() as c:
        c.execute(
            "UPDATE users SET business_id=?, is_verified=0, verification_status='pending', rejection_reason='' "
            "WHERE id=? AND role='Buyer'",
            (business_id, uid),
        )
    return get_user(uid)


def pending_buyers():
    with conn() as c:
        rows = c.execute(
            "SELECT id, name, phone, business_id, verification_status FROM users "
            "WHERE role='Buyer' AND verification_status='pending' ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]


def approve_buyer(uid):
    with conn() as c:
        ok = c.execute(
            "UPDATE users SET is_verified=1, verification_status='approved', rejection_reason='' "
            "WHERE id=? AND role='Buyer' AND verification_status='pending'",
            (uid,),
        ).rowcount > 0
    return get_user(uid) if ok else None


def reject_buyer(uid, reason):
    with conn() as c:
        ok = c.execute(
            "UPDATE users SET is_verified=0, verification_status='rejected', rejection_reason=? "
            "WHERE id=? AND role='Buyer' AND verification_status='pending'",
            (reason, uid),
        ).rowcount > 0
    return get_user(uid) if ok else None


def check_login(phone, password):
    """Returns user dict or None. Upgrades legacy plain-text passwords to hashes."""
    with conn() as c:
        row = c.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone()
        if not row:
            return None
        stored = row["password"] or ""
        if stored.startswith(("scrypt:", "pbkdf2:")):
            ok = check_password_hash(stored, password)
        else:
            ok = stored == password
            if ok:
                c.execute("UPDATE users SET password=? WHERE id=?", (generate_password_hash(password), row["id"]))
        if not ok:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "phone": row["phone"],
            "role": row["role"],
            "business_id": row["business_id"] or "",
            "is_verified": bool(row["is_verified"]),
            "verification_status": row["verification_status"] or "unverified",
            "rejection_reason": row["rejection_reason"] or "",
        }


def get_user(uid):
    with conn() as c:
        row = c.execute(
            "SELECT id, name, phone, role, business_id, is_verified, verification_status, rejection_reason "
            "FROM users WHERE id=?",
            (uid,),
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["business_id"] = d.get("business_id") or ""
        d["is_verified"] = bool(d.get("is_verified"))
        d["verification_status"] = d.get("verification_status") or "unverified"
        d["rejection_reason"] = d.get("rejection_reason") or ""
        return d


# ---- lots / demand ----
def _create(table, owner_col, uid, d):
    with conn() as c:
        cur = c.execute(
            f"INSERT INTO {table} ({owner_col}, crop, quantity, quality, location, price_per_kg) VALUES (?,?,?,?,?,?)",
            (uid, d["crop"], d["quantity"], d["quality"], d["location"], d["price_per_kg"]),
        )
        return cur.lastrowid


def _mine(table, owner_col, uid):
    with conn() as c:
        rows = c.execute(f"SELECT * FROM {table} WHERE {owner_col}=? ORDER BY id DESC", (uid,)).fetchall()
        return [dict(r) for r in rows]


def _all(table, owner_col):
    with conn() as c:
        rows = c.execute(
            f"SELECT t.*, u.name AS owner_name, u.is_verified AS owner_verified "
            f"FROM {table} t LEFT JOIN users u ON u.id=t.{owner_col} ORDER BY t.id DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_lot(lot_id):
    with conn() as c:
        row = c.execute("SELECT * FROM lots WHERE id=?", (lot_id,)).fetchone()
        return dict(row) if row else None


def get_demand(demand_id):
    with conn() as c:
        row = c.execute("SELECT * FROM demand WHERE id=?", (demand_id,)).fetchone()
        return dict(row) if row else None


def delete_lot(lot_id, uid):
    """Returns 'ok', 'not_found', or 'locked' if an offer was accepted."""
    with conn() as c:
        lot = c.execute("SELECT id, status FROM lots WHERE id=? AND farmer_id=?", (lot_id, uid)).fetchone()
        if not lot:
            return "not_found"
        locked = c.execute(
            "SELECT 1 FROM offers WHERE lot_id=? AND status IN ('Accepted', 'Completed')", (lot_id,)
        ).fetchone()
        if locked or lot["status"] == "Sold":
            return "locked"
        c.execute("DELETE FROM offers WHERE lot_id=?", (lot_id,))
        c.execute("DELETE FROM lots WHERE id=? AND farmer_id=?", (lot_id, uid))
        return "ok"


def delete_demand(demand_id, uid):
    """Returns 'ok', 'not_found', or 'locked' if a proposal was accepted."""
    with conn() as c:
        dem = c.execute("SELECT id, status FROM demand WHERE id=? AND buyer_id=?", (demand_id, uid)).fetchone()
        if not dem:
            return "not_found"
        locked = c.execute(
            "SELECT 1 FROM proposals WHERE demand_id=? AND status IN ('Accepted', 'Completed')", (demand_id,)
        ).fetchone()
        if locked or dem["status"] in ("Fulfilled", "Sold"):
            return "locked"
        c.execute("DELETE FROM proposals WHERE demand_id=?", (demand_id,))
        c.execute("DELETE FROM demand WHERE id=? AND buyer_id=?", (demand_id, uid))
        return "ok"


def create_lot(uid, d): return _create("lots", "farmer_id", uid, d)
def my_lots(uid): return _mine("lots", "farmer_id", uid)
def all_lots(): return _all("lots", "farmer_id")
def create_demand(uid, d): return _create("demand", "buyer_id", uid, d)
def my_demand(uid): return _mine("demand", "buyer_id", uid)
def all_demand(): return _all("demand", "buyer_id")


# ---- offers & transactions ----
def has_open_offer(lot_id, buyer_id):
    with conn() as c:
        return c.execute(
            "SELECT 1 FROM offers WHERE lot_id=? AND buyer_id=? AND status='Offered'",
            (lot_id, buyer_id),
        ).fetchone() is not None


def create_offer(lot_id, buyer_id, offered_price, quantity):
    with conn() as c:
        cur = c.execute(
            "INSERT INTO offers (lot_id, buyer_id, offered_price, quantity, status) VALUES (?,?,?,?,'Offered')",
            (lot_id, buyer_id, offered_price, quantity),
        )
        return cur.lastrowid


def compute_trade_amount(price_per_kg, quantity_str):
    """Returns (qty_kg, total_inr) for an offer or proposal."""
    qty_kg = parse_qty_kg(quantity_str)
    if qty_kg is None or qty_kg <= 0:
        qty_kg = 1.0
    total = round(float(price_per_kg or 0) * qty_kg, 2)
    return round(qty_kg, 2), max(total, 1.0)


def _enrich_trade(item, price_col):
    qty_kg, total_amount = compute_trade_amount(item.get(price_col), item.get("quantity"))
    item["qty_kg"] = qty_kg
    item["total_amount"] = total_amount
    item["payment_status"] = item.get("payment_status") or "Unpaid"
    item["razorpay_order_id"] = item.get("razorpay_order_id") or ""
    item["razorpay_payment_id"] = item.get("razorpay_payment_id") or ""
    item["paid_amount"] = float(item.get("paid_amount") or 0)
    item["paid_at"] = item.get("paid_at") or ""
    return item


def get_offer(offer_id):
    with conn() as c:
        row = c.execute(
            """
            SELECT o.*, l.farmer_id, l.crop, l.location, l.price_per_kg AS asking_price, l.status AS lot_status
            FROM offers o JOIN lots l ON l.id = o.lot_id
            WHERE o.id=?
            """,
            (offer_id,),
        ).fetchone()
        return _enrich_trade(dict(row), "offered_price") if row else None


def offers_for_farmer(farmer_id):
    with conn() as c:
        rows = c.execute(
            """
            SELECT o.*, l.crop, l.location, l.quality, l.price_per_kg AS asking_price,
                   l.status AS lot_status, u.name AS buyer_name, u.phone AS buyer_phone,
                   u.business_id AS buyer_business_id
            FROM offers o
            JOIN lots l ON l.id = o.lot_id
            JOIN users u ON u.id = o.buyer_id
            WHERE l.farmer_id=?
            ORDER BY o.id DESC
            """,
            (farmer_id,),
        ).fetchall()
        out = []
        for r in rows:
            item = _enrich_trade(dict(r), "offered_price")
            if item["status"] not in ("Accepted", "Completed"):
                item["buyer_phone"] = None
            out.append(item)
        return out


def offers_for_buyer(buyer_id):
    with conn() as c:
        rows = c.execute(
            """
            SELECT o.*, l.crop, l.location, l.quality, l.price_per_kg AS asking_price,
                   l.status AS lot_status, u.name AS farmer_name, u.phone AS farmer_phone
            FROM offers o
            JOIN lots l ON l.id = o.lot_id
            JOIN users u ON u.id = l.farmer_id
            WHERE o.buyer_id=?
            ORDER BY o.id DESC
            """,
            (buyer_id,),
        ).fetchall()
        out = []
        for r in rows:
            item = _enrich_trade(dict(r), "offered_price")
            if item["status"] not in ("Accepted", "Completed"):
                item["farmer_phone"] = None
            out.append(item)
        return out


def update_offer_status(offer_id, lot_id, new_status):
    """Updates offer status; if Accepted, marks lot Sold and auto-rejects competing open offers."""
    with conn() as c:
        c.execute(
            "UPDATE offers SET status=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (new_status, offer_id),
        )
        if new_status == "Accepted":
            c.execute("UPDATE lots SET status='Sold' WHERE id=?", (lot_id,))
            c.execute(
                "UPDATE offers SET status='Rejected', updated_at=CURRENT_TIMESTAMP "
                "WHERE lot_id=? AND id!=? AND status='Offered'",
                (lot_id, offer_id),
            )
            c.execute(
                "UPDATE proposals SET status='Rejected', updated_at=CURRENT_TIMESTAMP "
                "WHERE lot_id=? AND status='Proposed'",
                (lot_id,),
            )


# ---- farmer proposals on buyer demands ----
def has_open_proposal(demand_id, farmer_id):
    with conn() as c:
        return c.execute(
            "SELECT 1 FROM proposals WHERE demand_id=? AND farmer_id=? AND status='Proposed'",
            (demand_id, farmer_id),
        ).fetchone() is not None


def open_lots_for_crop(farmer_id, crop):
    """The farmer's unsold lots of this crop (same name, ignoring case and spaces)."""
    with conn() as c:
        rows = c.execute(
            "SELECT * FROM lots WHERE farmer_id=? AND status='Open' AND lower(trim(crop))=lower(trim(?)) ORDER BY id DESC",
            (farmer_id, crop),
        ).fetchall()
        return [dict(r) for r in rows]


def create_proposal(demand_id, farmer_id, buyer_id, proposed_price, quantity, lot_id):
    with conn() as c:
        cur = c.execute(
            "INSERT INTO proposals (demand_id, farmer_id, buyer_id, proposed_price, quantity, lot_id, status) "
            "VALUES (?,?,?,?,?,?,'Proposed')",
            (demand_id, farmer_id, buyer_id, proposed_price, quantity, lot_id),
        )
        return cur.lastrowid


def proposals_for_farmer(farmer_id):
    with conn() as c:
        rows = c.execute(
            """
            SELECT p.*, d.crop, d.location, d.quality, d.price_per_kg AS target_price,
                   COALESCE(d.status, 'Open') AS demand_status,
                   l.quantity AS lot_quantity, l.price_per_kg AS lot_price,
                   u.name AS buyer_name, u.phone AS buyer_phone,
                   u.business_id AS buyer_business_id
            FROM proposals p
            JOIN demand d ON d.id = p.demand_id
            LEFT JOIN lots l ON l.id = p.lot_id
            JOIN users u ON u.id = p.buyer_id
            WHERE p.farmer_id=?
            ORDER BY p.id DESC
            """,
            (farmer_id,),
        ).fetchall()
        out = []
        for r in rows:
            item = _enrich_trade(dict(r), "proposed_price")
            if item["status"] not in ("Accepted", "Completed"):
                item["buyer_phone"] = None
            out.append(item)
        return out


def proposals_for_buyer(buyer_id):
    with conn() as c:
        rows = c.execute(
            """
            SELECT p.*, d.crop, d.location, d.quality, d.price_per_kg AS target_price,
                   COALESCE(d.status, 'Open') AS demand_status,
                   l.quantity AS lot_quantity, l.price_per_kg AS lot_price,
                   u.name AS farmer_name, u.phone AS farmer_phone
            FROM proposals p
            JOIN demand d ON d.id = p.demand_id
            LEFT JOIN lots l ON l.id = p.lot_id
            JOIN users u ON u.id = p.farmer_id
            WHERE p.buyer_id=?
            ORDER BY p.id DESC
            """,
            (buyer_id,),
        ).fetchall()
        out = []
        for r in rows:
            item = _enrich_trade(dict(r), "proposed_price")
            if item["status"] not in ("Accepted", "Completed"):
                item["farmer_phone"] = None
            out.append(item)
        return out


def get_proposal(proposal_id):
    with conn() as c:
        row = c.execute(
            """
            SELECT p.*, d.crop, d.location, d.quality, d.price_per_kg AS target_price,
                   COALESCE(d.status, 'Open') AS demand_status
            FROM proposals p JOIN demand d ON d.id = p.demand_id
            WHERE p.id=?
            """,
            (proposal_id,),
        ).fetchone()
        return _enrich_trade(dict(row), "proposed_price") if row else None


def update_proposal_status(proposal_id, new_status):
    """If Accepted, marks the demand Fulfilled and auto-rejects competing open proposals on that demand.
    If linked to a farmer lot, also marks that lot Sold and rejects competing open offers/proposals on it."""
    with conn() as c:
        c.execute(
            "UPDATE proposals SET status=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (new_status, proposal_id),
        )
        row = c.execute("SELECT demand_id, lot_id FROM proposals WHERE id=?", (proposal_id,)).fetchone()
        if not row:
            return
        demand_id = row["demand_id"]
        lot_id = row["lot_id"]
        if new_status == "Accepted":
            if demand_id:
                c.execute("UPDATE demand SET status='Fulfilled' WHERE id=?", (demand_id,))
                c.execute(
                    "UPDATE proposals SET status='Rejected', updated_at=CURRENT_TIMESTAMP "
                    "WHERE demand_id=? AND id!=? AND status='Proposed'",
                    (demand_id, proposal_id),
                )
            if lot_id:
                c.execute("UPDATE lots SET status='Sold' WHERE id=?", (lot_id,))
                c.execute(
                    "UPDATE proposals SET status='Rejected', updated_at=CURRENT_TIMESTAMP "
                    "WHERE lot_id=? AND id!=? AND status='Proposed'",
                    (lot_id, proposal_id),
                )
                c.execute(
                    "UPDATE offers SET status='Rejected', updated_at=CURRENT_TIMESTAMP "
                    "WHERE lot_id=? AND status='Offered'",
                    (lot_id,),
                )


def save_payment_order(trade_type, trade_id, order_id):
    table = "offers" if trade_type == "offer" else "proposals"
    with conn() as c:
        c.execute(
            f"UPDATE {table} SET razorpay_order_id=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (order_id, trade_id),
        )


def mark_trade_paid(trade_type, trade_id, order_id, payment_id, amount_inr):
    table = "offers" if trade_type == "offer" else "proposals"
    with conn() as c:
        c.execute(
            f"UPDATE {table} SET payment_status='Paid', razorpay_order_id=?, razorpay_payment_id=?, "
            f"paid_amount=?, paid_at=CURRENT_TIMESTAMP, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (order_id, payment_id, round(float(amount_inr), 2), trade_id),
        )


# ---- matching (approved buyers <-> open lots) ----
def matching_demands_for_lot(lot):
    with conn() as c:
        rows = c.execute(
            """
            SELECT d.*, u.name AS buyer_name, u.business_id, u.is_verified
            FROM demand d
            JOIN users u ON u.id = d.buyer_id
            WHERE LOWER(TRIM(d.crop)) = LOWER(TRIM(?))
              AND COALESCE(d.status, 'Open') = 'Open'
              AND u.is_verified = 1
              AND u.verification_status = 'approved'
            """,
            (lot["crop"],),
        ).fetchall()

    matches = []
    for r in rows:
        item = dict(r)
        item.update(matching.score_pair(lot, item))
        item["price_diff"] = abs(item["price_gap"])
        item["is_verified"] = bool(item["is_verified"])
        matches.append(item)

    matches.sort(key=lambda x: (-x["match_score"], -x["price_gap"]))
    return matches


def matching_lots_for_demand(demand):
    with conn() as c:
        rows = c.execute(
            """
            SELECT l.*, u.name AS farmer_name
            FROM lots l
            JOIN users u ON u.id = l.farmer_id
            WHERE LOWER(TRIM(l.crop)) = LOWER(TRIM(?))
              AND COALESCE(l.status, 'Open') = 'Open'
            """,
            (demand["crop"],),
        ).fetchall()

    matches = []
    for r in rows:
        item = dict(r)
        item.update(matching.score_pair(item, demand))
        item["price_diff"] = abs(item["price_gap"])
        matches.append(item)

    matches.sort(key=lambda x: (-x["match_score"], -x["price_gap"]))
    return matches


# ---- trade chat (only for accepted offers / proposals) ----
def get_messages(thread_type, thread_id):
    with conn() as c:
        rows = c.execute(
            """
            SELECT m.id, m.thread_type, m.thread_id, m.sender_id, m.body, m.created_at,
                   u.name AS sender_name, u.role AS sender_role
            FROM messages m
            JOIN users u ON u.id = m.sender_id
            WHERE m.thread_type=? AND m.thread_id=?
            ORDER BY m.id ASC
            """,
            (thread_type, thread_id),
        ).fetchall()
        return [dict(r) for r in rows]


def add_message(thread_type, thread_id, sender_id, body):
    with conn() as c:
        cur = c.execute(
            "INSERT INTO messages (thread_type, thread_id, sender_id, body) VALUES (?,?,?,?)",
            (thread_type, thread_id, sender_id, body),
        )
        mid = cur.lastrowid
        row = c.execute(
            """
            SELECT m.id, m.thread_type, m.thread_id, m.sender_id, m.body, m.created_at,
                   u.name AS sender_name, u.role AS sender_role
            FROM messages m
            JOIN users u ON u.id = m.sender_id
            WHERE m.id=?
            """,
            (mid,),
        ).fetchone()
        return dict(row)


def close_chat_thread(thread_type, thread_id):
    table = "offers" if thread_type == "offer" else "proposals"
    with conn() as c:
        c.execute(f"UPDATE {table} SET chat_closed=1, updated_at=CURRENT_TIMESTAMP WHERE id=?", (thread_id,))


# ---- translation cache (AI / auto language switcher) ----
def get_cached_translations(texts, target_lang):
    if not texts:
        return {}
    placeholders = ",".join("?" for _ in texts)
    with conn() as c:
        rows = c.execute(
            f"SELECT source_text, translated_text FROM translations "
            f"WHERE target_lang=? AND source_text IN ({placeholders})",
            [target_lang, *texts],
        ).fetchall()
        return {r["source_text"]: r["translated_text"] for r in rows}


def save_cached_translations(mapping, target_lang):
    if not mapping:
        return
    with conn() as c:
        c.executemany(
            "INSERT OR REPLACE INTO translations (source_text, target_lang, translated_text) VALUES (?,?,?)",
            [(src, target_lang, dst) for src, dst in mapping.items()],
        )
