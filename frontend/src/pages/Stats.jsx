import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Upload } from "lucide-react";
import { useApp } from "../App.jsx";
import { api, fmtExactDuration, fmtNumber, fmtRelative, fmtTime, getStageLabels } from "../api.js";
import UploadSheet from "../components/UploadSheet.jsx";
import { StatusChip } from "../components/ui.jsx";
import { translateStage, useI18n } from "../i18n.jsx";

function liveElapsedSeconds(rec, nowMs) {
  if (rec.status !== "processing") return rec.processing_seconds || 0;
  if (rec.processing_started_at) {
    const startMs = new Date(rec.processing_started_at).getTime();
    if (!Number.isNaN(startMs)) return Math.max(0, (nowMs - startMs) / 1000);
  }
  return rec.elapsed_seconds ?? 0;
}

function stageTooltip(stageTimings, lang) {
  const stageLabels = getStageLabels(lang);
  const parts = Object.entries(stageTimings || {})
    .filter(([k, v]) => k !== "total" && v > 0)
    .map(([k, v]) => `${stageLabels[k] || k}: ${fmtExactDuration(v, lang)}`);
  return parts.length > 0 ? parts.join(" · ") : undefined;
}

export default function StatsPage() {
  const { stats: ctxStats } = useApp();
  const { lang, t } = useI18n();
  const [data, setData] = useState(ctxStats);
  const [upload, setUpload] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const load = useCallback(async () => {
    try {
      setData(await api("/api/stats/"));
    } catch {}
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const rows = data?.recordings || [];
  const activeJobs = useMemo(
    () => rows.filter((r) => r.status === "processing" || r.status === "pending"),
    [rows]
  );

  useEffect(() => {
    const tmr = setInterval(load, activeJobs.length > 0 ? 2500 : 15000);
    return () => clearInterval(tmr);
  }, [load, activeJobs.length]);

  useEffect(() => {
    if (activeJobs.length === 0) return;
    const tmr = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(tmr);
  }, [activeJobs.length]);

  const b = data?.benchmark || {};
  const hasBenchmark = (b.measured_count || 0) > 0;
  const aiWidthPct =
    b.total_human_seconds > 0 && b.total_processing_seconds > 0
      ? Math.max(3, Math.min(100, (100 * b.total_processing_seconds) / b.total_human_seconds))
      : 0;

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>{t("stats.title")}</h1>
          <p>{t("stats.sub")}</p>
        </div>
        <div className="spacer" />
        <button className="btn btn-dark" onClick={() => setUpload(true)}>
          <Upload size={17} /> {t("stats.upload")}
        </button>
      </div>

      {activeJobs.length > 0 && (
        <section className="stack" style={{ marginBottom: 20 }}>
          {activeJobs.map((job) => {
            const elapsed = liveElapsedSeconds(job, nowMs);
            return (
              <div key={job.id} className="card card-pad stats-live">
                <div className="stats-live-main">
                  <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                    <Link to={`/r/${job.id}`} style={{ fontWeight: 600, fontSize: 15.5 }}>
                      {job.title}
                    </Link>
                    <StatusChip status={job.status} progress={job.progress} />
                  </div>
                  <p className="muted small" style={{ marginTop: 4 }}>
                    {translateStage(job.stage, lang) || t("stats.queued")} · {t("stats.audioLabel", { dur: fmtExactDuration(job.duration, lang) })}
                  </p>
                  <div className="bar thin" style={{ marginTop: 10 }}>
                    <i style={{ width: `${job.progress}%` }} />
                  </div>
                </div>
                <div className="stats-live-clock">
                  <span className="xs muted">{t("stats.procLabel")}</span>
                  <b className="tabular">{job.status === "processing" ? fmtTime(elapsed) : "00:00"}</b>
                </div>
              </div>
            );
          })}
        </section>
      )}

      <section className="stats-grid">
        <div className="card stats-tile">
          <span className="stats-tile-label">{t("stats.speed")}</span>
          <b className="tabular">{hasBenchmark ? `${b.avg_human_speedup_x}×` : "—"}</b>
          <small>{hasBenchmark ? t("stats.fasterThanHuman") : t("stats.waitDone")}</small>
        </div>

        <div className="card stats-tile">
          <span className="stats-tile-label">{t("stats.saved")}</span>
          <b className="tabular">{hasBenchmark ? fmtExactDuration(b.total_time_saved_seconds, lang) : "—"}</b>
          <small>{hasBenchmark ? t("stats.savedPct", { pct: b.time_saved_pct }) : "—"}</small>
        </div>

        <div className="card stats-tile">
          <span className="stats-tile-label">{t("stats.wpmTitle")}</span>
          <b className="tabular">{b.avg_ai_wpm ? t("stats.wpmVal", { n: fmtNumber(b.avg_ai_wpm) }) : "—"}</b>
          <small>{t("stats.wpmSub", { n: b.human_wpm || 80 })}</small>
        </div>

        <div className="card stats-tile">
          <span className="stats-tile-label">{t("stats.processed")}</span>
          <b className="tabular">{t("stats.countTa", { n: fmtNumber(b.completed_count || 0) })}</b>
          <small>
            {t("stats.audioWords", { dur: fmtExactDuration(b.total_audio_seconds, lang), words: fmtNumber(b.total_words || 0) })}
          </small>
        </div>
      </section>

      {hasBenchmark && (
        <section className="card card-pad stats-compare">
          <div className="card-title">{t("stats.compareTitle")}</div>
          <div className="stats-bar-row">
            <div className="stats-bar-head">
              <span>{t("stats.humanRow")}</span>
              <b className="tabular">{fmtExactDuration(b.total_human_seconds, lang)}</b>
            </div>
            <div className="stats-bar-track">
              <div className="stats-bar-fill human" style={{ width: "100%" }} />
            </div>
          </div>
          <div className="stats-bar-row">
            <div className="stats-bar-head">
              <span>{t("common.system")}</span>
              <b className="tabular" style={{ color: "var(--green-700)" }}>
                {fmtExactDuration(b.total_processing_seconds, lang)}
              </b>
            </div>
            <div className="stats-bar-track">
              <div className="stats-bar-fill sys" style={{ width: `${aiWidthPct}%` }} />
            </div>
          </div>
          <p className="muted xs" style={{ marginTop: 12 }}>
            {t("stats.methodNote", { wpm: b.human_wpm || 80 })}
          </p>
        </section>
      )}

      <section className="card card-pad" style={{ marginTop: 16 }}>
        <div className="card-title">{t("stats.tableTitle")}</div>
        {rows.length === 0 ? (
          <p className="muted small">{t("stats.empty")}</p>
        ) : (
          <div className="stats-table-wrap">
            <table className="stats-table">
              <thead>
                <tr>
                  <th>{t("stats.colRec")}</th>
                  <th className="num">{t("stats.colAudio")}</th>
                  <th className="num">{t("stats.colProc")}</th>
                  <th className="num">{t("stats.colHuman")}</th>
                  <th className="num">{t("stats.colSpeed")}</th>
                  <th className="num">{t("stats.colSaved")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const elapsed = liveElapsedSeconds(r, nowMs);
                  const tip = stageTooltip(r.stage_timings, lang);
                  return (
                    <tr key={r.id}>
                      <td>
                        <div className="stats-rec-cell">
                          <Link to={`/r/${r.id}`} className="stats-rec-link">
                            <b>{r.title}</b>
                            <span className="xs muted">
                              {r.case_number ? `${r.case_number} · ` : ""}
                              {fmtRelative(r.created_at, lang)}
                            </span>
                          </Link>
                          {r.status !== "done" && <StatusChip status={r.status} progress={r.progress} />}
                        </div>
                      </td>
                      <td className="num tabular">{fmtExactDuration(r.duration, lang)}</td>
                      <td className="num tabular" title={tip}>
                        {r.status === "processing" ? (
                          <div>
                            <b style={{ color: "var(--green-700)" }}>{fmtTime(elapsed)}</b>
                            <div className="xs muted">{translateStage(r.stage, lang)}</div>
                          </div>
                        ) : (
                          <span>{fmtExactDuration(r.processing_seconds, lang)}</span>
                        )}
                      </td>
                      <td className="num tabular">{r.human_seconds > 0 ? fmtExactDuration(r.human_seconds, lang) : "—"}</td>
                      <td className="num tabular">
                        {r.human_speedup_x ? (
                          <span className="stats-speed">{r.human_speedup_x}×</span>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="num tabular">
                        {r.human_speedup_x ? (
                          <div>
                            <b>{fmtExactDuration(r.time_saved_seconds, lang)}</b>
                            <div className="xs muted">{r.time_saved_pct}%</div>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {upload && <UploadSheet onClose={() => setUpload(false)} />}
    </main>
  );
}
