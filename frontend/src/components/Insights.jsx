import { useEffect, useMemo, useState } from "react";
import { BadgeCheck, CalendarDays, Clock3, Coins, Copy, FileClock, Hash, Scale, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { api, fmtRelative, fmtTime } from "../api.js";
import { Sheet } from "./ui.jsx";

const FACT_META = {
  time: { label: "Vaqt", icon: Clock3 },
  date: { label: "Sana", icon: CalendarDays },
  money: { label: "Summa", icon: Coins },
  article: { label: "Modda", icon: Scale },
};

/** Majlisda tilga olingan vaqt, sana, summa va moddalar — har biri audiodagi joyi bilan */
export function FactsCard({ recId, version, onSeek }) {
  const [facts, setFacts] = useState(null);
  const [type, setType] = useState("all");

  useEffect(() => {
    api(`/api/recordings/${recId}/facts/`).then(setFacts, () => setFacts([]));
  }, [recId, version]);

  const counts = useMemo(() => {
    const c = {};
    for (const f of facts || []) c[f.type] = (c[f.type] || 0) + 1;
    return c;
  }, [facts]);
  const shown = (facts || []).filter((f) => type === "all" || f.type === type);

  return (
    <section className="card card-pad">
      <div className="card-title">
        <Sparkles size={17} /> Muhim faktlar
        {facts?.length > 0 && <span className="chip" style={{ marginLeft: "auto" }}>{facts.length}</span>}
      </div>
      {facts === null ? (
        <span className="spinner" />
      ) : facts.length === 0 ? (
        <p className="muted small">Majlisda vaqt, sana, summa yoki qonun moddasi tilga olinmagan.</p>
      ) : (
        <>
          <div className="fact-filter">
            <button className={type === "all" ? "on" : ""} onClick={() => setType("all")}>
              Barchasi
            </button>
            {Object.entries(FACT_META).map(([k, m]) =>
              counts[k] ? (
                <button key={k} className={type === k ? "on" : ""} onClick={() => setType(k)}>
                  {m.label} {counts[k]}
                </button>
              ) : null
            )}
          </div>
          <div className="fact-list">
            {shown.map((f, i) => {
              const Icon = FACT_META[f.type].icon;
              return (
                <button key={i} className="fact" onClick={() => onSeek(f.seek, f.utterance)} title={f.context}>
                  <span className={`fact-ic ${f.type}`}>
                    <Icon size={15} />
                  </span>
                  <span className="fact-body">
                    <b>{f.value}</b>
                    <span>{f.speaker}</span>
                  </span>
                  <span className="fact-time">{fmtTime(f.seek)}</span>
                </button>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}

/** Audio yaxlitligi: yuklangandagi SHA-256 izi bilan joriy faylni solishtirish */
export function IntegrityCard({ rec, onChecked }) {
  const [state, setState] = useState(null); // null | "busy" | {ok, current, checked_at}
  const [copied, setCopied] = useState(false);
  const hash = state?.stored || rec.sha256;

  const check = async () => {
    setState("busy");
    try {
      const r = await api(`/api/recordings/${rec.id}/integrity/`, { method: "POST" });
      setState(r);
      onChecked?.();
    } catch (e) {
      setState({ ok: false, error: e.message });
    }
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(hash);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard ruxsati yo'q */
    }
  };

  return (
    <section className="card card-pad">
      <div className="card-title">
        <ShieldCheck size={17} /> Audio yaxlitligi
      </div>
      <p className="muted small">Yuklangan paytdagi raqamli iz. Fayl keyin o'zgartirilsa, tekshiruv buni darhol ko'rsatadi.</p>
      {hash ? (
        <button className="hash" onClick={copy} title="Nusxa olish">
          <Hash size={14} />
          <code>
            {hash.slice(0, 16)}…{hash.slice(-8)}
          </code>
          {copied ? <BadgeCheck size={15} color="var(--ok)" /> : <Copy size={14} />}
        </button>
      ) : (
        <p className="muted xs" style={{ marginTop: 10 }}>Iz hali hisoblanmagan — birinchi tekshiruvda yoziladi.</p>
      )}
      {state && state !== "busy" && (
        <div className={`integrity ${state.ok ? "ok" : "bad"}`}>
          {state.ok ? <ShieldCheck size={17} /> : <ShieldAlert size={17} />}
          <span>
            {state.error
              ? state.error
              : state.ok
                ? "Fayl o'zgartirilmagan — asl yozuv bilan bir xil"
                : "Diqqat: fayl yuklangandan keyin o'zgartirilgan!"}
          </span>
        </div>
      )}
      <button className="btn btn-light btn-sm btn-block" style={{ marginTop: 12 }} onClick={check} disabled={state === "busy"}>
        {state === "busy" ? "Tekshirilmoqda…" : "Yaxlitlikni tekshirish"}
      </button>
    </section>
  );
}

function describe(ev) {
  const b = ev.before || {};
  const a = ev.after || {};
  switch (ev.action) {
    case "edit_text":
      return { diff: [b.text, a.text] };
    case "rename_speaker":
    case "merge_speakers":
      return { note: `${b.name || "—"} → ${a.name}` };
    case "change_speaker":
      return { note: `${b.speaker || "—"} → ${a.speaker || "—"}` };
    case "meta":
      return { note: Object.keys(a).map((k) => `${k}: «${b[k] || "—"}» → «${a[k] || "—"}»`).join("; ") };
    case "export":
      return { note: (a.format || "").toUpperCase() };
    case "integrity":
      return { note: a.ok ? "o'zgarmagan" : "O'ZGARGAN" };
    case "processed":
      return { note: `${a.utterances} jumla, ${a.speakers} ishtirokchi${a.recognized && Object.keys(a.recognized).length ? ` · tanildi: ${Object.values(a.recognized).join(", ")}` : ""}` };
    case "upload":
      return { note: a.file };
    case "voice_enroll":
      return { note: `${a.name} · ${Math.round(a.seconds)} s nutq` };
    default:
      return {};
  }
}

/** O'zgarishlar tarixi (audit jurnali) */
export function HistorySheet({ recId, utterance, onClose }) {
  const [items, setItems] = useState(null);
  useEffect(() => {
    api(`/api/recordings/${recId}/history/${utterance ? `?utterance=${utterance}` : ""}`).then(setItems, () => setItems([]));
  }, [recId, utterance]);
  return (
    <Sheet title={utterance ? "Jumla tarixi" : "O'zgarishlar tarixi"} icon={<FileClock size={20} color="var(--green-600)" />} onClose={onClose} wide>
      <p className="muted small" style={{ marginTop: -8, marginBottom: 14 }}>
        Har bir o'zgarish kim tomonidan va qachon kiritilgani saqlanadi. Yozuvlarni o'chirib yoki tahrirlab bo'lmaydi.
      </p>
      {items === null ? (
        <span className="spinner" />
      ) : items.length === 0 ? (
        <p className="muted">Hozircha o'zgarish yo'q.</p>
      ) : (
        <ol className="timeline">
          {items.map((ev) => {
            const d = describe(ev);
            return (
              <li key={ev.id}>
                <div className="tl-head">
                  <b>{ev.action_label}</b>
                  <span className="muted xs">
                    {ev.user_name} · {fmtRelative(ev.created_at)} · {new Date(ev.created_at).toLocaleString("uz-UZ")}
                  </span>
                </div>
                {d.note && <div className="small" style={{ color: "var(--ink-2)", marginTop: 4 }}>{d.note}</div>}
                {d.diff && (
                  <div className="diff">
                    <div className="del">{d.diff[0]}</div>
                    <div className="ins">{d.diff[1]}</div>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </Sheet>
  );
}
