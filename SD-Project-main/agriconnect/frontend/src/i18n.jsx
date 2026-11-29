import { createContext, useContext, useEffect, useRef, useState } from "react";
import { api } from "./api.js";

const STORAGE_LANG = "agriconnect_lang";
const STORAGE_CACHE_PREFIX = "agriconnect_i18n_v1_";
const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "CODE", "PRE", "SVG", "TEXTAREA", "INPUT"]);
const SKIP_EXACT = new Set(["AgriConnect", "EN", "हिन्दी", "ਪੰਜਾਬੀ", "English", "₹", "/kg", "→", "·", "…"]);

export const LANGUAGES = [
  { code: "en", label: "EN", name: "English" },
  { code: "hi", label: "हिन्दी", name: "Hindi" },
  { code: "pa", label: "ਪੰਜਾਬੀ", name: "Punjabi" },
];

const LangContext = createContext({
  lang: "en",
  setLang: () => {},
  translating: false,
});

function loadCache(lang) {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_CACHE_PREFIX + lang) || "{}");
  } catch {
    return {};
  }
}

function saveCache(lang, obj) {
  try {
    localStorage.setItem(STORAGE_CACHE_PREFIX + lang, JSON.stringify(obj));
  } catch {
    // ignore storage quota errors
  }
}

function shouldSkipText(trimmed) {
  if (!trimmed || trimmed.length < 2) return true;
  if (SKIP_EXACT.has(trimmed)) return true;
  // Skip pure numbers, currency amounts, phone numbers, punctuation, or GSTINs
  if (/^[\d\s₹.,:/\-+%()•→Δ|]+$/.test(trimmed)) return true;
  if (/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test(trimmed)) return true;
  return false;
}

function isInsideSkippedElement(node) {
  let el = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
  while (el) {
    if (SKIP_TAGS.has(el.tagName)) return true;
    if (el.getAttribute && el.getAttribute("data-no-translate") === "true") return true;
    el = el.parentElement;
  }
  return false;
}

