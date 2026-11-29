import { useEffect, useState } from "react";
import { api, rupee } from "../api.js";

/** Fair price range for the crop and grade being typed, from today's mandi rates. */
export default function PriceSuggestion({ crop, grade, role, onUse }) {
  const [s, setS] = useState(null);
  const name = crop.trim();

  useEffect(() => {
    if (name.length < 3) {
      setS(null);
      return;
    }
    let live = true;
    const timer = setTimeout(() => {
      api(`/price-suggestion?crop=${encodeURIComponent(name)}&grade=${grade}`)
        .then((r) => live && setS(r))
        .catch(() => live && setS(null));
    }, 350);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [name, grade]);

  if (!s) return null;
  if (!s.available) {
    return <p className="suggest none">No mandi rate for this crop yet, so there is no suggested price.</p>;
  }
  const verb = role === "Farmer" ? "Suggested price" : "Fair price to offer";
  return (
    <div className="suggest" aria-live="polite">
      <div className="suggest-main">
        <div>
          <span className="suggest-label">{verb} for Grade {s.grade}</span>
          <strong>{rupee(s.low)}–{rupee(s.high)}<small>/kg</small></strong>
        </div>
        <button type="button" className="btn ghost" onClick={() => onUse(s.mid)}>Use {rupee(s.mid)}</button>
      </div>
      <p className="suggest-why">
        Based on {s.markets} mandi {s.markets === 1 ? "rate" : "rates"} (middle price {rupee(s.mandi_modal)}/kg
        {s.as_of ? `, ${s.as_of}` : ""}). Grade {s.grade} is {s.grade_factor === 1 ? "the base price" : `${s.grade_factor > 1 ? "+" : ""}${Math.round((s.grade_factor - 1) * 100)}% on it`}.
        {s.confidence === "low" && " Only a few rates, so treat this as a rough guide."}
      </p>
    </div>
  );
}
