import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  AlertCircle, Check, ChevronLeft, Fingerprint, History, CornerDownLeft, Download, FileText, Hash, CalendarDays, Clock3, Landmark,
  Pencil, RefreshCw, Search, SlidersHorizontal, Trash2, Undo2, Volume2, X,
} from "lucide-react";
import { useApp } from "../App.jsx";
import { api, fmtDate, fmtDuration, fmtTime, getPrefs, initials, LANG_LABELS, setPrefs, speakerColor } from "../api.js";
import Player from "../components/Player.jsx";
import { FactsCard, HistorySheet, IntegrityCard } from "../components/Insights.jsx";
import { Sheet, Switch } from "../components/ui.jsx";

// Jumla matnini so'zlarga bo'lamiz; tahrirlanmagan bo'lsa har bir so'z audiodagi vaqtiga bog'langan.
function buildTokens(u) {
  if (u.text === u.original_text && u.words?.length) {
    const out = [];
    for (const w of u.words) for (const part of w.w.split(/\s+/).filter(Boolean)) out.push({ t: part, s: w.s, p: w.p ?? 1 });
    return out;
  }
  return u.text.split(/\s+/).filter(Boolean).map((t) => ({ t, s: null, p: 1 }));
}

function findActive(utts, t) {
  let lo = 0;
  let hi = utts.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (utts[mid].start <= t + 0.05) {
      ans = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  if (ans >= 0 && t > utts[ans].end + 1.0) return -1; // pauza
  return ans;
}

const STEPS = [
  ["Audio tayyorlanmoqda", "Audio"],
  ["Gapiruvchilar ajratilmoqda", "Gapiruvchilar"],
  ["Nutq matnga aylantirilmoqda", "Matn"],
  ["Jumlalar tuzilmoqda", "Yakunlash"],
];

export default function RecordingView() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { refresh, notify } = useApp();
  const [rec, setRec] = useState(null);
  const [error, setError] = useState("");
  const [peaks, setPeaks] = useState(null);
  const audioRef = useRef(null);
  const stopAtRef = useRef(null);
  const listRef = useRef(null);
  const [active, setActive] = useState({ utt: -1, tok: -1 });
  const [follow, setFollow] = useState(() => getPrefs().follow);
  const [search, setSearch] = useState({ q: "", results: [], time_jump: null, loading: false, sel: -1 });
  const [sheet, setSheet] = useState(null); // "meta" | "reprocess"
  const [historyFor, setHistoryFor] = useState(null); // null | "all" | utterance id
  const openHistory = useCallback((uid) => setHistoryFor(uid), []);
  const searchInputRef = useRef(null);

  const load = useCallback(async () => {
    try {
      setRec(await api(`/api/recordings/${id}/`));
      setError("");
    } catch (e) {
      setError(e.status === 404 ? "Yozuv topilmadi yoki sizga tegishli emas." : e.message);
    }
  }, [id]);

  useEffect(() => {
    setRec(null);
    setPeaks(null);
    load();
  }, [load]);

  // Qayta ishlanayotgan bo'lsa holatni kuzatamiz
  useEffect(() => {
    if (!rec || (rec.status !== "pending" && rec.status !== "processing")) return;
    const t = setInterval(async () => {
      try {
        const st = await api(`/api/recordings/${id}/status/`);
        if (st.status === "done" || st.status === "error") {
          load();
          refresh();
        } else setRec((r) => ({ ...r, ...st }));
      } catch {
        /* vaqtinchalik tarmoq xatosi */
      }
    }, 2000);
    return () => clearInterval(t);
  }, [rec?.status, id, load, refresh]);

  useEffect(() => {
    if (rec?.status !== "done") return;
    api(`/api/recordings/${id}/peaks/`).then((r) => setPeaks(r.peaks), () => setPeaks([]));
  }, [rec?.status, id]);

  const utts = rec?.utterances || [];
  const tokens = useMemo(() => utts.map(buildTokens), [utts]);
  const speakerMap = useMemo(() => {
    const m = {};
    (rec?.speakers || []).forEach((s) => (m[s.id] = { ...s, color: speakerColor(s.order) }));
    return m;
  }, [rec?.speakers]);

  // Ijro vaqtini kuzatish: faol jumla va so'z, "jumla oxirida to'xtash"
  useEffect(() => {
    let raf;
    const loop = () => {
      const a = audioRef.current;
      if (a && utts.length) {
        const t = a.currentTime;
        if (stopAtRef.current !== null && t >= stopAtRef.current) {
          a.pause();
          stopAtRef.current = null;
        }
        const ui = findActive(utts, t);
        let ti = -1;
        if (ui >= 0) {
          const toks = tokens[ui];
          for (let k = 0; k < toks.length; k++) if (toks[k].s !== null && toks[k].s <= t + 0.02) ti = k;
        }
        setActive((prev) => (prev.utt === ui && prev.tok === ti ? prev : { utt: ui, tok: ti }));
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [utts, tokens]);

  useEffect(() => {
    if (!follow || active.utt < 0 || audioRef.current?.paused) return;
    listRef.current?.querySelector(`[data-idx="${active.utt}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [active.utt, follow]);

  const seek = useCallback((t, { stopAt = null, play = true } = {}) => {
    const a = audioRef.current;
    if (!a) return;
    const maxDur = isFinite(a.duration) && a.duration > 0 ? Math.max(0, a.duration - 0.05) : Infinity;
    a.currentTime = Math.min(Math.max(0, t - 0.15), maxDur);
    stopAtRef.current = stopAt;
    if (play) a.play().catch(() => {});
  }, []);

  // Umumiy qidiruvdan kelganda: ?t=12.3&u=45 — o'sha jumlaga o'tamiz
  useEffect(() => {
    if (rec?.status !== "done" || !params.get("t")) return;
    const t = Number(params.get("t"));
    const u = Number(params.get("u"));
    const idx = utts.findIndex((x) => x.id === u);
    setTimeout(() => {
      if (idx >= 0) listRef.current?.querySelector(`[data-idx="${idx}"]`)?.scrollIntoView({ block: "center" });
      seek(t, { play: false });
    }, 150);
    setParams({}, { replace: true });
  }, [rec?.status, params, utts, seek, setParams]);

  // Klaviatura: Space — ijro/pauza, "/" — qidiruv, Alt+←/→ — 5 soniya
  useEffect(() => {
    const onKey = (e) => {
      const tag = e.target.tagName;
      const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.target.isContentEditable;
      const a = audioRef.current;
      if (!a || document.querySelector(".overlay")) return;
      if (e.key === "/" && !typing) {
        e.preventDefault();
        searchInputRef.current?.focus();
      } else if (e.code === "Space" && !typing && tag !== "BUTTON") {
        e.preventDefault();
        stopAtRef.current = null;
        a.paused ? a.play().catch(() => {}) : a.pause();
      } else if (e.altKey && e.key === "ArrowLeft") {
        stopAtRef.current = null;
        a.currentTime = Math.max(0, a.currentTime - 5);
      } else if (e.altKey && e.key === "ArrowRight") {
        stopAtRef.current = null;
        const maxDur = isFinite(a.duration) && a.duration > 0 ? Math.max(0, a.duration - 0.05) : a.currentTime + 5;
        a.currentTime = Math.min(a.currentTime + 5, maxDur);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // ---------------- qidiruv
  useEffect(() => {
    const q = search.q.trim();
    if (!q || rec?.status !== "done") {
      setSearch((s) => (s.results.length || s.time_jump !== null ? { ...s, results: [], time_jump: null, sel: -1 } : s));
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(async () => {
      setSearch((s) => ({ ...s, loading: true }));
      try {
        const res = await api(`/api/recordings/${id}/search/?q=${encodeURIComponent(q)}`, { signal: ctrl.signal });
        setSearch((s) => (s.q.trim() === q ? { ...s, ...res, q: s.q, loading: false, sel: -1 } : s));
      } catch (e) {
        if (e.name !== "AbortError") setSearch((s) => ({ ...s, loading: false }));
      }
    }, 220);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [search.q, id, rec?.status]);

  const highlights = useMemo(() => {
    const m = {};
    for (const r of search.results) {
      const set = (m[r.utterance] = m[r.utterance] || new Set());
      for (const [a, b] of r.matches) for (let i = a; i <= b; i++) set.add(i);
    }
    return m;
  }, [search.results]);

  const goToResult = (i) => {
    const r = search.results[i];
    if (!r) return;
    setSearch((s) => ({ ...s, sel: i }));
    const idx = utts.findIndex((u) => u.id === r.utterance);
    listRef.current?.querySelector(`[data-idx="${idx}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    seek(r.seek);
  };

  const onSearchKey = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      if (search.results.length) goToResult((search.sel + (e.shiftKey ? -1 : 1) + search.results.length) % search.results.length);
      else if (search.time_jump !== null) seek(search.time_jump);
    } else if (e.key === "Escape") setSearch((s) => ({ ...s, q: "" }));
  };

  // ---------------- tahrirlash (barqaror funksiyalar — jumlalar keraksiz qayta chizilmasin)
  const patchUtt = useCallback(async (uid, patch) => {
    const updated = await api(`/api/utterances/${uid}/`, { method: "PATCH", body: patch });
    setRec((r) => {
      const utterances = r.utterances.map((x) => (x.id === uid ? updated : x));
      return {
        ...r,
        utterances,
        stats: {
          utterances: utterances.length,
          verified: utterances.filter((x) => x.verified).length,
          edited: utterances.filter((x) => x.edited).length,
        },
      };
    });
    return updated;
  }, []);

  const renameSpeaker = async (s, name) => {
    if ((s.name || "") === name) return;
    const updated = await api(`/api/speakers/${s.id}/`, { method: "PATCH", body: { name } });
    setRec((r) => ({ ...r, speakers: r.speakers.map((x) => (x.id === s.id ? updated : x)) }));
  };

  const rememberSpeaker = async (s) => {
    try {
      const r = await api(`/api/speakers/${s.id}/remember/`, { method: "POST", body: { name: s.name } });
      setRec((x) => ({ ...x, speakers: x.speakers.map((y) => (y.id === s.id ? r.speaker : y)) }));
      notify(r.created ? `«${s.name}» ovozi eslab qolindi — keyingi majlislarda avtomatik taniladi` : `«${s.name}» ovozi yangilandi`);
    } catch (e) {
      alert(e.message);
    }
  };

  const factSeek = (t, uid) => {
    const idx = utts.findIndex((u) => u.id === uid);
    listRef.current?.querySelector(`[data-idx="${idx}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    seek(t);
  };

  const mergeSpeaker = async (src, dst) => {
    if (!dst) return;
    if (!confirm(`«${src.display_name}» ning barcha jumlalari «${dst.display_name}» ga o'tkazilsinmi?`)) return;
    try {
      await api(`/api/speakers/${src.id}/merge/`, { method: "POST", body: { into: dst.id } });
      await load();
      notify("Gapiruvchilar birlashtirildi");
    } catch (e) {
      alert(e.message);
    }
  };

  const remove = async () => {
    if (!confirm(`«${rec.title}» yozuvi, uning matni va audiosi butunlay o'chirilsinmi?`)) return;
    try {
      await api(`/api/recordings/${rec.id}/`, { method: "DELETE" });
      refresh();
      notify("Yozuv o'chirildi");
      navigate("/recordings");
    } catch (e) {
      alert(e.message);
    }
  };

  if (error)
    return (
      <main className="page">
        <div className="card empty">
          <h3>{error}</h3>
          <Link className="btn btn-dark" to="/recordings" style={{ marginTop: 14 }}>
            Yozuvlarga qaytish
          </Link>
        </div>
      </main>
    );
  if (!rec)
    return (
      <main className="page" style={{ display: "grid", placeItems: "center", minHeight: "50vh" }}>
        <span className="spinner" />
      </main>
    );

  const busy = rec.status === "pending" || rec.status === "processing";
  const verifiedPct = rec.stats.utterances ? rec.stats.verified / rec.stats.utterances : 0;

  return (
    <main className="page page-wide">
      <div className="ws-head">
        <button className="icon-btn" onClick={() => navigate(-1)} aria-label="Orqaga">
          <ChevronLeft size={20} />
        </button>
        <div className="titles">
          <h1>{rec.title}</h1>
          <div className="rec-meta">
            {rec.case_number && (
              <span>
                <Hash size={13} /> {rec.case_number}
              </span>
            )}
            {rec.court_name && (
              <span>
                <Landmark size={13} /> {rec.court_name}
              </span>
            )}
            {rec.hearing_date && (
              <span>
                <CalendarDays size={13} /> {fmtDate(rec.hearing_date)}
              </span>
            )}
            {rec.duration > 0 && (
              <span>
                <Clock3 size={13} /> {fmtDuration(rec.duration)}
              </span>
            )}
          </div>
        </div>
        <button className="btn btn-light btn-sm" onClick={() => setSheet("meta")}>
          <Pencil size={15} /> Rekvizitlar
        </button>
      </div>

      {sheet === "meta" && <MetaSheet rec={rec} onClose={() => setSheet(null)} onSaved={(r) => setRec((x) => ({ ...x, ...r }))} />}
      {sheet === "reprocess" && <ReprocessSheet rec={rec} onClose={() => setSheet(null)} onDone={load} />}
      {historyFor !== null && (
        <HistorySheet recId={rec.id} utterance={historyFor === "all" ? null : historyFor} onClose={() => setHistoryFor(null)} />
      )}

      {busy && <Processing rec={rec} />}

      {rec.status === "error" && (
        <div className="card card-pad stack" style={{ maxWidth: 720 }}>
          <div className="notice error">
            <AlertCircle size={18} />
            <div>
              <b>Yozuvni qayta ishlab bo'lmadi</b>
              <div className="small" style={{ marginTop: 4 }}>{rec.error}</div>
            </div>
          </div>
          <div className="row">
            <button className="btn btn-dark" onClick={() => setSheet("reprocess")}>
              <RefreshCw size={16} /> Qayta urinish
            </button>
            <button className="btn btn-ghost btn-danger" onClick={remove}>
              <Trash2 size={16} /> O'chirish
            </button>
          </div>
        </div>
      )}

      {rec.status === "done" && (
        <div className="workspace">
          <div>
            <Player
              audioRef={audioRef}
              src={rec.audio_url}
              duration={rec.duration}
              peaks={peaks}
              utterances={utts}
              speakerMap={speakerMap}
              hits={search.results.map((r) => r.seek)}
              onUserAction={() => (stopAtRef.current = null)}
            >
              <div className="ws-search">
                <div className="search-input">
                  <Search size={18} />
                  <input
                    ref={searchInputRef}
                    className="input"
                    value={search.q}
                    onChange={(e) => setSearch((s) => ({ ...s, q: e.target.value }))}
                    onKeyDown={onSearchKey}
                    placeholder="Ism, raqam yoki vaqt: 18:30"
                    aria-label="Matndan qidirish"
                  />
                  {search.q && (
                    <button className="tool clear" onClick={() => setSearch((s) => ({ ...s, q: "" }))} aria-label="Tozalash">
                      <X size={16} />
                    </button>
                  )}
                </div>
                <label
                  className="follow-toggle"
                  onClick={() => {
                    setFollow((v) => !v);
                    setPrefs({ follow: !follow });
                  }}
                >
                  <Switch on={follow} /> Kuzatish
                </label>
              </div>
              {search.q.trim() && (
                <div className="results">
                  <div className="results-head">
                    {search.loading
                      ? "Qidirilmoqda…"
                      : search.results.length
                        ? `${search.results.length} ta jumla topildi${search.sel >= 0 ? ` · ${search.sel + 1}-si` : ""}`
                        : "Matnda topilmadi"}
                    {search.results.length > 0 && (
                      <span className="row" style={{ marginLeft: "auto", gap: 4 }}>
                        <span className="kbd">
                          <CornerDownLeft size={11} />
                        </span>
                        keyingisi
                      </span>
                    )}
                  </div>
                  {search.time_jump !== null && (
                    <button className="btn btn-soft btn-xs time-jump" onClick={() => seek(search.time_jump)}>
                      <Clock3 size={14} /> Audiodagi {fmtTime(search.time_jump)} ga o'tish
                    </button>
                  )}
                  {search.results.map((r, i) => (
                    <button key={r.utterance + "-" + i} className={`result ${i === search.sel ? "sel" : ""}`} onClick={() => goToResult(i)}>
                      <span className="t">{fmtTime(r.seek)}</span>
                      <span>
                        <span className="who">{r.speaker}</span>
                        <span className="txt">{r.text.length > 160 ? r.text.slice(0, 160) + "…" : r.text}</span>
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </Player>

            <div className="transcript" ref={listRef}>
              {utts.length === 0 && <div className="card card-pad muted">Audioda nutq topilmadi.</div>}
              {utts.map((u, i) => (
                <UtteranceRow
                  key={u.id}
                  idx={i}
                  u={u}
                  tokens={tokens[i]}
                  speaker={speakerMap[u.speaker]}
                  speakers={rec.speakers}
                  isActive={active.utt === i}
                  activeTok={active.utt === i ? active.tok : -1}
                  hl={highlights[u.id]}
                  selected={search.sel >= 0 && search.results[search.sel]?.utterance === u.id}
                  seek={seek}
                  patchUtt={patchUtt}
                  onHistory={openHistory}
                />
              ))}
            </div>
          </div>

          <aside className="ws-side">
            <section className="card card-pad">
              <div className="card-title">
                <FileText size={17} /> Bayonnoma loyihasi
              </div>
              <div className="progress-ring">
                <Ring value={verifiedPct} />
                <div>
                  <b className="tabular">
                    {rec.stats.verified} / {rec.stats.utterances}
                  </b>
                  <span className="muted small">jumla audio bilan tekshirildi</span>
                </div>
              </div>
              {rec.stats.edited > 0 && <p className="muted small" style={{ marginTop: 10 }}>{rec.stats.edited} ta jumla tahrirlangan</p>}
              <div className="stack" style={{ marginTop: 18, gap: 8 }}>
                <a className="btn btn-dark btn-block" href={`/api/recordings/${rec.id}/export/?type=docx`} onClick={() => setTimeout(refresh, 1500)}>
                  <Download size={17} /> Word hujjat (DOCX)
                </a>
                <a className="btn btn-light btn-block" href={`/api/recordings/${rec.id}/export/?type=txt`}>
                  Matn fayli (TXT)
                </a>
              </div>
              <p className="muted xs" style={{ marginTop: 12 }}>
                Rasmiy bayonnoma shablonida (Times New Roman, 14 pt) yuklab olinadi.
              </p>
            </section>

            <section className="card card-pad">
              <div className="card-title">Ishtirokchilar</div>
              {rec.speakers.map((s) => (
                <SpeakerRow
                  key={s.id}
                  s={s}
                  color={speakerMap[s.id].color}
                  utts={utts}
                  others={rec.speakers.filter((x) => x.id !== s.id)}
                  onRename={renameSpeaker}
                  onMerge={mergeSpeaker}
                  onRemember={rememberSpeaker}
                  seek={seek}
                />
              ))}
              <p className="muted xs" style={{ marginTop: 10 }}>
                Rol bering va <Fingerprint size={12} style={{ display: "inline", verticalAlign: "-2px" }} /> bilan ovozni eslab qoling — keyingi majlislarda tizim uni o'zi taniydi.
              </p>
            </section>

            <FactsCard recId={rec.id} version={`${rec.stats.edited}-${utts.length}`} onSeek={factSeek} />
            <IntegrityCard rec={rec} />

            <section className="card card-pad">
              <div className="card-title">Ma'lumot</div>
              <dl className="kv">
                <dt>Til</dt>
                <dd>{LANG_LABELS[rec.language]}</dd>
                <dt>Fayl</dt>
                <dd title={rec.original_name}>{rec.original_name}</dd>
              </dl>
              <div className="row small muted" style={{ marginTop: 14, flexWrap: "wrap", gap: 6 }}>
                <span className="kbd">Space</span> ijro <span className="kbd">/</span> qidiruv <span className="kbd">Alt ←→</span> 5 s
              </div>
              <div className="row" style={{ marginTop: 14, gap: 6, flexWrap: "wrap" }}>
                <button className="btn btn-ghost btn-sm" onClick={() => setHistoryFor("all")}>
                  <History size={15} /> Tarix
                </button>
                <button className="btn btn-ghost btn-sm" onClick={() => setSheet("reprocess")}>
                  <SlidersHorizontal size={15} /> Qayta ishlash
                </button>
                <button className="btn btn-ghost btn-sm btn-danger" onClick={remove}>
                  <Trash2 size={15} /> O'chirish
                </button>
              </div>
            </section>
          </aside>
        </div>
      )}
    </main>
  );
}

function Ring({ value }) {
  const r = 26;
  const c = 2 * Math.PI * r;
  return (
    <svg width="64" height="64" viewBox="0 0 64 64" aria-hidden="true">
      <circle cx="32" cy="32" r={r} fill="none" stroke="rgba(15,21,19,.08)" strokeWidth="7" />
      <circle
        cx="32" cy="32" r={r} fill="none" stroke="var(--green-500)" strokeWidth="7" strokeLinecap="round"
        strokeDasharray={c} strokeDashoffset={c * (1 - value)} transform="rotate(-90 32 32)" style={{ transition: "stroke-dashoffset .5s" }}
      />
      <text x="32" y="36.5" textAnchor="middle" fontSize="13" fontWeight="700" fill="var(--ink)">
        {Math.round(value * 100)}%
      </text>
    </svg>
  );
}

function detectStepIndex(rec) {
  const st = (rec.stage || "").toLowerCase();
  if (st.includes("jumla") || rec.progress >= 95) return 3;
  if (st.includes("matn") || st.includes("imlo") || st.includes("nutq")) return 2;
  if (st.includes("gapiruvchi") || rec.progress >= 15) return 1;
  return 0;
}

function Processing({ rec }) {
  const stepIdx = detectStepIndex(rec);
  return (
    <section className="card processing-card">
      <div className="proc-wave" aria-hidden="true">
        {Array.from({ length: 14 }, (_, i) => (
          <i key={i} style={{ animationDelay: `${(i * 0.09) % 1}s` }} />
        ))}
      </div>
      <h2 style={{ fontSize: 22 }}>{rec.status === "pending" ? "Navbatda turibdi" : "Matn tayyorlanmoqda"}</h2>
      <p className="muted" style={{ marginTop: 8 }}>
        {rec.status === "pending"
          ? "Oldingi yozuv tugashi bilan ishlov boshlanadi."
          : `${rec.stage || "Boshlanmoqda"} · ${rec.progress}%`}
      </p>
      <div className="bar" style={{ maxWidth: 520, margin: "18px auto 0" }}>
        <i style={{ width: `${rec.progress}%` }} />
      </div>
      <div className="proc-steps">
        {STEPS.map(([, label], i) => {
          const state = rec.status === "pending" ? "" : i < stepIdx ? "done" : i === stepIdx ? "now" : "";
          return (
            <div key={label} className={`proc-step ${state}`}>
              {state === "done" ? <Check size={17} /> : state === "now" ? <span className="spinner" /> : <span style={{ height: 17 }}>{i + 1}</span>}
              {label}
            </div>
          );
        })}
      </div>
      <p className="muted small" style={{ marginTop: 18 }}>
        Sahifani yopishingiz mumkin — ishlov serverda davom etadi va tugagach bildirishnoma keladi.
      </p>
    </section>
  );
}

function SpeakerRow({ s, color, utts, others, onRename, onMerge, onRemember, seek }) {
  const [name, setName] = useState(s.name || "");
  useEffect(() => setName(s.name || ""), [s.name]);
  const own = utts.filter((u) => u.speaker === s.id);
  const secs = own.reduce((a, u) => a + (u.end - u.start), 0);
  const sample = own.reduce((best, u) => (!best || u.end - u.start > best.end - best.start ? u : best), null);
  const suggestTarget = !s.name && s.matched_profile ? others.find((o) => o.matched_profile === s.matched_profile && o.name) : null;
  return (
    <div className="speaker">
      <span className="avatar sm" style={{ background: color }}>
        {initials(name || s.label.replace(/\D+/, "G "))}
      </span>
      <div style={{ minWidth: 0 }}>
        <input
          className="input"
          value={name}
          placeholder={s.label}
          onChange={(e) => setName(e.target.value)}
          onBlur={() => onRename(s, name.trim())}
          onKeyDown={(e) => e.key === "Enter" && e.target.blur()}
          aria-label={`${s.label} nomi`}
        />
        {s.matched_profile && (s.name || "") === s.matched_profile_name && (
          <div className={`voice-tag ${s.match_score >= 0.999 ? "saved" : ""}`}>
            <Fingerprint size={12} />
            {s.match_score >= 0.999 ? "Ovoz eslab qolingan" : `Ovozidan tanildi · ${Math.round(s.match_score * 100)}%`}
          </div>
        )}
        {s.matched_profile && !s.name && suggestTarget && (
          <button className="voice-tag suggest" onClick={() => onMerge(s, suggestTarget)} title="Tizim bitta odamni ikkiga ajratgan bo'lishi mumkin">
            <Fingerprint size={12} /> «{s.matched_profile_name}» ovoziga o'xshaydi · birlashtirish
          </button>
        )}
        <div className="meta">
          <span>{own.length} jumla</span>
          <span>{fmtTime(secs)}</span>
          {others.length > 0 && (
            <select
              className="merge-pick"
              value=""
              onChange={(e) => e.target.value && onMerge(s, others.find((o) => o.id === Number(e.target.value)))}
              aria-label="Boshqa gapiruvchiga qo'shish"
            >
              <option value="">Birlashtirish…</option>
              {others.map((o) => (
                <option key={o.id} value={o.id}>
                  → {o.display_name}
                </option>
              ))}
            </select>
          )}
        </div>
      </div>
      <div className="speaker-actions">
        {sample && (
          <button className="tool" title="Ovozini eshitish" aria-label="Ovozini eshitish" onClick={() => seek(sample.start, { stopAt: sample.end + 0.2 })}>
            <Volume2 size={17} />
          </button>
        )}
        {!(s.matched_profile && s.match_score >= 0.999) && (
          <button
            className="tool"
            title={name.trim() ? "Ovozni eslab qolish" : "Avval nom bering, keyin ovozni eslab qoling"}
            aria-label="Ovozni eslab qolish"
            disabled={!name.trim() || name.trim() !== (s.name || "")}
            onClick={() => onRemember(s)}
          >
            <Fingerprint size={17} />
          </button>
        )}
      </div>
    </div>
  );
}

const UtteranceRow = memo(function UtteranceRow({ idx, u, tokens, speaker, speakers, isActive, activeTok, hl, selected, seek, patchUtt, onHistory }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(u.text);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  const save = async () => {
    setSaving(true);
    setErr("");
    try {
      await patchUtt(u.id, { text: draft.trim() });
      setEditing(false);
    } catch (e) {
      setErr(e.message);
    } finally {
      setSaving(false);
    }
  };
  const toggleVerified = () => patchUtt(u.id, { verified: !u.verified }).catch((e) => alert(e.message));
  const color = speaker?.color || "#64707d";
  const name = speaker?.display_name || "Noma'lum";

  return (
    <article className={`utt ${isActive ? "active" : ""} ${selected ? "selected" : ""} ${u.verified ? "verified" : ""}`} data-idx={idx}>
      <span className="utt-av" style={{ background: color }}>
        {initials(speaker?.name || name.replace(/\D+/, "G "))}
      </span>
      <div style={{ minWidth: 0 }}>
        <div className="utt-head">
          <select
            className="spk-name"
            value={u.speaker ?? ""}
            style={{ color }}
            onChange={(e) => patchUtt(u.id, { speaker: e.target.value ? Number(e.target.value) : null }).catch((x) => alert(x.message))}
            aria-label="Gapiruvchi"
          >
            {speakers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.display_name}
              </option>
            ))}
          </select>
          <button className="ts" onClick={() => seek(u.start)} title="Shu joydan eshitish">
            {fmtTime(u.start)}
          </button>
          {u.language && <span className="chip chip-lang">{u.language}</span>}
          {u.edited && (
            <button className="chip chip-edit" style={{ border: 0, cursor: "pointer" }} onClick={() => onHistory(u.id)} title={"Avtomatik matn:\n" + u.original_text + "\n\nTarixni ko'rish uchun bosing"}>
              <History size={12} /> Tahrirlangan
            </button>
          )}
          <div className="utt-tools">
            <button className="tool" onClick={() => seek(u.start, { stopAt: u.end + 0.2 })} title="Faqat shu jumlani eshitish" aria-label="Jumlani eshitish">
              <Volume2 size={17} />
            </button>
            {!editing && (
              <button
                className="tool"
                onClick={() => {
                  setDraft(u.text);
                  setEditing(true);
                }}
                title="Tahrirlash"
                aria-label="Tahrirlash"
              >
                <Pencil size={16} />
              </button>
            )}
            <button className={`verify-btn ${u.verified ? "on" : ""}`} onClick={toggleVerified} title="Audio bilan solishtirib tekshirdim">
              <Check size={14} strokeWidth={2.6} /> {u.verified ? "Tekshirildi" : "Tekshirish"}
            </button>
          </div>
        </div>

        {editing ? (
          <div className="utt-edit">
            <textarea
              className="textarea"
              value={draft}
              autoFocus
              rows={Math.min(8, Math.max(2, Math.ceil(draft.length / 85)))}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save();
                if (e.key === "Escape") setEditing(false);
              }}
            />
            {err && <div className="form-error" style={{ marginTop: 6 }}>{err}</div>}
            <div className="row">
              <button className="btn btn-dark btn-sm" onClick={save} disabled={saving || !draft.trim()}>
                {saving ? "Saqlanmoqda…" : "Saqlash"}
              </button>
              <button className="btn btn-ghost btn-sm" onClick={() => setEditing(false)}>
                Bekor qilish
              </button>
              <button className="btn btn-ghost btn-sm" onClick={() => seek(u.start, { stopAt: u.end + 0.2 })}>
                <Volume2 size={15} /> Eshitish
              </button>
              {draft !== u.original_text && (
                <button className="btn btn-ghost btn-sm" onClick={() => setDraft(u.original_text)}>
                  <Undo2 size={15} /> Avtomatik matn
                </button>
              )}
              <span className="muted xs" style={{ marginLeft: "auto" }}>
                Ctrl + Enter — saqlash
              </span>
            </div>
          </div>
        ) : (
          <p className="utt-text">
            {tokens.map((tk, k) => (
              <span
                key={k}
                className={`w${k === activeTok ? " cur" : ""}${hl?.has(k) ? " hl" : ""}${tk.s !== null ? " timed" : ""}${tk.p < 0.5 ? " low" : ""}`}
                onClick={tk.s !== null ? () => seek(tk.s) : undefined}
                title={tk.p < 0.5 ? "Bu so'z noaniq eshitilgan — tekshiring" : undefined}
              >
                {tk.t}{" "}
              </span>
            ))}
          </p>
        )}
      </div>
    </article>
  );
});

function MetaSheet({ rec, onClose, onSaved }) {
  const fields = [
    ["title", "Nomi"],
    ["case_number", "Ish raqami"],
    ["court_name", "Sud nomi"],
    ["hearing_date", "Majlis sanasi", "date"],
    ["presiding_judge", "Raislik qiluvchi"],
    ["secretary", "Sud majlisi kotibi"],
  ];
  const [form, setForm] = useState(Object.fromEntries(fields.map(([k]) => [k, rec[k] || ""])));
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    if (!form.title.trim()) return setErr("Nomini kiriting.");
    setBusy(true);
    try {
      onSaved(await api(`/api/recordings/${rec.id}/`, { method: "PATCH", body: { ...form, hearing_date: form.hearing_date || null } }));
      onClose();
    } catch (ex) {
      setErr(ex.message);
      setBusy(false);
    }
  };
  return (
    <Sheet
      title="Majlis rekvizitlari"
      onClose={onClose}
      footer={
        <div className="sheet-actions">
          <button className="btn btn-soft" onClick={onClose}>
            Bekor qilish
          </button>
          <button className="btn btn-dark" onClick={save} disabled={busy}>
            Saqlash
          </button>
        </div>
      }
    >
      <p className="muted small" style={{ marginTop: -8, marginBottom: 14 }}>
        Bu ma'lumotlar bayonnoma hujjatining sarlavha qismiga yoziladi.
      </p>
      <div className="stack">
        {fields.map(([k, label, type]) => (
          <label key={k} className="field">
            <span>{label}</span>
            <input className="input" type={type || "text"} value={form[k]} onChange={(e) => setForm((f) => ({ ...f, [k]: e.target.value }))} />
          </label>
        ))}
        {err && <div className="form-error">{err}</div>}
      </div>
    </Sheet>
  );
}

function ReprocessSheet({ rec, onClose, onDone }) {
  const [language, setLanguage] = useState(rec.language);
  const [num, setNum] = useState(rec.num_speakers || "");
  const [err, setErr] = useState("");
  const run = async () => {
    setErr("");
    const body = { language, num_speakers: num ? Number(num) : null };
    try {
      await api(`/api/recordings/${rec.id}/reprocess/`, { method: "POST", body });
    } catch (e) {
      if (!e.data?.needs_confirm) return setErr(e.message);
      if (!confirm("Tahrirlangan va tekshirilgan jumlalar o'chib ketadi. Davom etasizmi?")) return;
      try {
        await api(`/api/recordings/${rec.id}/reprocess/`, { method: "POST", body: { ...body, confirm: true } });
      } catch (e2) {
        return setErr(e2.message);
      }
    }
    onClose();
    onDone();
  };
  return (
    <Sheet
      title="Qayta ishlash"
      onClose={onClose}
      footer={
        <div className="sheet-actions">
          <button className="btn btn-soft" onClick={onClose}>
            Bekor qilish
          </button>
          <button className="btn btn-dark" onClick={run}>
            <RefreshCw size={16} /> Boshlash
          </button>
        </div>
      }
    >
      <div className="stack">
        <p className="muted small" style={{ marginTop: -8 }}>
          Til yoki gapiruvchilar sonini aniqlashtirsangiz, natija odatda yaxshilanadi.
        </p>
        <label className="field">
          <span>Majlis tili</span>
          <select className="select" value={language} onChange={(e) => setLanguage(e.target.value)}>
            {Object.entries(LANG_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>
            Gapiruvchilar soni <small>· ixtiyoriy</small>
          </span>
          <input className="input" type="number" min="1" max="12" value={num} placeholder="Avtomatik" onChange={(e) => setNum(e.target.value)} />
        </label>
        {err && <div className="form-error">{err}</div>}
      </div>
    </Sheet>
  );
}
