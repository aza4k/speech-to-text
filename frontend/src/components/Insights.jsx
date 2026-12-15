import { useEffect, useMemo, useState } from "react";
import { BadgeCheck, CalendarDays, Clock3, Coins, Copy, FileClock, Hash, Scale, ShieldAlert, ShieldCheck } from "lucide-react";
import { api, fmtRelative, fmtTime } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Sheet } from "./ui.jsx";

const FACT_META = {
  time: { labelKey: "facts.time", icon: Clock3 },
  date: { labelKey: "facts.date", icon: CalendarDays },
  money: { labelKey: "facts.money", icon: Coins },
  article: { labelKey: "facts.article", icon: Scale },
};

export function FactsCard({ recId, version, onSeek }) {
  const { t } = useI18n();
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
        <Scale size={17} /> {t("facts.title")}
        {facts?.length > 0 && <span className="chip" style={{ marginLeft: "auto" }}>{facts.length}</span>}
      </div>
      {facts === null ? (
        <span className="spinner" />
      ) : facts.length === 0 ? (
        <p className="muted small">{t("facts.empty")}</p>
      ) : (
        <>
          <div className="fact-filter">
            <button className={type === "all" ? "on" : ""} onClick={() => setType("all")}>
              {t("common.all")}
            </button>
            {Object.entries(FACT_META).map(([k, m]) =>
              counts[k] ? (
                <button key={k} className={type === k ? "on" : ""} onClick={() => setType(k)}>
                  {t(m.labelKey)} {counts[k]}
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

export function IntegrityCard({ rec, onChecked }) {
  const { t } = useI18n();
  const [state, setState] = useState(null);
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
    }
  };

  return (
    <section className="card card-pad">
      <div className="card-title">
        <ShieldCheck size={17} /> {t("integrity.title")}
      </div>
      <p className="muted small">{t("integrity.desc")}</p>
      {hash ? (
        <button className="hash" onClick={copy} title={t("integrity.copy")}>
          <Hash size={14} />
          <code>
            {hash.slice(0, 16)}…{hash.slice(-8)}
          </code>
          {copied ? <BadgeCheck size={15} color="var(--ok)" /> : <Copy size={14} />}
        </button>
      ) : (
        <p className="muted xs" style={{ marginTop: 10 }}>{t("integrity.emptyHash")}</p>
      )}
      {state && state !== "busy" && (
        <div className={`integrity ${state.ok ? "ok" : "bad"}`}>
          {state.ok ? <ShieldCheck size={17} /> : <ShieldAlert size={17} />}
          <span>
            {state.error ? state.error : state.ok ? t("integrity.ok") : t("integrity.bad")}
          </span>
        </div>
      )}
      <button className="btn btn-light btn-sm btn-block" style={{ marginTop: 12 }} onClick={check} disabled={state === "busy"}>
        {state === "busy" ? t("integrity.checking") : t("integrity.checkBtn")}
      </button>
    </section>
  );
}

function describe(ev, t) {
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
      return { note: a.ok ? t("history.integrityOk") : t("history.integrityBad") };
    case "processed":
      return {
        note:
          t("history.processed", { u: a.utterances, s: a.speakers }) +
          (a.recognized && Object.keys(a.recognized).length ? t("history.recognized", { names: Object.values(a.recognized).join(", ") }) : ""),
      };
    case "upload":
      return { note: a.file };
    case "voice_enroll":
      return { note: t("history.voiceSec", { name: a.name, sec: Math.round(a.seconds) }) };
    default:
      return {};
  }
}

export function HistorySheet({ recId, utterance, onClose }) {
  const { lang, t } = useI18n();
  const [items, setItems] = useState(null);
  useEffect(() => {
    api(`/api/recordings/${recId}/history/${utterance ? `?utterance=${utterance}` : ""}`).then(setItems, () => setItems([]));
  }, [recId, utterance]);
  return (
    <Sheet title={utterance ? t("history.uttTitle") : t("history.allTitle")} icon={<FileClock size={20} color="var(--green-600)" />} onClose={onClose} wide>
      <p className="muted small" style={{ marginTop: -8, marginBottom: 14 }}>
        {t("history.desc")}
      </p>
      {items === null ? (
        <span className="spinner" />
      ) : items.length === 0 ? (
        <p className="muted">{t("history.empty")}</p>
      ) : (
        <ol className="timeline">
          {items.map((ev) => {
            const d = describe(ev, t);
            const actionLabel = t(`audit.${ev.action}`) !== `audit.${ev.action}` ? t(`audit.${ev.action}`) : ev.action_label;
            return (
              <li key={ev.id}>
                <div className="tl-head">
                  <b>{actionLabel}</b>
                  <span className="muted xs">
                    {ev.user_name} · {fmtRelative(ev.created_at, lang)} · {new Date(ev.created_at).toLocaleString(lang === "ru" ? "ru-RU" : lang === "en" ? "en-US" : "uz-UZ")}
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
