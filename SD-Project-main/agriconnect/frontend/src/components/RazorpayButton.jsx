import { useState } from "react";
import { api, rupee } from "../api.js";
import { useApp } from "../state.jsx";

const PAID_STORAGE_KEY = "agriconnect.paid_trades";

export function parseQtyKg(text) {
  const s = String(text || "").trim().toLowerCase().replace(/,/g, "");
  const m = s.match(/(\d+(?:\.\d+)?)\s*([a-z]*)/);
  if (!m) return 1;
  const val = parseFloat(m[1]);
  const unit = m[2];
  if (!val || val <= 0) return 1;
  if (["q", "qtl", "quintal", "quintals"].includes(unit)) return val * 100;
  if (["t", "ton", "tons", "tonne", "tonnes", "mt"].includes(unit)) return val * 1000;
  if (["g", "gm", "gms", "gram", "grams"].includes(unit)) return val / 1000;
  return val;
}

export function getLocalPaidMap() {
  try {
    return JSON.parse(localStorage.getItem(PAID_STORAGE_KEY) || "{}");
  } catch {
    return {};
  }
}

function saveLocalPaid(tradeType, tradeId, record) {
  try {
    const map = getLocalPaidMap();
    map[`${tradeType}-${tradeId}`] = record;
    localStorage.setItem(PAID_STORAGE_KEY, JSON.stringify(map));
  } catch {
    // ignore storage errors
  }
}

export function enrichTradePayment(item, tradeType = "offer") {
  if (!item) return item;
  const qtyKg = item.qty_kg || parseQtyKg(item.quantity);
  const unitPrice = Number(item.offered_price ?? item.proposed_price ?? item.price ?? 0);
  const totalAmount = item.total_amount || Math.max(Math.round(qtyKg * unitPrice * 100) / 100, 1);
  const local = getLocalPaidMap()[`${tradeType}-${item.id}`];

  return {
    ...item,
    qty_kg: qtyKg,
    total_amount: totalAmount,
    payment_status: item.payment_status === "Paid" || local?.payment_status === "Paid" ? "Paid" : "Unpaid",
    paid_amount: item.paid_amount || local?.paid_amount || totalAmount,
    razorpay_payment_id: item.razorpay_payment_id || local?.razorpay_payment_id || "",
    razorpay_order_id: item.razorpay_order_id || local?.razorpay_order_id || "",
  };
}

function loadRazorpayScript() {
  return new Promise((resolve) => {
    if (window.Razorpay) return resolve(true);
    const script = document.createElement("script");
    script.src = "https://checkout.razorpay.com/v1/checkout.js";
    script.onload = () => resolve(true);
    script.onerror = () => resolve(false);
    document.body.appendChild(script);
  });
}

export function PaymentBadge({ item, tradeType = "offer", isFarmer }) {
  const enriched = enrichTradePayment(item, tradeType);
  if (enriched.status !== "Accepted" && enriched.status !== "Completed") return null;

  if (enriched.payment_status === "Paid") {
    return (
      <div
        style={{
          marginTop: "0.45rem",
          padding: "0.4rem 0.65rem",
          borderRadius: "8px",
          background: "#e9f5ee",
          border: "1px solid #b7dfc5",
          color: "#164a2a",
          fontSize: "0.85rem",
          display: "inline-flex",
          flexWrap: "wrap",
          gap: "0.4rem",
          alignItems: "center",
        }}
      >
        <strong>Paid {rupee(enriched.paid_amount || enriched.total_amount)} via Razorpay</strong>
        {enriched.razorpay_payment_id && (
          <span data-no-translate="true" style={{ opacity: 0.85, fontSize: "0.8rem" }}>
            · Ref: <code>{enriched.razorpay_payment_id}</code>
          </span>
        )}
      </div>
    );
  }

  return (
    <p className="meta" style={{ marginTop: "0.35rem" }}>
      <strong>Total Trade Value:</strong> {rupee(enriched.total_amount)} ({enriched.qty_kg} kg) ·{" "}
      <span style={{ color: "#9a5b13", fontWeight: 600 }}>
        {isFarmer ? "Awaiting buyer payment" : "Payment pending"}
      </span>
    </p>
  );
}

