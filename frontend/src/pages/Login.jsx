import { useState } from "react";
import { ArrowRight, Eye, EyeOff } from "lucide-react";
import { api } from "../api.js";
import { Brand, DecoWave } from "../components/ui.jsx";

export default function Login({ onLogin }) {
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
      setError(err.status === 429 ? "Juda ko'p urinish. Bir daqiqadan so'ng qayta urinib ko'ring." : err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth">
      <section className="auth-art hero">
        <Brand />
        <h1>Sud majlisi bayonnomasini daqiqalarda tayyorlang</h1>
        <p>Audio yozuv matnga aylanadi, har bir gap kim tomonidan va qachon aytilgani belgilanadi. Kerakli joyni bir bosishda asl yozuvdan eshiting.</p>
        <div className="art-wave">
          <DecoWave bars={42} seed={0.7} height={110} />
        </div>
      </section>
      <section className="auth-form">
        <form onSubmit={submit}>
          <div>
            <h2>Tizimga kirish</h2>
            <p className="muted" style={{ marginTop: 8 }}>
              Ish joyingiz uchun berilgan login va parolni kiriting.
            </p>
          </div>
          <label className="field">
            <span>Login</span>
            <input className="input" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus autoComplete="username" />
          </label>
          <label className="field">
            <span>Parol</span>
            <div className="pw-wrap">
              <input
                className="input"
                type={show ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                style={{ paddingRight: 48 }}
              />
              <button type="button" className="tool" onClick={() => setShow((v) => !v)} aria-label={show ? "Parolni yashirish" : "Parolni ko'rsatish"}>
                {show ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
            </div>
          </label>
          {error && <div className="form-error">{error}</div>}
          <button className="btn btn-dark btn-block" disabled={busy || !username || !password} style={{ height: 52, marginTop: 6 }}>
            {busy ? <span className="spinner" style={{ borderTopColor: "#fff" }} /> : <>Kirish <ArrowRight size={18} /></>}
          </button>
          <p className="muted xs" style={{ textAlign: "center" }}>
            Kirish bilan bog'liq muammo bo'lsa, tizim administratoriga murojaat qiling.
          </p>
        </form>
      </section>
    </div>
  );
}
