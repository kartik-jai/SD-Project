import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../state.jsx";

export default function AdminApprovals() {
  const { toast } = useApp();
  const [buyers, setBuyers] = useState(null);
  const [reasons, setReasons] = useState({});
  const [error, setError] = useState("");

  const load = useCallback(() => {
    setError("");
    api("/admin/pending-buyers").then(setBuyers).catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  async function approve(id) {
    try {
      await api(`/admin/buyers/${id}/approve`, { method: "POST" });
      toast("Buyer approved.");
      load();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  async function reject(id) {
    const reason = (reasons[id] || "").trim();
    if (!reason) return toast("Enter a short rejection reason first.", "error");
    try {
      await api(`/admin/buyers/${id}/reject`, { method: "POST", body: { reason } });
      toast("Buyer rejected.");
      load();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Buyer approvals</h1>
          <p className="lede">Verify each buyer's GSTIN on the official GST portal before approving.</p>
        </div>
      </div>

      {error && <div className="state error"><p>{error}</p><button className="btn ghost" onClick={load}>Try again</button></div>}
      {!error && buyers === null && <div className="grid">{[0, 1].map((i) => <div key={i} className="card skeleton" />)}</div>}
      {buyers?.length === 0 && <div className="state"><p>No pending buyer approvals.</p></div>}

      <div className="grid">
        {buyers?.map((b) => (
          <article key={b.id} className="card listing">
            <div className="listing-head">
              <div>
                <h2>{b.name}</h2>
                <p className="meta">Phone: {b.phone}</p>
              </div>
              <div className="price">
                <span>Submitted GSTIN</span>
                <strong>{b.business_id}</strong>
              </div>
            </div>
            <p className="meta" style={{ marginTop: "0.5rem" }}>
              <a href="https://services.gst.gov.in/services/searchtp" target="_blank" rel="noreferrer">
                Verify on GST Portal ↗
              </a>
            </p>
            <div style={{ marginTop: "0.75rem", display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <input
                placeholder="Reason if rejecting..."
                value={reasons[b.id] || ""}
                onChange={(e) => setReasons({ ...reasons, [b.id]: e.target.value })}
                style={{ flex: "1 1 180px" }}
              />
              <button className="btn primary" onClick={() => approve(b.id)}>Approve</button>
              <button className="btn quiet danger-text" onClick={() => reject(b.id)}>Reject</button>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}