export function LanguageProvider({ children }) {
  const [lang, setLangState] = useState(() => {
    const saved = localStorage.getItem(STORAGE_LANG);
    return LANGUAGES.some((l) => l.code === saved) ? saved : "en";
  });
  const [translating, setTranslating] = useState(false);

  const origTextMap = useRef(new WeakMap());
  const lastWrittenMap = useRef(new WeakMap());
  const cacheRef = useRef({ hi: loadCache("hi"), pa: loadCache("pa") });
  const inflightRef = useRef(new Set());
  const timerRef = useRef(null);

  function setLang(next) {
    if (!LANGUAGES.some((l) => l.code === next)) return;
    localStorage.setItem(STORAGE_LANG, next);
    setLangState(next);
  }

  useEffect(() => {
    document.documentElement.lang = lang;

    function collectNodes(root = document.body) {
      const textNodes = [];
      const placeholders = [];
      if (!root) return { textNodes, placeholders };

      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
      let n;
      while ((n = walker.nextNode())) {
        if (isInsideSkippedElement(n)) continue;
        const val = n.nodeValue || "";
        if (!val.trim()) continue;
        if (!origTextMap.current.has(n)) {
          origTextMap.current.set(n, val);
        }
        textNodes.push(n);
      }

      root.querySelectorAll("input[placeholder], textarea[placeholder]").forEach((el) => {
        if (el.closest('[data-no-translate="true"]')) return;
        if (!el.dataset.origPlaceholder) {
          el.dataset.origPlaceholder = el.getAttribute("placeholder") || "";
        }
        if (el.dataset.origPlaceholder) placeholders.push(el);
      });

      return { textNodes, placeholders };
    }

    function applyTranslations(targetLang) {
      const { textNodes, placeholders } = collectNodes(document.body);

      if (targetLang === "en") {
        textNodes.forEach((n) => {
          const orig = origTextMap.current.get(n);
          if (orig != null && n.nodeValue !== orig) {
            lastWrittenMap.current.set(n, orig);
            n.nodeValue = orig;
          }
        });
        placeholders.forEach((el) => {
          if (el.dataset.origPlaceholder && el.placeholder !== el.dataset.origPlaceholder) {
            el.placeholder = el.dataset.origPlaceholder;
          }
        });
        return;
      }

      const dict = cacheRef.current[targetLang] || {};
      const missing = new Set();

      textNodes.forEach((n) => {
        const orig = origTextMap.current.get(n) ?? n.nodeValue ?? "";
        const trimmed = orig.trim();
        if (shouldSkipText(trimmed)) return;
        const translated = dict[trimmed];
        if (translated) {
          const lead = orig.match(/^\s*/)[0];
          const trail = orig.match(/\s*$/)[0];
          const nextVal = `${lead}${translated}${trail}`;
          if (n.nodeValue !== nextVal) {
            lastWrittenMap.current.set(n, nextVal);
            n.nodeValue = nextVal;
          }
        } else if (!inflightRef.current.has(`${targetLang}:${trimmed}`)) {
          missing.add(trimmed);
        }
      });

      placeholders.forEach((el) => {
        const orig = el.dataset.origPlaceholder || "";
        const trimmed = orig.trim();
        if (shouldSkipText(trimmed)) return;
        const translated = dict[trimmed];
        if (translated) {
          if (el.placeholder !== translated) el.placeholder = translated;
        } else if (!inflightRef.current.has(`${targetLang}:${trimmed}`)) {
          missing.add(trimmed);
        }
      });

      if (missing.size > 0) {
        const batch = Array.from(missing).slice(0, 100);
        batch.forEach((s) => inflightRef.current.add(`${targetLang}:${s}`));
        setTranslating(true);
        api("/translate-batch", {
          method: "POST",
          body: { target: targetLang, texts: batch },
        })
          .then((res) => {
            const incoming = res?.translations || {};
            cacheRef.current[targetLang] = { ...(cacheRef.current[targetLang] || {}), ...incoming };
            saveCache(targetLang, cacheRef.current[targetLang]);
            applyTranslations(targetLang);
          })
          .catch(() => {})
          .finally(() => {
            batch.forEach((s) => inflightRef.current.delete(`${targetLang}:${s}`));
            setTranslating(false);
          });
      }
    }

    function schedule() {
      clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => applyTranslations(lang), 80);
    }

    applyTranslations(lang);

    const observer = new MutationObserver((mutations) => {
      let dirty = false;
      for (const m of mutations) {
        if (m.type === "characterData") {
          const node = m.target;
          if (lastWrittenMap.current.get(node) === node.nodeValue) continue;
          if (!isInsideSkippedElement(node)) {
            origTextMap.current.set(node, node.nodeValue || "");
            dirty = true;
          }
        } else if (m.type === "childList" && m.addedNodes.length > 0) {
          dirty = true;
        }
      }
      if (dirty && lang !== "en") schedule();
    });

    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
    });

    return () => {
      clearTimeout(timerRef.current);
      observer.disconnect();
    };
  }, [lang]);

  return (
    <LangContext.Provider value={{ lang, setLang, translating }}>
      {children}
    </LangContext.Provider>
  );
}

export function useLanguage() {
  return useContext(LangContext);
}

export function LanguageSwitcher({ floating = false, dark = false }) {
  const { lang, setLang, translating } = useLanguage();

  const containerStyle = floating
    ? {
        position: "fixed",
        top: "1rem",
        right: "1rem",
        zIndex: 1000,
        display: "inline-flex",
        alignItems: "center",
        gap: "0.25rem",
        padding: "0.25rem",
        borderRadius: "999px",
        background: "#ffffff",
        border: "1px solid rgba(0,0,0,0.12)",
        boxShadow: "0 4px 12px rgba(0,0,0,0.08)",
      }
    : {
        display: "flex",
        flexDirection: "row",
        alignItems: "center",
        gap: "0.25rem",
        padding: "0.25rem",
        borderRadius: "8px",
        background: dark ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.05)",
        marginBottom: "0.75rem",
      };

  return (
    <div className="lang-switch" data-no-translate="true" style={containerStyle} aria-label="Select language">
      {LANGUAGES.map((l) => {
        const active = lang === l.code;
        return (
          <button
            key={l.code}
            type="button"
            onClick={() => setLang(l.code)}
            title={l.name}
            style={{
              flex: floating ? "none" : 1,
              border: "none",
              cursor: "pointer",
              padding: "0.3rem 0.55rem",
              borderRadius: floating ? "999px" : "6px",
              fontSize: "0.8rem",
              fontWeight: active ? 700 : 500,
              background: active ? "#f2c94c" : "transparent",
              color: active ? "#12261a" : dark ? "rgba(255,255,255,0.85)" : "#1f2937",
              transition: "background 0.15s ease",
            }}
          >
            {l.label}
          </button>
        );
      })}
      {translating && (
        <span
          style={{
            fontSize: "0.7rem",
            padding: "0 0.35rem",
            color: dark ? "rgba(255,255,255,0.7)" : "#4b5563",
          }}
        >
          …
        </span>
      )}
    </div>
  );
}
