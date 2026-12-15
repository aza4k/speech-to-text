import { useState } from "react";
import { ArrowRight, Eye, EyeOff } from "lucide-react";
import { api } from "../api.js";
import { Brand, DecoWave } from "../components/ui.jsx";
import { LangSwitch, useI18n } from "../i18n.jsx";

export default function Login({ onLogin }) {
  const { t } = useI18n();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      onLogin(await api("/api/auth/login/", { method: "POST", body: { username: username.trim(), password } }));
    } catch (err) {
      setError(err.status === 429 ? t("login.rateLimit") : err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth">
      <section className="auth-art hero">
        <Brand />
        <h1>{t("login.headline")}</h1>
        <p>{t("login.desc")}</p>
        <div className="art-wave">
          <DecoWave bars={42} seed={0.7} height={110} />
        </div>
      </section>
      <section className="auth-form">
        <div className="auth-lang">
          <LangSwitch />
        </div>
        <form onSubmit={submit}>
          <div>
            <h2>{t("login.title")}</h2>
            <p className="muted" style={{ marginTop: 8 }}>
              {t("login.sub")}
            </p>
          </div>
          <label className="field">
            <span>{t("login.username")}</span>
            <input className="input" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus autoComplete="username" />
          </label>
          <label className="field">
            <span>{t("login.password")}</span>
            <div className="pw-wrap">
              <input
                className="input"
                type={show ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                style={{ paddingRight: 48 }}
              />
              <button type="button" className="tool" onClick={() => setShow((v) => !v)} aria-label={show ? t("login.hidePw") : t("login.showPw")}>
                {show ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
            </div>
          </label>
          {error && <div className="form-error">{error}</div>}
          <button className="btn btn-dark btn-block" disabled={busy || !username || !password} style={{ height: 52, marginTop: 6 }}>
            {busy ? <span className="spinner" style={{ borderTopColor: "#fff" }} /> : <>{t("login.submit")} <ArrowRight size={18} /></>}
          </button>
          <p className="muted xs" style={{ textAlign: "center" }}>
            {t("login.help")}
          </p>
        </form>
      </section>
    </div>
  );
}
