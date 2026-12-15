import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { CalendarDays, Hash, Search, X } from "lucide-react";
import { api, fmtDate, fmtTime } from "../api.js";
import { EmptyArt, Highlight } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";

const SUGGEST = {
  uz: ["18:30", "guvoh", "iltimosnoma", "ekspertiza", "dalil"],
  ru: ["18:30", "свидетель", "ходатайство", "экспертиза", "доказательство"],
  en: ["18:30", "witness", "motion", "forensics", "evidence"],
};

export default function SearchPage() {
  const { lang, t } = useI18n();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") || "");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    const query = q.trim();
    setParams(query ? { q: query } : {}, { replace: true });
    if (query.length < 2) {
      setData(null);
      return;
    }
    const ctrl = new AbortController();
    const tmr = setTimeout(async () => {
      setLoading(true);
      try {
        setData(await api(`/api/search/?q=${encodeURIComponent(query)}`, { signal: ctrl.signal }));
      } catch (e) {
        if (e.name !== "AbortError") setData({ results: [], total: 0, error: e.message });
      } finally {
        setLoading(false);
      }
    }, 250);
    return () => {
      clearTimeout(tmr);
      ctrl.abort();
    };
  }, [q, setParams]);

  const groups = useMemo(() => {
    const m = new Map();
    for (const r of data?.results || []) {
      if (!m.has(r.recording)) m.set(r.recording, { ...r, hits: [] });
      m.get(r.recording).hits.push(r);
    }
    return [...m.values()];
  }, [data]);

  const suggest = SUGGEST[lang] || SUGGEST.uz;

  return (
    <main className="page">
      <section className="search-hero">
        <h1 style={{ fontSize: "clamp(28px, 3.4vw, 38px)" }}>{t("search.title")}</h1>
        <p className="muted" style={{ marginTop: 8 }}>
          {t("search.sub")}
        </p>
        <div className="search-input">
          <Search size={20} />
          <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search.ph")} autoFocus aria-label={t("nav.search")} />
          {q && (
            <button className="tool clear" onClick={() => setQ("")} aria-label={t("common.clear")}>
              <X size={18} />
            </button>
          )}
        </div>
        {!q && (
          <div className="suggest">
            {suggest.map((s) => (
              <button key={s} className="btn btn-light btn-xs" onClick={() => setQ(s)}>
                {s}
              </button>
            ))}
          </div>
        )}
      </section>

      {loading && !data && (
        <div style={{ display: "grid", placeItems: "center", padding: 30 }}>
          <span className="spinner" />
        </div>
      )}

      {data && (
        <>
          <p className="muted small" style={{ margin: "0 4px 12px" }}>
            {data.error || (data.total ? t("search.summary", { total: data.total, recs: groups.length }) : "")}
          </p>
          {data.total === 0 && !data.error ? (
            <div className="card empty">
              <EmptyArt />
              <h3>{t("search.emptyTitle")}</h3>
              <p>{t("search.emptyText")}</p>
            </div>
          ) : (
            groups.map((g) => (
              <section key={g.recording} className="card group">
                <div className="group-head">
                  <b>{g.recording_title}</b>
                  <span className="rec-meta" style={{ marginTop: 0 }}>
                    {g.case_number && (
                      <span>
                        <Hash size={13} /> {g.case_number}
                      </span>
                    )}
                    {g.hearing_date && (
                      <span>
                        <CalendarDays size={13} /> {fmtDate(g.hearing_date, lang)}
                      </span>
                    )}
                  </span>
                  <span className="chip" style={{ marginLeft: "auto" }}>
                    {g.hits.length}
                  </span>
                </div>
                {g.hits.map((h) => (
                  <div key={h.utterance} className="hit" onClick={() => navigate(`/r/${h.recording}?t=${h.seek}&u=${h.utterance}`)} role="link" tabIndex={0}>
                    <span className="t">{fmtTime(h.seek)}</span>
                    <span>
                      <b style={{ fontWeight: 600, marginRight: 6 }}>{h.speaker}</b>
                      <span className="muted" style={{ color: "var(--ink-2)" }}>
                        <Highlight text={h.text} matches={h.matches} />
                      </span>
                    </span>
                  </div>
                ))}
              </section>
            ))
          )}
        </>
      )}
    </main>
  );
}
