import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, referenceFor, rupee, shortDate } from "../api.js";
import { useApp } from "../state.jsx";
import { ROLE } from "../roles.js";
import RangeBar from "../components/RangeBar.jsx";

const PART_NAME = { crop: "Crop", location: "Location", grade: "Grade", quantity: "Quantity", price: "Price" };

/** Why a pair scored what it did: each part with the points it earned. */
function MatchWhy({ parts }) {
  return (
    <span className="why">
      {parts.map((p) => (
        <span key={p.key} className={`chip ${p.ok ? "ok" : p.points > 0 ? "part" : "no"}`} title={`${p.points} of ${p.max} points`}>
          {PART_NAME[p.key]} {p.points}/{p.max}
        </span>
      ))}
    </span>
  );
}

function Card({ item, mine, user, t, prices, onRemove, toast, myLots }) {
  const [confirm, setConfirm] = useState(false);
  const [offerOpen, setOfferOpen] = useState(false);
  const [offerPrice, setOfferPrice] = useState(String(item.price_per_kg || ""));
  const [offerQty, setOfferQty] = useState(item.quantity || "");
  const [busy, setBusy] = useState(false);
  const [matchesData, setMatchesData] = useState(null);
  const [loadingMatches, setLoadingMatches] = useState(false);

  // Inline offer/proposal state for matched items
  const [proposeId, setProposeId] = useState(null);
  const [propPrice, setPropPrice] = useState("");
  const [propQty, setPropQty] = useState("");
  const [propBusy, setPropBusy] = useState(false);

  // Farmer looking at a buyer demand: offer a price directly (with optional link to an open lot of the same crop)
  const [dpOpen, setDpOpen] = useState(false);
  const [dpLot, setDpLot] = useState("");
  const [dpPrice, setDpPrice] = useState(String(item.price_per_kg || ""));
  const [dpQty, setDpQty] = useState(item.quantity || "");
  const [dpBusy, setDpBusy] = useState(false);
  const sameCrop = (a, b) => String(a || "").trim().toLowerCase() === String(b || "").trim().toLowerCase();
  const lotsHere = (myLots || []).filter((l) => sameCrop(l.crop, item.crop));

  const word = mine ? t.priceWord : t.otherPriceWord;
  const isClosed = item.status === "Sold" || item.status === "Fulfilled";
  const canOffer = !mine && user.role === "Buyer" && !isClosed;
  const canPropose = !mine && user.role === "Farmer" && !isClosed;

  function openDemandPropose() {
    const first = lotsHere[0];
    setDpLot(first ? String(first.id) : "");
    setDpPrice(String(item.price_per_kg || first?.price_per_kg || ""));
    setDpQty(item.quantity || first?.quantity || "");
    setDpOpen(true);
  }

  function pickLot(id) {
    setDpLot(id);
    const l = lotsHere.find((x) => String(x.id) === id);
    if (l) {
      setDpPrice(String(l.price_per_kg || item.price_per_kg || ""));
      setDpQty(l.quantity || item.quantity || "");
    } else {
      setDpPrice(String(item.price_per_kg || ""));
      setDpQty(item.quantity || "");
    }
  }

  async function submitDemandProposal(e) {
    e.preventDefault();
    setDpBusy(true);
    try {
      await api("/proposals", {
        method: "POST",
        body: {
          demand_id: item.id,
          lot_id: dpLot || null,
          proposed_price: dpPrice,
          quantity: dpQty,
        },
      });
      toast("Offer sent to buyer!");
      setDpOpen(false);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setDpBusy(false);
    }
  }

  async function submitOffer(e) {
    e.preventDefault();
    setBusy(true);
    try {
      await api("/offers", {
        method: "POST",
        body: { lot_id: item.id, offered_price: offerPrice, quantity: offerQty },
      });
      toast("Offer sent to farmer!");
      setOfferOpen(false);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  function openPropose(m) {
    setProposeId(m.id);
    setPropPrice(String(m.price_per_kg || item.price_per_kg || ""));
    setPropQty(m.quantity || item.quantity || "");
  }

  async function submitMatchAction(e, matchId) {
    e.preventDefault();
    setPropBusy(true);
    try {
      if (user.role === "Farmer") {
        await api("/proposals", {
          method: "POST",
          body: { demand_id: matchId, lot_id: item.id, proposed_price: propPrice, quantity: propQty },
        });
        toast("Offer sent to buyer!");
      } else {
        await api("/offers", {
          method: "POST",
          body: { lot_id: matchId, offered_price: propPrice, quantity: propQty },
        });
        toast("Offer sent to farmer!");
      }
      setProposeId(null);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setPropBusy(false);
    }
  }

  async function toggleMatches() {
    if (matchesData) {
      setMatchesData(null);
      setProposeId(null);
      return;
    }
    setLoadingMatches(true);
    try {
      const endpoint = user.role === "Farmer" ? `/lots/${item.id}/matches` : `/demand/${item.id}/matches`;
      const res = await api(endpoint);
      setMatchesData(res);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setLoadingMatches(false);
    }
  }

  return (
    <article className="card listing">
      <div className="listing-head">
        <div>
          <h2>
            {item.crop} {isClosed && <small style={{ fontSize: "0.7em", opacity: 0.7 }}>({item.status})</small>}
          </h2>
          <p className="meta">{item.quantity} · <span data-no-translate="true">{item.location}</span></p>
        </div>
        <div className="price">
          <span>{word}</span>
          <strong>{rupee(item.price_per_kg)}<small>/kg</small></strong>
        </div>
      </div>

      <RangeBar price={item.price_per_kg} mandi={referenceFor(item.crop, prices)} />

      {offerOpen && (
        <form onSubmit={submitOffer} style={{ marginTop: "0.75rem", display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          <input type="number" step="0.5" placeholder="Offer ₹/kg" value={offerPrice} onChange={(e) => setOfferPrice(e.target.value)} required style={{ width: "110px" }} />
          <input placeholder="Quantity" value={offerQty} onChange={(e) => setOfferQty(e.target.value)} required style={{ width: "110px" }} />
          <button className="btn primary" disabled={busy}>{busy ? "Sending…" : "Send"}</button>
          <button type="button" className="btn quiet" onClick={() => setOfferOpen(false)}>Cancel</button>
        </form>
      )}

      {dpOpen && (
        <form onSubmit={submitDemandProposal} style={{ marginTop: "0.75rem", display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          {lotsHere.length > 0 && (
            <select value={dpLot} onChange={(e) => pickLot(e.target.value)} aria-label="Your lot">
              <option value="">Direct offer (no linked lot)</option>
              {lotsHere.map((l) => <option key={l.id} value={l.id}>Lot: {l.quantity} · {l.location} · Grade {l.quality}</option>)}
            </select>
          )}
          <input type="number" step="0.5" placeholder="Offer ₹/kg" value={dpPrice} onChange={(e) => setDpPrice(e.target.value)} required style={{ width: "110px" }} />
          <input placeholder="Quantity" value={dpQty} onChange={(e) => setDpQty(e.target.value)} required style={{ width: "110px" }} />
          <button className="btn primary" disabled={dpBusy}>{dpBusy ? "Sending…" : "Send"}</button>
          <button type="button" className="btn quiet" onClick={() => setDpOpen(false)}>Cancel</button>
        </form>
      )}

      {matchesData && (
        <div style={{ marginTop: "0.75rem", paddingTop: "0.75rem", borderTop: "1px solid rgba(0,0,0,0.08)", fontSize: "0.9em" }}>
          <p className="meta" style={{ marginBottom: "0.4rem" }}>
            <strong>{matchesData.matches.length} {user.role === "Farmer" ? "verified buyer" : "open lot"} {matchesData.matches.length === 1 ? "match" : "matches"}, best first</strong>
            {matchesData.time_to_match_hours != null && ` · Time-to-Match: ${matchesData.time_to_match_hours}h`}
          </p>
          {matchesData.matches.length === 0 ? (
            <p className="meta">
              {user.role === "Farmer"
                ? "No matches yet. Check that crop spelling matches and the buyer is Admin-approved."
                : "No open lots match this crop yet."}
            </p>
          ) : (
            matchesData.matches.map((m) => (
              <div key={m.id} className="meta match" style={{ marginBottom: "0.7rem" }}>
                <div>
                  <span className={`score s-${m.match_label.toLowerCase()}`}>{m.match_score}<small>/100</small></span>{" "}
                  <strong data-no-translate="true">{m.buyer_name || m.farmer_name}</strong>
                  {" · "}<span className="label">{m.match_label} match</span>
                  <div>
                    {m.quantity}, <span data-no-translate="true">{m.location}</span>, Grade {m.quality} ·{" "}
                    <strong>{rupee(m.price_per_kg)}/kg</strong>
                    {" "}({m.price_gap === 0 ? "same as your price" : `${rupee(Math.abs(m.price_gap))} ${(m.price_gap > 0) === (user.role === "Farmer") ? "above" : "below"} your price`})
                  </div>
                  <MatchWhy parts={m.match_parts} />
                  {!isClosed && (user.role === "Farmer" || user.is_verified) && (
                    <button
                      type="button"
                      className="btn ghost"
                      style={{ marginLeft: "0.5rem", padding: "0.15rem 0.5rem", fontSize: "0.85em" }}
                      onClick={() => (proposeId === m.id ? setProposeId(null) : openPropose(m))}
                    >
                      {proposeId === m.id ? "Close" : "Offer price"}
                    </button>
                  )}
                </div>
                {proposeId === m.id && (
                  <form
                    onSubmit={(e) => submitMatchAction(e, m.id)}
                    style={{ marginTop: "0.4rem", display: "flex", gap: "0.4rem", flexWrap: "wrap" }}
                  >
                    <input
                      type="number"
                      step="0.5"
                      placeholder="Offer ₹/kg"
                      value={propPrice}
                      onChange={(e) => setPropPrice(e.target.value)}
                      required
                      style={{ width: "105px" }}
                    />
                    <input
                      placeholder="Quantity"
                      value={propQty}
                      onChange={(e) => setPropQty(e.target.value)}
                      required
                      style={{ width: "105px" }}
                    />
                    <button className="btn primary" disabled={propBusy}>{propBusy ? "Sending…" : "Send"}</button>
                  </form>
                )}
              </div>
            ))
          )}
        </div>
      )}

      <footer>
        <span className={`grade g${item.quality}`}>Grade {item.quality}</span>
        <span className="by">{mine ? `Posted ${shortDate(item.created_at)}` : <>{t.ownerWord}: <span data-no-translate="true">{item.owner_name || "Unknown"}</span> · {shortDate(item.created_at)}</>}</span>

        {canOffer && (
          user.is_verified ? (
            <button className="btn primary" onClick={() => setOfferOpen((v) => !v)}>Make offer</button>
          ) : (
            <Link to="/app/offers" className="btn ghost">Verify to offer</Link>
          )
        )}

        {canPropose && (
          <button className="btn primary" onClick={() => (dpOpen ? setDpOpen(false) : openDemandPropose())}>
            Make offer
          </button>
        )}

        {mine && (
          <button className="btn ghost" onClick={toggleMatches} disabled={loadingMatches}>
            {loadingMatches ? "…" : matchesData ? "Hide matches" : "Matches"}
          </button>
        )}

        {mine && !isClosed && (confirm ? (
          <span className="confirm">
            <button className="btn danger" onClick={onRemove}>Yes, {t.remove.toLowerCase()}</button>
            <button className="btn quiet" onClick={() => setConfirm(false)}>Keep</button>
          </span>
        ) : (
          <button className="btn quiet danger-text" onClick={() => setConfirm(true)}>{t.remove}</button>
        ))}
      </footer>
    </article>
  );
}

export default function Listings({ scope }) {
  const { user, prices, toast, refreshUser } = useApp();
  const t = ROLE[user.role];
  const mine = scope === "mine";
  const path = mine ? `/${t.mine}/mine` : `/${t.other}/all`;
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [myLots, setMyLots] = useState(null); // farmer's own open lots, used for "Propose price" on buyer demand

  useEffect(() => {
    if (user.role === "Farmer" && !mine) {
      api("/lots/mine").then((ls) => setMyLots(ls.filter((l) => l.status !== "Sold"))).catch(() => setMyLots(null));
    }
  }, [user.role, mine]);

  const load = useCallback(() => {
    setItems(null);
    setError("");
    api(path).then(setItems).catch((e) => setError(e.message));
  }, [path]);

  useEffect(() => {
    refreshUser?.();
    load();
  }, [load, refreshUser]);

  async function remove(id) {
    try {
      await api(`/${t.mine}/${id}`, { method: "DELETE" });
      setItems((xs) => xs.filter((x) => x.id !== id));
      toast(t.removed);
    } catch (e) {
      toast(e.message, "error");
    }
  }

  const shown = items?.filter((i) => `${i.crop} ${i.location}`.toLowerCase().includes(q.toLowerCase()));

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>{mine ? t.mineTitle : t.browseTitle}</h1>
          {!mine && <p className="lede">{t.browseHint}</p>}
        </div>
        {items?.length > 0 && (
          <input className="search" type="search" placeholder="Search crop or location" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search crop or location" />
        )}
      </div>
      {error && (
        <div className="state error"><p>{error}</p><button className="btn ghost" onClick={load}>Try again</button></div>
      )}
      {!error && items === null && <div className="grid">{[0, 1, 2].map((i) => <div key={i} className="card skeleton" />)}</div>}
      {items?.length === 0 && (
        <div className="state">
          <p>{mine ? t.mineEmpty : t.browseEmpty}</p>
          {mine && <Link to="/app/post" className="btn primary">{t.postTitle}</Link>}
        </div>
      )}
      {items?.length > 0 && shown.length === 0 && <div className="state"><p>Nothing matches "{q}". Try another crop or place.</p></div>}
      <div className="grid">
        {shown?.map((i) => <Card key={i.id} item={i} mine={mine} user={user} t={t} prices={prices} onRemove={() => remove(i.id)} toast={toast} myLots={myLots} />)}
      </div>
    </div>
  );
}