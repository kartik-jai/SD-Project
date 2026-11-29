import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, rupee } from "../api.js";
import { useApp } from "../state.jsx";
import RazorpayButton, { enrichTradePayment } from "../components/RazorpayButton.jsx";

export default function Chat() {
  const { user, toast } = useApp();
  const isFarmer = user.role === "Farmer";
  const [searchParams, setSearchParams] = useSearchParams();

  const [threads, setThreads] = useState(null);
  const [activeKey, setActiveKey] = useState(searchParams.get("thread") || "");
  const [messages, setMessages] = useState([]);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [confirmClose, setConfirmClose] = useState(false);
  const [error, setError] = useState("");
  const bottomRef = useRef(null);

  const loadThreads = useCallback(() => {
    setError("");
    Promise.all([api("/offers/mine"), api("/proposals/mine")])
      .then(([offers, proposals]) => {
        const offerThreads = (offers || [])
          .filter((o) => (o.status === "Accepted" || o.status === "Completed") && !o.chat_closed)
          .map((raw) => {
            const o = enrichTradePayment(raw, "offer");
            return {
              key: `offer-${o.id}`,
              type: "offer",
              id: o.id,
              crop: o.crop,
              quantity: o.quantity,
              location: o.location,
              price: o.offered_price,
              totalAmount: o.total_amount,
              paymentStatus: o.payment_status,
              paidAmount: o.paid_amount,
              paymentId: o.razorpay_payment_id,
              status: o.status,
              otherName: isFarmer ? o.buyer_name : o.farmer_name,
              otherRole: isFarmer ? "Buyer" : "Farmer",
              phone: isFarmer ? o.buyer_phone : o.farmer_phone,
            };
          });

        const proposalThreads = (proposals || [])
          .filter((p) => (p.status === "Accepted" || p.status === "Completed") && !p.chat_closed)
          .map((raw) => {
            const p = enrichTradePayment(raw, "proposal");
            return {
              key: `proposal-${p.id}`,
              type: "proposal",
              id: p.id,
              crop: p.crop,
              quantity: p.quantity,
              location: p.location,
              price: p.proposed_price,
              totalAmount: p.total_amount,
              paymentStatus: p.payment_status,
              paidAmount: p.paid_amount,
              paymentId: p.razorpay_payment_id,
              status: p.status,
              otherName: isFarmer ? p.buyer_name : p.farmer_name,
              otherRole: isFarmer ? "Buyer" : "Farmer",
              phone: isFarmer ? p.buyer_phone : p.farmer_phone,
            };
          });

        const all = [...offerThreads, ...proposalThreads];
        setThreads(all);
        setActiveKey((prev) => {
          if (prev && all.some((t) => t.key === prev)) return prev;
          return all[0]?.key || "";
        });
      })
      .catch((e) => setError(e.message));
  }, [isFarmer]);

  useEffect(() => {
    loadThreads();
  }, [loadThreads]);

  const activeThread = threads?.find((t) => t.key === activeKey) || null;
  const isCompleted = activeThread?.status === "Completed";

  const loadMessages = useCallback(() => {
    if (!activeThread) return;
    api(`/chat/${activeThread.type}/${activeThread.id}`)
      .then(setMessages)
      .catch(() => {});
  }, [activeThread]);

  useEffect(() => {
    setMessages([]);
    setConfirmClose(false);
    if (!activeThread) return;
    loadMessages();
    const timer = setInterval(loadMessages, 3000);
    return () => clearInterval(timer);
  }, [activeThread, loadMessages]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, activeKey]);

  function selectThread(key) {
    setActiveKey(key);
    setConfirmClose(false);
    setSearchParams({ thread: key }, { replace: true });
  }

  async function send(e) {
    e.preventDefault();
    const body = text.trim();
    if (!body || !activeThread || isCompleted) return;
    setSending(true);
    try {
      const saved = await api(`/chat/${activeThread.type}/${activeThread.id}`, {
        method: "POST",
        body: { body },
      });
      setMessages((prev) => [...prev, saved]);
      setText("");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setSending(false);
    }
  }

  async function closeThread() {
    if (!activeThread) return;
    try {
      await api(`/chat/${activeThread.type}/${activeThread.id}/close`, { method: "POST" });
      toast("Chat closed.");
      setConfirmClose(false);
      loadThreads();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Messages</h1>
          <p className="lede">Direct chat with your trade partner once an offer or proposal is accepted.</p>
        </div>
      </div>

      {error && (
        <div className="state error">
          <p>{error}</p>
          <button className="btn ghost" onClick={loadThreads}>Try again</button>
        </div>
      )}

      {!error && threads === null && <div className="card skeleton" style={{ height: "420px" }} />}

      {!error && threads?.length === 0 && (
        <div className="state">
          <p>No active trade chats yet. Chat unlocks automatically once an offer or proposal is accepted.</p>
        </div>
      )}

      {!error && threads?.length > 0 && (
        <div
          className="card"
          style={{
            padding: 0,
            overflow: "hidden",
            display: "grid",
            gridTemplateColumns: "280px 1fr",
            height: "68vh",
            minHeight: "460px",
          }}
        >
          {/* Left column: accepted trades list */}
          <aside
            style={{
              borderRight: "1px solid rgba(0,0,0,0.08)",
              overflowY: "auto",
              background: "rgba(0,0,0,0.015)",
            }}
          >
            {threads.map((t) => {
              const selected = t.key === activeKey;
              return (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => selectThread(t.key)}
                  style={{
                    width: "100%",
                    textAlign: "left",
                    padding: "0.9rem 1rem",
                    border: "none",
                    borderBottom: "1px solid rgba(0,0,0,0.06)",
                    background: selected ? "#e9f2ec" : "transparent",
                    cursor: "pointer",
                    display: "block",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: "0.5rem" }}>
                    <strong data-no-translate="true" style={{ fontSize: "0.95rem" }}>{t.otherName}</strong>
                    <span style={{ fontSize: "0.8rem", fontWeight: 600, color: "#1f5132" }}>{rupee(t.price)}/kg</span>
                  </div>
                  <div className="meta" style={{ marginTop: "0.2rem" }}>
                    <span data-no-translate="true">{t.crop} · {t.quantity}</span>
                  </div>
                  <div className="meta" style={{ fontSize: "0.78rem", opacity: 0.75 }}>
                    <span data-no-translate="true">{t.location}</span> · {t.status}
                  </div>
                </button>
              );
            })}
          </aside>

          {/* Right column: active conversation */}
          <section style={{ display: "flex", flexDirection: "column", height: "100%", minHeight: 0 }}>
            {activeThread && (
              <>
                <header
                  style={{
                    padding: "0.9rem 1.25rem",
                    borderBottom: "1px solid rgba(0,0,0,0.08)",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "1rem",
                  }}
                >
                  <div>
                    <strong data-no-translate="true" style={{ fontSize: "1.05rem" }}>{activeThread.otherName}</strong>
                    <span className="meta" style={{ marginLeft: "0.5rem" }}>({activeThread.otherRole})</span>
                    <div className="meta" style={{ marginTop: "0.15rem" }}>
                      <span data-no-translate="true">{activeThread.crop} · {activeThread.quantity} · {rupee(activeThread.price)}/kg · {activeThread.location}</span>
                    </div>
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: "0.35rem" }}>
                    {activeThread.phone && (
                      <div className="meta" style={{ textAlign: "right" }}>
                        <strong>Phone:</strong> <span data-no-translate="true">{activeThread.phone}</span>
                      </div>
                    )}
                    {activeThread.paymentStatus === "Paid" ? (
                      <span
                        style={{
                          fontSize: "0.78rem",
                          fontWeight: 700,
                          color: "#164a2a",
                          background: "#e9f5ee",
                          border: "1px solid #b7dfc5",
                          padding: "0.2rem 0.55rem",
                          borderRadius: "999px",
                        }}
                      >
                        Paid {rupee(activeThread.paidAmount || activeThread.totalAmount)} via Razorpay
                      </span>
                    ) : !isFarmer ? (
                      <RazorpayButton
                        tradeType={activeThread.type}
                        tradeId={activeThread.id}
                        item={activeThread}
                        totalAmount={activeThread.totalAmount}
                        onPaid={() => {
                          loadThreads();
                          loadMessages();
                        }}
                      />
                    ) : (
                      <span className="meta" style={{ fontSize: "0.78rem", color: "#9a5b13", fontWeight: 600 }}>
                        Payment pending ({rupee(activeThread.totalAmount)})
                      </span>
                    )}
                  </div>
                </header>

                <div
                  style={{
                    flex: 1,
                    overflowY: "auto",
                    padding: "1rem 1.25rem",
                    display: "flex",
                    flexDirection: "column",
                    gap: "0.6rem",
                    background: "#fafbfa",
                  }}
                >
                  {messages.length === 0 ? (
                    <p className="meta" style={{ margin: "auto", textAlign: "center" }}>
                      No messages yet. Start the conversation to coordinate pickup and payment.
                    </p>
                  ) : (
                    messages.map((m) => {
                      const mine = m.sender_id === user.id;
                      return (
                        <div
                          key={m.id}
                          style={{
                            alignSelf: mine ? "flex-end" : "flex-start",
                            background: mine ? "#1f5132" : "#ffffff",
                            color: mine ? "#ffffff" : "inherit",
                            padding: "0.55rem 0.85rem",
                            borderRadius: "12px",
                            maxWidth: "72%",
                            border: mine ? "none" : "1px solid rgba(0,0,0,0.08)",
                            boxShadow: "0 1px 2px rgba(0,0,0,0.04)",
                          }}
                        >
                          <div data-no-translate="true" style={{ fontSize: "0.75rem", opacity: 0.75, marginBottom: "0.2rem" }}>
                            {mine ? "You" : m.sender_name}
                          </div>
                          <div data-no-translate="true" style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>{m.body}</div>
                        </div>
                      );
                    })
                  )}
                  <div ref={bottomRef} />
                </div>

                {isCompleted ? (
                  <div
                    style={{
                      padding: "0.85rem 1.25rem",
                      borderTop: "1px solid rgba(0,0,0,0.08)",
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "0.75rem",
                      background: "#f5f5f5",
                      flexWrap: "wrap",
                    }}
                  >
                    <span className="meta" style={{ margin: 0 }}>
                      This trade is marked done. New messages are disabled.
                    </span>
                    {confirmClose ? (
                      <span style={{ display: "inline-flex", gap: "0.4rem", alignItems: "center" }}>
                        <span className="meta">Close this chat?</span>
                        <button className="btn danger" onClick={closeThread}>Yes, close</button>
                        <button className="btn quiet" onClick={() => setConfirmClose(false)}>Cancel</button>
                      </span>
                    ) : (
                      <button className="btn quiet danger-text" onClick={() => setConfirmClose(true)}>
                        Close chat
                      </button>
                    )}
                  </div>
                ) : (
                  <form
                    onSubmit={send}
                    style={{
                      padding: "0.75rem 1rem",
                      borderTop: "1px solid rgba(0,0,0,0.08)",
                      display: "flex",
                      gap: "0.6rem",
                      background: "#ffffff",
                    }}
                  >
                    <input
                      value={text}
                      onChange={(e) => setText(e.target.value)}
                      placeholder={`Message ${activeThread.otherName}…`}
                      maxLength={1000}
                      style={{ flex: 1 }}
                    />
                    <button className="btn primary" disabled={sending || !text.trim()}>
                      {sending ? "Sending…" : "Send"}
                    </button>
                  </form>
                )}
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}