import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Check, Fingerprint, KeyRound, LogOut, SlidersHorizontal, Trash2, UserRound } from "lucide-react";
import { useApp } from "../App.jsx";
import { api, fmtDate, getLangLabels, getPrefs, setPrefs } from "../api.js";
import { Switch } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";

function Saved({ show }) {
  const { t } = useI18n();
  return show ? (
    <span className="saved-tag">
      <Check size={15} /> {t("common.saved")}
    </span>
  ) : null;
}

export default function Settings() {
  const { user, setUser, notify } = useApp();
  const { t } = useI18n();
  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>{t("settings.title")}</h1>
          <p>{t("settings.sub")}</p>
        </div>
      </div>
      <div className="settings-grid">
        <Profile user={user} setUser={setUser} />
        <Password notify={notify} />
        <Voices notify={notify} />
        <Defaults />
        <Session user={user} setUser={setUser} />
      </div>
    </main>
  );
}

function Profile({ user, setUser }) {
  const { t } = useI18n();
  const [first, setFirst] = useState(user.first_name || "");
  const [last, setLast] = useState(user.last_name || "");
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState("");
  const save = async (e) => {
    e.preventDefault();
    setErr("");
    try {
      setUser(await api("/api/auth/me/", { method: "PATCH", body: { first_name: first.trim(), last_name: last.trim() } }));
      setSaved(true);
      setTimeout(() => setSaved(false), 2500);
    } catch (ex) {
      setErr(ex.message);
    }
  };
  return (
    <form className="card card-pad" onSubmit={save}>
      <div className="card-title">
        <UserRound size={17} /> {t("settings.profile")}
      </div>
      <p className="muted small" style={{ marginBottom: 16 }}>
        {t("settings.profileDesc")}
      </p>
      <div className="grid-2">
        <label className="field">
          <span>{t("settings.firstName")}</span>
          <input className="input" value={first} onChange={(e) => setFirst(e.target.value)} />
        </label>
        <label className="field">
          <span>{t("settings.lastName")}</span>
          <input className="input" value={last} onChange={(e) => setLast(e.target.value)} />
        </label>
      </div>
      <label className="field" style={{ marginTop: 14 }}>
        <span>{t("settings.login")}</span>
        <input className="input" value={user.username} disabled />
      </label>
      {err && <div className="form-error" style={{ marginTop: 10 }}>{err}</div>}
      <div className="row" style={{ marginTop: 18 }}>
        <button className="btn btn-dark btn-sm">{t("common.save")}</button>
        <Saved show={saved} />
      </div>
    </form>
  );
}

