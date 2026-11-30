import { useState } from "react";
import { useEffect } from "react";
import { Link } from "react-router-dom";
import { Check, Fingerprint, KeyRound, LogOut, SlidersHorizontal, Trash2, UserRound } from "lucide-react";
import { useApp } from "../App.jsx";
import { api, fmtDate, getPrefs, LANG_LABELS, setPrefs } from "../api.js";
import { Switch } from "../components/ui.jsx";

function Saved({ show }) {
  return show ? (
    <span className="saved-tag">
      <Check size={15} /> Saqlandi
    </span>
  ) : null;
}

export default function Settings() {
  const { user, setUser, notify } = useApp();
  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>Sozlamalar</h1>
          <p>Profil, xavfsizlik va ish jarayoni uchun standart qiymatlar.</p>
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
        <UserRound size={17} /> Profil
      </div>
      <p className="muted small" style={{ marginBottom: 16 }}>
        Ism bosh sahifada va bayonnomada kotib sifatida ko'rinadi.
      </p>
      <div className="grid-2">
        <label className="field">
          <span>Ism</span>
          <input className="input" value={first} onChange={(e) => setFirst(e.target.value)} />
        </label>
        <label className="field">
          <span>Familiya</span>
          <input className="input" value={last} onChange={(e) => setLast(e.target.value)} />
        </label>
      </div>
      <label className="field" style={{ marginTop: 14 }}>
        <span>Login</span>
        <input className="input" value={user.username} disabled />
      </label>
      {err && <div className="form-error" style={{ marginTop: 10 }}>{err}</div>}
      <div className="row" style={{ marginTop: 18 }}>
        <button className="btn btn-dark btn-sm">Saqlash</button>
        <Saved show={saved} />
      </div>
    </form>
  );
}

function Password({ notify }) {
  const [form, setForm] = useState({ old_password: "", new_password: "", repeat: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const save = async (e) => {
    e.preventDefault();
    setErr("");
    if (form.new_password !== form.repeat) return setErr("Yangi parollar bir xil emas.");
    if (form.new_password.length < 8) return setErr("Yangi parol kamida 8 belgidan iborat bo'lsin.");
    setBusy(true);
    try {
      await api("/api/auth/password/", { method: "POST", body: { old_password: form.old_password, new_password: form.new_password } });
      setForm({ old_password: "", new_password: "", repeat: "" });
      notify("Parol o'zgartirildi");
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="card card-pad" onSubmit={save}>
      <div className="card-title">
        <KeyRound size={17} /> Parolni o'zgartirish
      </div>
      <p className="muted small" style={{ marginBottom: 16 }}>
        Kamida 8 belgi. Boshqa xizmatlarda ishlatmagan parolni tanlang.
      </p>
      <div className="stack">
        <label className="field">
          <span>Joriy parol</span>
          <input className="input" type="password" value={form.old_password} onChange={set("old_password")} autoComplete="current-password" />
        </label>
        <div className="grid-2">
          <label className="field">
            <span>Yangi parol</span>
            <input className="input" type="password" value={form.new_password} onChange={set("new_password")} autoComplete="new-password" />
          </label>
          <label className="field">
            <span>Takrorlang</span>
            <input className="input" type="password" value={form.repeat} onChange={set("repeat")} autoComplete="new-password" />
          </label>
        </div>
      </div>
      {err && <div className="form-error" style={{ marginTop: 10 }}>{err}</div>}
      <button className="btn btn-dark btn-sm" style={{ marginTop: 18 }} disabled={busy || !form.old_password || !form.new_password}>
        Parolni yangilash
      </button>
    </form>
  );
}

function Defaults() {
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
        <SlidersHorizontal size={17} /> Standart qiymatlar
        <span style={{ marginLeft: "auto" }}>
          <Saved show={saved} />
        </span>
      </div>
      <p className="muted small" style={{ marginBottom: 16 }}>
        Yangi yozuv yuklaganda yoki yozib olganda avtomatik tanlanadi.
      </p>
      <div className="grid-2">
        <label className="field">
          <span>Majlis tili</span>
          <select className="select" value={prefs.language} onChange={(e) => update({ language: e.target.value })}>
            {Object.entries(LANG_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Gapiruvchilar soni</span>
          <input
            className="input"
            type="number"
            min="1"
            max="12"
            placeholder="Avtomatik"
            value={prefs.numSpeakers}
            onChange={(e) => update({ numSpeakers: e.target.value })}
          />
        </label>
      </div>
      <div style={{ marginTop: 12 }}>
        <div className="toggle-row" onClick={() => update({ follow: !prefs.follow })}>
          <div>
            <b>Ijroni kuzatish</b>
            <span>Audio ijro etilganda faol jumla ekran markazida turadi</span>
          </div>
          <Switch on={prefs.follow} dark />
        </div>
      </div>
    </section>
  );
}

function Session({ user, setUser }) {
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
        <LogOut size={17} /> Sessiya
      </div>
      <p className="muted small" style={{ marginBottom: 16 }}>
        Umumiy kompyuterda ishlaganda ishni tugatgach tizimdan chiqing. Sessiya 12 soatdan keyin avtomatik yopiladi.
      </p>
      <dl className="kv" style={{ marginBottom: 18 }}>
        <dt>Foydalanuvchi</dt>
        <dd>{user.full_name}</dd>
        <dt>Huquq</dt>
        <dd>{user.is_staff ? "Administrator" : "Kotib"}</dd>
      </dl>
      <button className="btn btn-light btn-sm btn-danger" onClick={logout}>
        <LogOut size={15} /> Tizimdan chiqish
      </button>
    </section>
  );
}

function Voices({ notify }) {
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
    if (!confirm(`«${v.name}» ovozi o'chirilsinmi? Keyingi majlislarda u avtomatik tanilmaydi.`)) return;
    await api(`/api/voices/${v.id}/`, { method: "DELETE" });
    notify("Ovoz o'chirildi");
    load();
  };
  return (
    <section className="card card-pad" style={{ gridColumn: "1 / -1" }}>
      <div className="card-title">
        <Fingerprint size={17} /> Tanish ovozlar
      </div>
      <p className="muted small" style={{ marginBottom: 14 }}>
        Raislik qiluvchi, kotib yoki doimiy ishtirokchilar ovozini bir marta eslab qoling — yangi majlislarda tizim ularni o'zi nomlaydi.
        Ovozni eslab qolish uchun ish oynasidagi «Ishtirokchilar» ro'yxatida <Fingerprint size={12} style={{ display: "inline", verticalAlign: "-2px" }} /> tugmasini bosing.
      </p>
      {items === null ? (
        <span className="spinner" />
      ) : items.length === 0 ? (
        <p className="muted small">Hali eslab qolingan ovoz yo'q.</p>
      ) : (
        <div className="voice-list">
          {items.map((v) => (
            <div key={v.id} className="voice-item">
              <span className="voice-ic">
                <Fingerprint size={18} />
              </span>
              <div style={{ minWidth: 0, flex: 1 }}>
                <input className="input" defaultValue={v.name} onBlur={(e) => rename(v, e.target.value)} onKeyDown={(e) => e.key === "Enter" && e.target.blur()} aria-label="Ovoz nomi" />
                <div className="muted xs" style={{ marginTop: 4 }}>
                  {Math.round(v.seconds)} s nutq asosida · {fmtDate(v.created_at)}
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
              <button className="tool" onClick={() => remove(v)} aria-label="O'chirish" title="O'chirish">
                <Trash2 size={16} />
              </button>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
