import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { CheckCircle2 } from "lucide-react";
import { api, setUnauthorizedHandler } from "./api.js";
import { Dock, TopBar } from "./components/Shell.jsx";
import Home from "./pages/Home.jsx";
import Login from "./pages/Login.jsx";
import Record from "./pages/Record.jsx";
import RecordingsPage from "./pages/Recordings.jsx";
import RecordingView from "./pages/RecordingView.jsx";
import SearchPage from "./pages/Search.jsx";
import Settings from "./pages/Settings.jsx";
import StatsPage from "./pages/Stats.jsx";

const AppCtx = createContext(null);
export const useApp = () => useContext(AppCtx);

export default function App() {
  const [user, setUser] = useState(undefined); // undefined — tekshirilmoqda
  const [recordings, setRecordings] = useState(null);
  const [stats, setStats] = useState(null);
  const [toast, setToast] = useState(null);
  const toastTimer = useRef();
  const location = useLocation();

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null));
    api("/api/auth/me/").then(setUser, () => setUser(null));
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [list, st] = await Promise.all([api("/api/recordings/"), api("/api/stats/")]);
      setRecordings(list);
      setStats(st);
    } catch {
      /* tarmoq xatosi — keyingi so'rovda qayta urinamiz */
    }
  }, []);

  useEffect(() => {
    if (user) refresh();
    else {
      setRecordings(null);
      setStats(null);
    }
  }, [user, refresh]);

  // Qayta ishlanayotgan yozuv bo'lsa tez-tez, bo'lmasa kamdan-kam yangilaymiz (bildirishnomalar uchun)
  const busy = recordings?.some((r) => r.status === "pending" || r.status === "processing");
  useEffect(() => {
    if (!user) return;
    const t = setInterval(refresh, busy ? 4000 : 30000);
    return () => clearInterval(t);
  }, [user, busy, refresh]);

  const notify = useCallback((message) => {
    clearTimeout(toastTimer.current);
    setToast(message);
    toastTimer.current = setTimeout(() => setToast(null), 3200);
  }, []);

  const ctx = useMemo(
    () => ({ user, setUser, recordings, stats, refresh, notify }),
    [user, recordings, stats, refresh, notify]
  );

  if (user === undefined) {
    return (
      <div style={{ minHeight: "100vh", display: "grid", placeItems: "center" }}>
        <span className="spinner" />
      </div>
    );
  }
  if (user === null) return <Login onLogin={setUser} />;

  const fullscreen = location.pathname === "/record" || location.pathname === "/record/";

  return (
    <AppCtx.Provider value={ctx}>
      {fullscreen ? (
        <Routes>
          <Route path="/record" element={<Record />} />
        </Routes>
      ) : (
        <div className="shell">
          <TopBar />
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/recordings" element={<RecordingsPage />} />
            <Route path="/stats" element={<StatsPage />} />
            <Route path="/r/:id" element={<RecordingView />} />
            <Route path="/search" element={<SearchPage />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
          <Dock />
        </div>
      )}
      {toast && (
        <div className="toast" role="status">
          <CheckCircle2 size={18} color="#8fd3b0" />
          {toast}
        </div>
      )}
    </AppCtx.Provider>
  );
}