function Password({ notify }) {
  const { t } = useI18n();
  const [form, setForm] = useState({ old_password: "", new_password: "", repeat: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const save = async (e) => {
    e.preventDefault();
    setErr("");
    if (form.new_password !== form.repeat) return setErr(t("settings.pwMismatch"));
    if (form.new_password.length < 8) return setErr(t("settings.pwShort"));
    setBusy(true);
    try {
      await api("/api/auth/password/", { method: "POST", body: { old_password: form.old_password, new_password: form.new_password } });
      setForm({ old_password: "", new_password: "", repeat: "" });
      notify(t("settings.pwChanged"));
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="card card-pad" onSubmit={save}>
      <div className="card-title">
        <KeyRound size={17} /> {t("settings.pwTitle")}
      </div>
      <p className="muted small" style={{ marginBottom: 16 }}>
        {t("settings.pwDesc")}
      </p>
      <div className="stack">
        <label className="field">
          <span>{t("settings.pwOld")}</span>
          <input className="input" type="password" value={form.old_password} onChange={set("old_password")} autoComplete="current-password" />
        </label>
        <div className="grid-2">
          <label className="field">
            <span>{t("settings.pwNew")}</span>
            <input className="input" type="password" value={form.new_password} onChange={set("new_password")} autoComplete="new-password" />
          </label>
          <label className="field">
            <span>{t("settings.pwRepeat")}</span>
            <input className="input" type="password" value={form.repeat} onChange={set("repeat")} autoComplete="new-password" />
          </label>
        </div>
      </div>
      {err && <div className="form-error" style={{ marginTop: 10 }}>{err}</div>}
      <button className="btn btn-dark btn-sm" style={{ marginTop: 18 }} disabled={busy || !form.old_password || !form.new_password}>
        {t("settings.pwUpdate")}
      </button>
    </form>
  );
}

function Defaults() {
  const { lang, t } = useI18n();
  const langLabels = getLangLabels(lang);
  const [prefs, setP] = useState(getPrefs);
  const [saved, setSaved] = useState(false);
  const update = (patch) => {
    setP(setPrefs(patch));
    setSaved(true);
    setTimeout(() => setSaved(false), 1800);
  };
  return (
    <section className="card card-pad">
      <div className="card-title">
        <SlidersHorizontal size={17} /> {t("settings.defaults")}
        <span style={{ marginLeft: "auto" }}>
          <Saved show={saved} />
        </span>
      </div>
      <p className="muted small" style={{ marginBottom: 16 }}>
        {t("settings.defaultsDesc")}
      </p>
      <div className="grid-2">
        <label className="field">
          <span>{t("meta.lang")}</span>
          <select className="select" value={prefs.language} onChange={(e) => update({ language: e.target.value })}>
            {Object.entries(langLabels).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>{t("meta.speakers")}</span>
          <input
            className="input"
            type="number"
            min="1"
            max="12"
            placeholder={t("common.auto")}
            value={prefs.numSpeakers}
            onChange={(e) => update({ numSpeakers: e.target.value })}
          />
        </label>
      </div>
      <div style={{ marginTop: 12 }}>
        <div className="toggle-row" onClick={() => update({ follow: !prefs.follow })}>
          <div>
            <b>{t("settings.followTitle")}</b>
            <span>{t("settings.followDesc")}</span>
          </div>
          <Switch on={prefs.follow} dark />
        </div>
      </div>
    </section>
  );
}

function Session({ user, setUser }) {
  const { t } = useI18n();
  const logout = async () => {
    try {
      await api("/api/auth/logout/", { method: "POST" });
    } finally {
      setUser(null);
    }
  };
  return (
    <section className="card card-pad">
      <div className="card-title">
        <LogOut size={17} /> {t("settings.session")}
      </div>
      <p className="muted small" style={{ marginBottom: 16 }}>
        {t("settings.sessionDesc")}
      </p>
      <dl className="kv" style={{ marginBottom: 18 }}>
        <dt>{t("settings.user")}</dt>
        <dd>{user.full_name}</dd>
        <dt>{t("settings.role")}</dt>
        <dd>{user.is_staff ? t("settings.roleAdmin") : t("settings.roleUser")}</dd>
      </dl>
      <button className="btn btn-light btn-sm btn-danger" onClick={logout}>
        <LogOut size={15} /> {t("settings.logout")}
      </button>
    </section>
  );
}

function Voices({ notify }) {
  const { lang, t } = useI18n();
  const [items, setItems] = useState(null);
  const load = () => api("/api/voices/").then(setItems, () => setItems([]));
  useEffect(() => {
    load();
  }, []);
  const rename = async (v, name) => {
    if (!name.trim() || name.trim() === v.name) return;
    try {
      await api(`/api/voices/${v.id}/`, { method: "PATCH", body: { name: name.trim() } });
      load();
    } catch (e) {
      alert(e.message);
    }
  };
  const remove = async (v) => {
    if (!confirm(t("settings.confirmVoiceDel", { name: v.name }))) return;
    await api(`/api/voices/${v.id}/`, { method: "DELETE" });
    notify(t("settings.voiceDeleted"));
    load();
  };
  return (
    <section className="card card-pad" style={{ gridColumn: "1 / -1" }}>
      <div className="card-title">
        <Fingerprint size={17} /> {t("settings.voices")}
      </div>
      <p className="muted small" style={{ marginBottom: 14 }}>
        {t("settings.voicesDesc")}
      </p>
      {items === null ? (
        <span className="spinner" />
      ) : items.length === 0 ? (
        <p className="muted small">{t("settings.voicesEmpty")}</p>
      ) : (
        <div className="voice-list">
          {items.map((v) => (
            <div key={v.id} className="voice-item">
              <span className="voice-ic">
                <Fingerprint size={18} />
              </span>
              <div style={{ minWidth: 0, flex: 1 }}>
                <input className="input" defaultValue={v.name} onBlur={(e) => rename(v, e.target.value)} onKeyDown={(e) => e.key === "Enter" && e.target.blur()} aria-label={t("settings.voiceNameAria")} />
                <div className="muted xs" style={{ marginTop: 4 }}>
                  {t("settings.voiceBased", { sec: Math.round(v.seconds), date: fmtDate(v.created_at, lang) })}
                  {v.source_recording && (
                    <>
                      {" · "}
                      <Link to={`/r/${v.source_recording}`} style={{ color: "var(--green-600)", fontWeight: 600 }}>
                        {v.source_title}
                      </Link>
                    </>
                  )}
                </div>
              </div>
              <button className="tool" onClick={() => remove(v)} aria-label={t("common.delete")} title={t("common.delete")}>
                <Trash2 size={16} />
              </button>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
