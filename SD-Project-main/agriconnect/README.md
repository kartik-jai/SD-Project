# AgriConnect

React frontend + Flask API + SQLite. Farmers post lots, buyers post demand, and every listing shows its price against real mandi rates.
Deployed site  - https://agriconnect-backend-z727.onrender.com

## Features
- Farmer lots and buyer demand, with a price bar against the mandi average
- **Price suggester**: a fair price range for the crop and grade, from current mandi rates (rule-based, explained on screen)
- **Smart matching**: each buyer or lot gets a 0-100 score (crop 30, location 20, grade 15, quantity 20, price 15) with the reasons shown, best first
- Buyer GSTIN check (format + checksum) and admin approval before a buyer can make offers or accept proposals
- Offers, farmer proposals, and trade chat that unlocks after acceptance. A farmer can only propose from one of their own open lots of the same crop; accepting a proposal sells that lot
- English / Hindi / Punjabi (machine translated, cached in the database)
- Mandi prices from `backend/prices.csv`, refreshed from data.gov.in in the background when a key is set

## Run it (two terminals)

**1. Backend**
```
cd backend
pip install -r requirements.txt
python app.py
```
Runs on http://127.0.0.1:5000. It creates `table.db` on first run.

**2. Frontend**
```
cd frontend
npm install
npm run dev
```
Open http://localhost:5173. The dev server forwards `/api` to the backend.

## Create an admin
```
cd backend
python3 admin.py
```
Admins cannot register on the website. They approve buyers under "Buyer approvals".

## Settings (environment variables, all optional)
| Variable | What it does |
|---|---|
| `AGRICONNECT_SECRET` | Signs log-in tokens. **Set your own** before sharing the app. |
| `GEMINI_API_KEY` | Better translations. Without it the app falls back to a free Google endpoint. |
| `DATA_GOV_API_KEY` | Turns on the automatic mandi price refresh (every 5 days). |
| `MANDI_STATE` | State to fetch prices for (default Punjab). |
| `MANDI_AUTO_SYNC` | `0` to switch the refresh off. |
| `RAZORPAY_KEY_ID` | Razorpay API Key ID (`rzp_test_...` or `rzp_live_...`). Without it, uses built-in Razorpay Test Checkout modal. |
| `RAZORPAY_KEY_SECRET` | Razorpay API Key Secret for order creation & HMAC-SHA256 payment verification. |

## Tests
```
cd backend
python3 test_admin_approval.py
python3 test_features.py
```

## Safety limits
- Log-in: 8 wrong tries per phone number in 5 minutes, then a 5-minute wait
- Translation endpoint: 40 requests per minute per address. Chat messages, names, places and phone numbers are never sent for translation
- Price rows under ₹0.5/kg (Agmarknet placeholders such as 0.01) are ignored

## Folders
- `backend/app.py` API routes and auth. `backend/db.py` SQLite queries.
- `backend/matching.py` match scoring. `backend/advisor.py` price suggester.
- `frontend/src/pages` screens. `frontend/src/roles.js` farmer/buyer wording. `frontend/src/styles.css` the design.
