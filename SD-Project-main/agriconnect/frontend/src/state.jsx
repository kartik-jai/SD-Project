import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, loadSession, saveSession, setExpiredHandler } from "./api.js";

const Ctx = createContext(null);

export function AppProvider({ children }) {
  const [session, setSession] = useState(loadSession);
  const [prices, setPrices] = useState([]);
  const [note, setNote] = useState(null);
  const timer = useRef(null);

  const toast = useCallback((text, kind = "ok") => {
    clearTimeout(timer.current);
    setNote({ text, kind });
    timer.current = setTimeout(() => setNote(null), 3500);
  }, []);

  const signIn = useCallback((s) => {
    saveSession(s);
    setSession(s);
  }, []);

  const signOut = useCallback(() => {
    saveSession(null);
    setSession(null);
  }, []);

  const refreshUser = useCallback(async () => {
    const cur = loadSession();
    if (!cur?.token) return;
    try {
      const freshUser = await api("/me");
      const next = { token: cur.token, user: freshUser };
      saveSession(next);
      setSession(next);
    } catch {
      /* 401 is handled by setExpiredHandler */
    }
  }, []);

  useEffect(() => {
    setExpiredHandler(() => {
      signOut();
      toast("Your session expired. Log in again.", "error");
    });
  }, [signOut, toast]);

  useEffect(() => {
    api("/prices").then(setPrices).catch(() => {});
    refreshUser();
  }, [refreshUser]);

  return (
    <Ctx.Provider
      value={{
        user: session?.user || null,
        prices,
        signIn,
        signOut,
        toast,
        refreshUser,
      }}
    >
      {children}
      {note && (
        <div className="toasts">
          <div className={`toast ${note.kind}`} role="status">
            {note.text}
          </div>
        </div>
      )}
    </Ctx.Provider>
  );
}

export const useApp = () => useContext(Ctx);