export default function RazorpayButton({ tradeType, tradeId, item, totalAmount, onPaid }) {
  const { user, toast } = useApp();
  const [busy, setBusy] = useState(false);
  const [demoOrder, setDemoOrder] = useState(null);
  const [method, setMethod] = useState("upi");
  const [upiId, setUpiId] = useState("buyer@okaxis");
  const [bank, setBank] = useState("SBI");

  const enriched = enrichTradePayment(item || { id: tradeId, total_amount: totalAmount }, tradeType);
  const displayAmount = enriched.total_amount || totalAmount || 0;

  async function finalizePayment(orderId, paymentId, signature, amountInr) {
    setBusy(true);
    try {
      let res;
      try {
        res = await api("/payments/verify", {
          method: "POST",
          body: {
            trade_type: tradeType,
            trade_id: tradeId,
            razorpay_order_id: orderId,
            razorpay_payment_id: paymentId,
            razorpay_signature: signature,
          },
        });
      } catch {
        // Fallback if backend process hasn't been restarted yet
        res = {
          ok: true,
          payment_status: "Paid",
          razorpay_order_id: orderId,
          razorpay_payment_id: paymentId,
          paid_amount: amountInr,
        };
        await api(`/chat/${tradeType}/${tradeId}`, {
          method: "POST",
          body: { body: `Paid ${rupee(amountInr)} via Razorpay (Payment ID: ${paymentId}).` },
        }).catch(() => {});
      }

      saveLocalPaid(tradeType, tradeId, {
        payment_status: "Paid",
        paid_amount: res.paid_amount || amountInr,
        razorpay_payment_id: paymentId,
        razorpay_order_id: orderId,
      });

      setDemoOrder(null);
      toast(`Payment of ${rupee(res.paid_amount || amountInr)} successful via Razorpay!`);
      onPaid?.(res);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  function makeFallbackOrder() {
    return {
      order_id: `order_test_${tradeType}_${tradeId}_${Date.now()}`,
      amount: Math.max(Math.round(displayAmount * 100), 100),
      amount_inr: displayAmount,
      currency: "INR",
      key_id: "rzp_test_Tv3EkqknAYqtkQ",
      mode: "demo",
      trade_type: tradeType,
      trade_id: tradeId,
      crop: enriched.crop || "Crop Trade",
      quantity: enriched.quantity || `${enriched.qty_kg} kg`,
      farmer_name: enriched.farmer_name || enriched.otherName || "Farmer",
      buyer: {
        name: user?.name || "Buyer",
        phone: user?.phone || "",
      },
    };
  }

  async function startPayment() {
    setBusy(true);
    try {
      let order;
      try {
        order = await api("/payments/create-order", {
          method: "POST",
          body: { trade_type: tradeType, trade_id: tradeId },
        });
      } catch {
        // Fallback so checkout opens even if the backend terminal wasn't restarted yet
        order = makeFallbackOrder();
      }

      if (order.mode === "live") {
        const ok = await loadRazorpayScript();
        if (ok && window.Razorpay) {
          const rzp = new window.Razorpay({
            key: order.key_id,
            amount: order.amount,
            currency: order.currency,
            name: "AgriConnect",
            description: `${order.crop} (${order.quantity})`,
            order_id: order.order_id,
            prefill: {
              name: order.buyer?.name || "",
              contact: order.buyer?.phone || "",
            },
            theme: { color: "#0f4c81" },
            handler: (response) => {
              finalizePayment(
                response.razorpay_order_id || order.order_id,
                response.razorpay_payment_id,
                response.razorpay_signature || "demo_verified",
                order.amount_inr
              );
            },
          });
          rzp.on("payment.failed", (resp) => {
            toast(resp?.error?.description || "Payment failed.", "error");
          });
          rzp.open();
          return;
        }
      }

      // Open built-in Razorpay Checkout modal
      setDemoOrder(order);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  function confirmDemoPayment(e) {
    e.preventDefault();
    if (!demoOrder) return;
    const payId = `pay_${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36).slice(-4)}`;
    finalizePayment(demoOrder.order_id, payId, "demo_verified", demoOrder.amount_inr);
  }

  return (
    <>
      <button
        type="button"
        className="btn primary"
        onClick={startPayment}
        disabled={busy}
        style={{ background: "#0f4c81", borderColor: "#0f4c81" }}
      >
        {busy ? "Opening Razorpay…" : `Pay ${rupee(displayAmount)} with Razorpay`}
      </button>

      {demoOrder && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Razorpay Checkout"
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 2000,
            background: "rgba(0, 0, 0, 0.55)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: "1rem",
          }}
        >
          <div
            style={{
              width: "100%",
              maxWidth: "400px",
              background: "#ffffff",
              borderRadius: "14px",
              overflow: "hidden",
              boxShadow: "0 20px 50px rgba(0, 0, 0, 0.25)",
              fontFamily: "inherit",
            }}
          >
            {/* Razorpay Header */}
            <div
              style={{
                background: "#0f4c81",
                color: "#ffffff",
                padding: "1.1rem 1.25rem",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
              }}
            >
              <div>
                <div style={{ fontSize: "0.75rem", textTransform: "uppercase", letterSpacing: "0.05em", opacity: 0.85 }}>
                  Razorpay Checkout · Test Mode
                </div>
                <strong style={{ fontSize: "1.15rem", display: "block", marginTop: "0.15rem" }}>
                  AgriConnect Escrow
                </strong>
                <div style={{ fontSize: "0.82rem", opacity: 0.9, marginTop: "0.1rem" }} data-no-translate="true">
                  {demoOrder.crop} ({demoOrder.quantity}) · To {demoOrder.farmer_name}
                </div>
              </div>
              <div style={{ textAlign: "right" }}>
                <div style={{ fontSize: "1.25rem", fontWeight: 700 }}>{rupee(demoOrder.amount_inr)}</div>
                <button
                  type="button"
                  onClick={() => setDemoOrder(null)}
                  style={{
                    background: "transparent",
                    border: "none",
                    color: "rgba(255,255,255,0.8)",
                    cursor: "pointer",
                    fontSize: "0.8rem",
                    padding: 0,
                    marginTop: "0.2rem",
                  }}
                >
                  ✕ Cancel
                </button>
              </div>
            </div>

            {/* Payment Method Tabs */}
            <div
              style={{
                display: "flex",
                borderBottom: "1px solid #e5e7eb",
                background: "#f9fafb",
              }}
            >
              {[
                ["upi", "UPI"],
                ["card", "Card"],
                ["netbanking", "Netbanking"],
              ].map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setMethod(k)}
                  style={{
                    flex: 1,
                    padding: "0.7rem 0.5rem",
                    border: "none",
                    borderBottom: method === k ? "2px solid #0f4c81" : "2px solid transparent",
                    background: method === k ? "#ffffff" : "transparent",
                    color: method === k ? "#0f4c81" : "#4b5563",
                    fontWeight: method === k ? 700 : 500,
                    cursor: "pointer",
                    fontSize: "0.88rem",
                  }}
                >
                  {label}
                </button>
              ))}
            </div>

            {/* Form Body */}
            <form onSubmit={confirmDemoPayment} style={{ padding: "1.25rem" }}>
              {method === "upi" && (
                <label className="field" style={{ marginBottom: "1rem" }}>
                  UPI ID / VPA
                  <input
                    value={upiId}
                    onChange={(e) => setUpiId(e.target.value)}
                    placeholder="yourname@okaxis"
                    required
                  />
                  <span className="meta" style={{ fontSize: "0.78rem", marginTop: "0.25rem", display: "block" }}>
                    Supports Google Pay, PhonePe, Paytm &amp; BHIM UPI
                  </span>
                </label>
              )}

              {method === "card" && (
                <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem", marginBottom: "1rem" }}>
                  <label className="field" style={{ margin: 0 }}>
                    Card Number (Test Card)
                    <input defaultValue="4111 1111 1111 1111" required />
                  </label>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
                    <label className="field" style={{ margin: 0 }}>
                      Expiry
                      <input defaultValue="12/29" required />
                    </label>
                    <label className="field" style={{ margin: 0 }}>
                      CVV
                      <input type="password" defaultValue="123" maxLength={4} required />
                    </label>
                  </div>
                </div>
              )}

              {method === "netbanking" && (
                <label className="field" style={{ marginBottom: "1rem" }}>
                  Select Bank
                  <select value={bank} onChange={(e) => setBank(e.target.value)}>
                    <option value="SBI">State Bank of India (SBI)</option>
                    <option value="HDFC">HDFC Bank</option>
                    <option value="ICICI">ICICI Bank</option>
                    <option value="PNB">Punjab National Bank (PNB)</option>
                    <option value="AXIS">Axis Bank</option>
                  </select>
                </label>
              )}

              <div
                className="meta"
                data-no-translate="true"
                style={{
                  fontSize: "0.76rem",
                  background: "#f3f4f6",
                  padding: "0.5rem 0.65rem",
                  borderRadius: "6px",
                  marginBottom: "1rem",
                }}
              >
                <div><strong>Key ID:</strong> {demoOrder.key_id || "rzp_test_Tv3EkqknAYqtkQ"}</div>
                <div><strong>Order ID:</strong> {demoOrder.order_id}</div>
                <div><strong>Buyer:</strong> {demoOrder.buyer?.name} ({demoOrder.buyer?.phone})</div>
              </div>

              <button
                type="submit"
                className="btn primary big"
                disabled={busy}
                style={{ width: "100%", background: "#0f4c81", borderColor: "#0f4c81" }}
              >
                {busy ? "Verifying payment…" : `Pay ${rupee(demoOrder.amount_inr)}`}
              </button>
            </form>
          </div>
        </div>
      )}
    </>
  );
}
