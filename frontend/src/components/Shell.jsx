import { useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { AlertCircle, BarChart3, Bell, CheckCheck, FileCheck2, History, Loader2, LogOut, Search, Settings, ShieldCheck } from "lucide-react";
import { useApp } from "../App.jsx";
import { api, fmtRelative, initials } from "../api.js";
import { LangSwitch, useI18n } from "../i18n.jsx";
import { Brand } from "./ui.jsx";

const SEEN_KEY = "aip.notifSeen";

function useOutside(ref, onOut) {
  useEffect(() => {
    const h = (e) => ref.current && !ref.current.contains(e.target) && onOut();
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [ref, onOut]);
}

export function TopBar() {
  const { user, setUser, recordings } = useApp();
  const { lang, t } = useI18n();
  const [open, setOpen] = useState(null);
  const [seen, setSeen] = useState(() => Number(localStorage.getItem(SEEN_KEY) || 0));
  const wrap = useRef();
  const navigate = useNavigate();
  const location = useLocation();
  useOutside(wrap, () => setOpen(null));
  useEffect(() => setOpen(null), [location.pathname]);

  const items = useMemo(() => {
    if (!recordings) return [];
    const weekAgo = Date.now() - 7 * 86400e3;
    return recordings
      .filter((r) => new Date(r.updated_at).getTime() > weekAgo && r.status !== "pending")
      .sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at))
      .slice(0, 8);
  }, [recordings]);
  const unread = items.filter((r) => r.status !== "processing" && new Date(r.updated_at).getTime() > seen).length;

  const markSeen = () => {
    const now = Date.now();
    localStorage.setItem(SEEN_KEY, String(now));
    setSeen(now);
  };

  const logout = async () => {
    try {
      await api("/api/auth/logout/", { method: "POST" });
    } finally {
      setUser(null);
      navigate("/");
    }
  };

  return (
    <header className="topbar" ref={wrap}>
      <Link to="/" aria-label={t("nav.home")}>
        <Brand />
      </Link>
      <div className="spacer" />
      <LangSwitch />
      <div className="popover-wrap">
        <button className="icon-btn" aria-label={t("topbar.notifications")} onClick={() => setOpen(open === "notif" ? null : "notif")}>
          <Bell size={19} strokeWidth={1.8} />
          {unread > 0 && <i className="dot" />}
        </button>
        {open === "notif" && (
          <div className="popover">
            <div className="popover-head">
              {t("topbar.notifications")}
              {unread > 0 && (
                <button className="btn btn-ghost btn-xs" onClick={markSeen}>
                  <CheckCheck size={15} /> {t("topbar.markRead")}
                </button>
              )}
            </div>
            {items.length === 0 ? (
              <p className="muted small" style={{ padding: "6px 12px 14px" }}>
                {t("topbar.notifEmpty")}
              </p>
            ) : (
              items.map((r) => {
                const isUnread = r.status !== "processing" && new Date(r.updated_at).getTime() > seen;
                return (
                  <div
                    key={r.id}
                    className={`notif ${isUnread ? "unread" : ""}`}
                    onClick={() => {
                      markSeen();
                      navigate(`/r/${r.id}`);
                    }}
                  >
                    <span className={`notif-ic ${r.status}`}>
                      {r.status === "done" ? <FileCheck2 size={17} /> : r.status === "error" ? <AlertCircle size={17} /> : <Loader2 size={17} className="spin" />}
                    </span>
                    <div style={{ minWidth: 0 }}>
                      <b>
                        {r.status === "done"
                          ? t("topbar.notifDone")
                          : r.status === "error"
                            ? t("topbar.notifError")
                            : t("topbar.notifProc", { pct: r.progress })}
                      </b>
                      <span>
                        {r.title} · {fmtRelative(r.updated_at, lang)}
                      </span>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        )}
      </div>
      <div className="popover-wrap">
        <button className="avatar" aria-label={t("topbar.profileMenu")} onClick={() => setOpen(open === "menu" ? null : "menu")}>
          {initials(user.full_name)}
        </button>
        {open === "menu" && (
          <div className="popover menu">
            <div style={{ padding: "10px 12px 8px" }}>
              <b style={{ display: "block", fontSize: 14.5 }}>{user.full_name}</b>
              <span className="muted xs">@{user.username}</span>
            </div>
            <div className="sep" />
            <Link to="/stats">
              <BarChart3 size={17} /> {t("topbar.statsLink")}
            </Link>
            <Link to="/settings">
              <Settings size={17} /> {t("nav.settings")}
            </Link>
            {user.is_staff && (
              <a href="/admin/" target="_blank" rel="noreferrer">
                <ShieldCheck size={17} /> {t("topbar.adminPanel")}
              </a>
            )}
            <div className="sep" />
            <button onClick={logout} className="btn-danger">
              <LogOut size={17} /> {t("topbar.logout")}
            </button>
          </div>
        )}
      </div>
    </header>
  );
}

export function Dock() {
  const { t } = useI18n();
  const items = [
    { to: "/record", label: t("nav.record"), rec: true },
    { to: "/recordings", label: t("nav.recordings"), icon: History },
    { to: "/stats", label: t("nav.stats"), icon: BarChart3 },
    { to: "/search", label: t("nav.search"), icon: Search },
    { to: "/settings", label: t("nav.settings"), icon: Settings },
  ];
  return (
    <nav className="dock" aria-label={t("nav.menu")}>
      {items.map(({ to, label, icon: Icon, rec }) => (
        <NavLink key={to} to={to} className={({ isActive }) => `${rec ? "rec-link" : ""} ${isActive ? "active" : ""}`} aria-label={label}>
          {rec ? <span className="rec-core" /> : <Icon size={21} strokeWidth={1.8} />}
          <span className="tip">{label}</span>
        </NavLink>
      ))}
    </nav>
  );
}
