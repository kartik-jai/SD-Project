import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, loadSession, rupee, shortDate } from "../api.js";
import { useApp } from "../state.jsx";
import RazorpayButton, { PaymentBadge, enrichTradePayment } from "../components/RazorpayButton.jsx";

export default function Offers() {
  const { user, signIn, toast, refreshUser } = useApp();
  const isFarmer = user.role === "Farmer";
  const [offers, setOffers] = useState(null);
  const [proposals, setProposals] = useState(null);
  const [confirmDoneId, setConfirmDoneId] = useState(null);
  const [error, setError] = useState("");
  const [gstin, setGstin] = useState("");
  const [verifying, setVerifying] = useState(false);

  const load = useCallback(() => {
    setError("");
    Promise.all([api("/offers/mine"), api("/proposals/mine")])
      .then(([off, prop]) => {
        setOffers((off || []).map((o) => enrichTradePayment(o, "offer")));
        setProposals((prop || []).map((p) => enrichTradePayment(p, "proposal")));
      })
      .catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    refreshUser?.();
    load();
  }, [load, refreshUser]);

  async function setOfferStatus(id, status) {
    try {
      await api(`/offers/${id}/status`, { method: "PATCH", body: { status } });
      toast(status === "Completed" ? "Trade marked done. Chat is now closed." : `Offer marked as ${status}.`);
      setConfirmDoneId(null);
      load();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  async function setProposalStatus(id, status) {
    try {
      await api(`/proposals/${id}/status`, { method: "PATCH", body: { status } });
      toast(status === "Completed" ? "Trade marked done. Chat is now closed." : `Offer marked as ${status}.`);
      setConfirmDoneId(null);
      load();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  async function verifyAccount(e) {
    e.preventDefault();
    setVerifying(true);
    try {
      const updatedUser = await api("/verify-buyer", { method: "POST", body: { business_id: gstin } });
      const sess = loadSession();
      signIn({ token: sess?.token, user: updatedUser });
      toast("GSTIN submitted for approval.");
      setGstin("");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setVerifying(false);
    }
  }

  const lotOffersSection = (
    <>
      {error && <div className="state error"><p>{error}</p><button className="btn ghost" onClick={load}>Try again</button></div>}
      {!error && offers === null && <div className="grid">{[0, 1].map((i) => <div key={i} className="card skeleton" />)}</div>}
      {offers?.length === 0 && <div className="state"><p>No lot offers yet.</p></div>}

      <div className="grid">
        {offers?.map((o) => {
          const contactPhone = isFarmer ? o.buyer_phone : o.farmer_phone;
          const chatUnlocked = (o.status === "Accepted" || o.status === "Completed") && !o.chat_closed;
          const doneKey = `offer-${o.id}`;
          return (
            <article key={o.id} className="card listing">
              <div className="listing-head">
                <div>
                  <h2>{o.crop}</h2>
                  <p className="meta">{o.quantity} · <span data-no-translate="true">{o.location}</span> · Grade {o.quality}</p>
                </div>
                <div className="price">
                  <span>Offer (Ask {rupee(o.asking_price)})</span>
                  <strong>{rupee(o.offered_price)}<small>/kg</small></strong>
                </div>
              </div>

              <p className="meta" style={{ marginTop: "0.5rem" }}>
                <strong>Status:</strong> {o.status} · {isFarmer ? "Buyer" : "Farmer"}: <span data-no-translate="true">{isFarmer ? o.buyer_name : o.farmer_name}</span> · {shortDate(o.created_at)}
              </p>

              {contactPhone ? (
                <p className="meta" style={{ marginTop: "0.25rem" }}>
                  <strong>Contact unlocked:</strong> {contactPhone}
                </p>
              ) : (
                <p className="meta" style={{ marginTop: "0.25rem", opacity: 0.75 }}>
                  Phone number and chat unlock once accepted.
                </p>
              )}

              <PaymentBadge item={o} tradeType="offer" isFarmer={isFarmer} />

              <footer style={{ marginTop: "0.75rem", gap: "0.5rem", flexWrap: "wrap" }}>
                {isFarmer && o.status === "Offered" && (
                  <>
                    <button className="btn primary" onClick={() => setOfferStatus(o.id, "Accepted")}>Accept</button>
                    <button className="btn quiet danger-text" onClick={() => setOfferStatus(o.id, "Rejected")}>Reject</button>
                  </>
                )}

                {!isFarmer && (o.status === "Accepted" || o.status === "Completed") && o.payment_status !== "Paid" && (
                  <RazorpayButton
                    tradeType="offer"
                    tradeId={o.id}
                    item={o}
                    totalAmount={o.total_amount}
                    onPaid={load}
                  />
                )}

                {o.status === "Accepted" && (
                  confirmDoneId === doneKey ? (
                    <span className="confirm" style={{ display: "inline-flex", gap: "0.4rem", alignItems: "center" }}>
                      <span className="meta">Mark done &amp; close chat?</span>
                      <button className="btn primary" onClick={() => setOfferStatus(o.id, "Completed")}>Yes, mark done</button>
                      <button className="btn quiet" onClick={() => setConfirmDoneId(null)}>Cancel</button>
                    </span>
                  ) : (
                    <button className="btn primary" onClick={() => setConfirmDoneId(doneKey)}>Mark Completed</button>
                  )
                )}

                {chatUnlocked && (
                  <Link to={`/app/chat?thread=offer-${o.id}`} className="btn ghost">
                    {o.status === "Completed" ? "View closed chat →" : "Open chat →"}
                  </Link>
                )}
              </footer>
            </article>
          );
        })}
      </div>
    </>
  );

  const demandOffersSection = (
    <>
      {!error && proposals === null && <div className="grid">{[0, 1].map((i) => <div key={i} className="card skeleton" />)}</div>}
      {proposals?.length === 0 && <div className="state"><p>No demand offers yet.</p></div>}

      <div className="grid">
        {proposals?.map((p) => {
          const contactPhone = isFarmer ? p.buyer_phone : p.farmer_phone;
          const chatUnlocked = (p.status === "Accepted" || p.status === "Completed") && !p.chat_closed;
          const doneKey = `proposal-${p.id}`;
          return (
            <article key={p.id} className="card listing">
              <div className="listing-head">
                <div>
                  <h2>{p.crop}</h2>
                  <p className="meta">{p.quantity} · <span data-no-translate="true">{p.location}</span> · Grade {p.quality}</p>
                </div>
                <div className="price">
                  <span>Offer (Demand {rupee(p.target_price)})</span>
                  <strong>{rupee(p.proposed_price)}<small>/kg</small></strong>
                </div>
              </div>

              {p.lot_id && p.lot_quantity && (
                <p className="meta" style={{ marginTop: "0.5rem" }}>
                  {isFarmer ? "Linked lot" : "From farmer's lot"}: {p.lot_quantity} · asks {rupee(p.lot_price)}/kg
                </p>
              )}

              <p className="meta" style={{ marginTop: "0.5rem" }}>
                <strong>Status:</strong> {p.status === "Proposed" ? "Offered" : p.status} · {isFarmer ? "Buyer" : "Farmer"}: <span data-no-translate="true">{isFarmer ? p.buyer_name : p.farmer_name}</span> · {shortDate(p.created_at)}
              </p>

              {contactPhone ? (
                <p className="meta" style={{ marginTop: "0.25rem" }}>
                  <strong>Contact unlocked:</strong> {contactPhone}
                </p>
              ) : (
                <p className="meta" style={{ marginTop: "0.25rem", opacity: 0.75 }}>
                  Phone number and chat unlock once accepted.
                </p>
              )}

              <PaymentBadge item={p} tradeType="proposal" isFarmer={isFarmer} />

              <footer style={{ marginTop: "0.75rem", gap: "0.5rem", flexWrap: "wrap" }}>
                {!isFarmer && p.status === "Proposed" && (
                  <>
                    <button className="btn primary" onClick={() => setProposalStatus(p.id, "Accepted")}>Accept</button>
                    <button className="btn quiet danger-text" onClick={() => setProposalStatus(p.id, "Rejected")}>Reject</button>
                  </>
                )}

                {!isFarmer && (p.status === "Accepted" || p.status === "Completed") && p.payment_status !== "Paid" && (
                  <RazorpayButton
                    tradeType="proposal"
                    tradeId={p.id}
                    item={p}
                    totalAmount={p.total_amount}
                    onPaid={load}
                  />
                )}

                {p.status === "Accepted" && (
                  confirmDoneId === doneKey ? (
                    <span className="confirm" style={{ display: "inline-flex", gap: "0.4rem", alignItems: "center" }}>
                      <span className="meta">Mark done &amp; close chat?</span>
                      <button className="btn primary" onClick={() => setProposalStatus(p.id, "Completed")}>Yes, mark done</button>
                      <button className="btn quiet" onClick={() => setConfirmDoneId(null)}>Cancel</button>
                    </span>
                  ) : (
                    <button className="btn primary" onClick={() => setConfirmDoneId(doneKey)}>Mark Completed</button>
                  )
                )}

                {chatUnlocked && (
                  <Link to={`/app/chat?thread=proposal-${p.id}`} className="btn ghost">
                    {p.status === "Completed" ? "View closed chat →" : "Open chat →"}
                  </Link>
                )}
              </footer>
            </article>
          );
        })}
      </div>
    </>
  );

  return (
    <div className="page">
      {!isFarmer && user.verification_status === "pending" && (
        <div className="card" style={{ marginBottom: "1.25rem" }}>
          <strong>Verification pending:</strong> Your GSTIN (<code>{user.business_id}</code>) is waiting for admin approval. You can make or accept offers once approved.
        </div>
      )}

      {!isFarmer && (user.verification_status === "unverified" || user.verification_status === "rejected" || !user.verification_status) && (
        <form className="card" onSubmit={verifyAccount} style={{ marginBottom: "1.25rem", display: "flex", gap: "0.75rem", alignItems: "flex-end", flexWrap: "wrap" }}>
          {user.verification_status === "rejected" && (
            <p className="form-error" style={{ width: "100%", margin: 0 }}>
              Previous GSTIN rejected: {user.rejection_reason}. Submit a valid GSTIN to reapply.
            </p>
          )}
          <label className="field" style={{ flex: "1 1 240px", margin: 0 }}>
            Submit GSTIN for Admin Approval
            <input value={gstin} onChange={(e) => setGstin(e.target.value)} placeholder="e.g. 22AAAAA0000A1ZC" maxLength={15} required />
          </label>
          <button className="btn primary" disabled={verifying}>{verifying ? "Submitting…" : "Submit for approval"}</button>
        </form>
      )}

      {isFarmer ? (
        <>
          <div className="page-head">
            <div>
              <h1>Incoming buyer offers (on your lots)</h1>
              <p className="lede">
                Accept a buyer's offer on your lot to lock the lot, reveal contact details, and unlock Messages &amp; payment.
              </p>
            </div>
          </div>
          {lotOffersSection}

          <div className="page-head" style={{ marginTop: "2.25rem" }}>
            <div>
              <h2>My offers on buyer demands</h2>
              <p className="lede">
                Price offers you sent on buyer demand listings. Contact details, Messages, and payment unlock once the buyer accepts.
              </p>
            </div>
          </div>
          {demandOffersSection}
        </>
      ) : (
        <>
          <div className="page-head">
            <div>
              <h1>Incoming farmer offers (on your demands)</h1>
              <p className="lede">
                Farmers who offered a price on your demand listings. Accept an offer to lock the demand, unlock Messages, and pay via Razorpay.
              </p>
            </div>
          </div>
          {demandOffersSection}

          <div className="page-head" style={{ marginTop: "2.25rem" }}>
            <div>
              <h2>My offers on farmer lots</h2>
              <p className="lede">
                Offers you sent on farmer lots. Contact details, Messages, and payment unlock once the farmer accepts.
              </p>
            </div>
          </div>
          {lotOffersSection}
        </>
      )}
    </div>
  );
}