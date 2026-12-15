import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity, AudioLines, BarChart3, Clock3, FileText, Gauge, Timer, Upload, Users, Zap,
} from "lucide-react";
import { useApp } from "../App.jsx";
import { api, fmtExactDuration, fmtNumber, fmtRelative, fmtTime, STAGE_LABELS } from "../api.js";
import UploadSheet from "../components/UploadSheet.jsx";
import { StatusChip } from "../components/ui.jsx";

function liveElapsedSeconds(rec, nowMs) {
  if (rec.status !== "processing") return rec.processing_seconds || 0;
  if (rec.processing_started_at) {
    const startMs = new Date(rec.processing_started_at).getTime();
    if (!Number.isNaN(startMs)) return Math.max(0, (nowMs - startMs) / 1000);
  }
  return rec.elapsed_seconds ?? 0;
}

export default function StatsPage() {
  const { stats: ctxStats } = useApp();
  const [data, setData] = useState(ctxStats);
  const [upload, setUpload] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const load = useCallback(async () => {
    try {
      setData(await api("/api/stats/"));
    } catch {
      /* tarmoq xatosi — keyingi urinishda yangilanadi */
    }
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
    const t = setInterval(load, activeJobs.length > 0 ? 2500 : 15000);
    return () => clearInterval(t);
  }, [load, activeJobs.length]);

  useEffect(() => {
    if (activeJobs.length === 0) return;
    const t = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, [activeJobs.length]);

  const b = data?.benchmark || {};
  const hasBenchmark = (b.measured_count || 0) > 0;
  const aiWidthPct =
    b.total_human_seconds > 0 && b.total_processing_seconds > 0
      ? Math.max(3, Math.min(100, (100 * b.total_processing_seconds) / b.total_human_seconds))
      : 0;

  return (
    <main className="page page-wide">
      <div className="section-title" style={{ marginTop: 12 }}>
        <div>
          <h1 style={{ fontSize: 28 }}>Statistika va samaradorlik</h1>
          <p className="muted small" style={{ marginTop: 4 }}>
            Tizim ishlov vaqti hamda kotib tezligining aniq raqamlarda taqqoslanishi
          </p>
        </div>
        <div className="spacer" />
        <button className="btn btn-dark btn-sm" onClick={() => setUpload(true)}>
          <Upload size={16} /> Yangi audio yuklash
        </button>
      </div>

      {activeJobs.length > 0 && (
        <section className="stack" style={{ marginBottom: 20 }}>
          {activeJobs.map((job) => {
            const elapsed = liveElapsedSeconds(job, nowMs);
            return (
              <div key={job.id} className="card card-pad live-banner">
                <div className="row" style={{ flexWrap: "wrap", gap: 14 }}>
                  <div className="live-pulse-ic">
                    <Activity size={20} />
                  </div>
                  <div style={{ flex: "1 1 240px", minWidth: 0 }}>
                    <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                      <Link to={`/r/${job.id}`} style={{ fontWeight: 700, fontSize: 16 }}>
                        {job.title}
                      </Link>
                      <StatusChip status={job.status} progress={job.progress} />
                    </div>
                    <p className="muted small" style={{ marginTop: 4 }}>
                      {job.stage || "Navbatda"} · Audio: {fmtExactDuration(job.duration)} · Inson bahosi: ~
                      {fmtExactDuration(job.human_seconds)}
                    </p>
                    <div className="bar" style={{ marginTop: 10, maxWidth: 520 }}>
                      <i style={{ width: `${job.progress}%` }} />
                    </div>
                  </div>
                  <div className="live-stopwatch">
                    <span>{job.status === "processing" ? "Jonli ishlov vaqti" : "Navbatda"}</span>
                    <b className="tabular">{job.status === "processing" ? fmtTime(elapsed) : "00:00"}</b>
                  </div>
                </div>
              </div>
            );
          })}
        </section>
      )}

      <section className="card card-pad stats-hero">
        <div className="row" style={{ flexWrap: "wrap", gap: 12, marginBottom: 18 }}>
          <div className="card-title" style={{ marginBottom: 0 }}>
            <Zap size={18} /> Umumiy tizim va kotib tezligi taqqoslanishi
          </div>
          <div className="spacer" />
          {hasBenchmark && (
            <span className="speed-badge lg">
              <Gauge size={15} /> {b.avg_human_speedup_x}× odamdan tezroq
            </span>
          )}
        </div>

        <div className="stats-kpis">
          <div className="stats-kpi accent">
            <div className="stats-kpi-top">
              <span>Odamdan tezlik</span>
              <Zap size={16} />
            </div>
            <b className="tabular">{hasBenchmark ? `${b.avg_human_speedup_x}×` : "—"}</b>
            <small>
              {hasBenchmark
                ? `Real vaqtdan ${b.avg_realtime_x}× tez (1 daq audio = ${(60 / Math.max(b.avg_realtime_x || 1, 0.1)).toFixed(1)} s)`
                : "Kamida 1 ta tayyor yozuv kerak"}
            </small>
          </div>

          <div className="stats-kpi">
            <div className="stats-kpi-top">
              <span>Jami tejalgan vaqt</span>
              <Timer size={16} />
            </div>
            <b className="tabular">{hasBenchmark ? fmtExactDuration(b.total_time_saved_seconds) : "—"}</b>
            <small>
              {hasBenchmark
                ? `${b.time_saved_pct}% vaqt tejaldi (Inson: ~${fmtExactDuration(b.total_human_seconds)})`
                : "—"}
            </small>
          </div>

          <div className="stats-kpi">
            <div className="stats-kpi-top">
              <span>Tizim yozish tezligi</span>
              <BarChart3 size={16} />
            </div>
            <b className="tabular">{b.avg_ai_wpm ? `${fmtNumber(b.avg_ai_wpm)} so'z/daq` : "—"}</b>
            <small>Inson kotib o'rtacha tezligi: {b.human_wpm || 80} so'z/daq</small>
          </div>

          <div className="stats-kpi">
            <div className="stats-kpi-top">
              <span>Jami qayta ishlandi</span>
              <AudioLines size={16} />
            </div>
            <b className="tabular">{fmtNumber(b.completed_count || 0)} ta</b>
            <small>
              {fmtExactDuration(b.total_audio_seconds)} audio · {fmtNumber(b.total_words || 0)} so'z ·{" "}
              {fmtNumber(b.total_speakers || 0)} gapiruvchi
            </small>
          </div>
        </div>

        {hasBenchmark && (
          <div className="compare-bars">
            <div className="compare-row">
              <div className="compare-label">
                <span>Inson kotib (qo'lda eshitish, ajratish va yozish)</span>
                <b className="tabular">{fmtExactDuration(b.total_human_seconds)}</b>
              </div>
              <div className="compare-track">
                <div className="compare-fill human" style={{ width: "100%" }} />
              </div>
            </div>
            <div className="compare-row">
              <div className="compare-label">
                <span>Tizim (matn, gapiruvchilar va tahrir)</span>
                <b className="tabular" style={{ color: "var(--green-700)" }}>
                  {fmtExactDuration(b.total_processing_seconds)}
                </b>
              </div>
              <div className="compare-track">
                <div className="compare-fill sys" style={{ width: `${aiWidthPct}%` }} />
              </div>
            </div>
            <p className="muted xs" style={{ marginTop: 10 }}>
              Hisoblash metodikasi: tajribali sud kotibining o'rtacha yozish tezligi{" "}
              <b>{b.human_wpm || 80} so'z/daqiqa</b> deb olingan (kamida audio uzunligicha tinglash vaqti hisobga olinadi).
            </p>
          </div>
        )}
      </section>

      <section className="card card-pad" style={{ marginTop: 20 }}>
        <div className="card-title">
          <Clock3 size={17} /> Har bir audio bo'yicha aniq ko'rsatkichlar
        </div>
        {rows.length === 0 ? (
          <p className="muted small">Hozircha yozuvlar yo'q. Yangi audio yuklab natijani kuzating.</p>
        ) : (
          <div className="stats-table-wrap">
            <table className="stats-table">
              <thead>
                <tr>
                  <th>Majlis / Fayl</th>
                  <th>Holat</th>
                  <th>Audio uzunligi</th>
                  <th>Ishlov vaqti</th>
                  <th>Hajm</th>
                  <th>Inson bahosi</th>
                  <th>Odamdan tez</th>
                  <th>Tejalgan vaqt</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const elapsed = liveElapsedSeconds(r, nowMs);
                  const stages = Object.entries(r.stage_timings || {}).filter(([k, v]) => k !== "total" && v > 0);
                  return (
                    <tr key={r.id}>
                      <td>
                        <Link to={`/r/${r.id}`} className="stats-rec-link">
                          <b>{r.title}</b>
                          <span className="xs muted">
                            {r.case_number ? `${r.case_number} · ` : ""}
                            {fmtRelative(r.created_at)}
                          </span>
                        </Link>
                      </td>
                      <td>
                        <StatusChip status={r.status} progress={r.progress} />
                      </td>
                      <td className="tabular">{fmtExactDuration(r.duration)}</td>
                      <td>
                        {r.status === "processing" ? (
                          <div>
                            <b className="tabular" style={{ color: "var(--green-700)" }}>
                              {fmtTime(elapsed)}
                            </b>
                            <div className="xs muted">{r.stage}</div>
                          </div>
                        ) : (
                          <div>
                            <b className="tabular">{fmtExactDuration(r.processing_seconds)}</b>
                            {r.ai_wpm > 0 && <div className="xs muted">{fmtNumber(r.ai_wpm)} so'z/daq</div>}
                            {stages.length > 0 && (
                              <div className="stage-chips">
                                {stages.map(([k, v]) => (
                                  <span key={k} className="stage-chip" title={STAGE_LABELS[k] || k}>
                                    {STAGE_LABELS[k] || k}: {fmtExactDuration(v)}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="tabular">
                        <span className="row xs muted" style={{ gap: 6 }}>
                          <Users size={12} /> {r.speaker_count} · <FileText size={12} /> {fmtNumber(r.word_count)} so'z
                        </span>
                      </td>
                      <td className="tabular">{r.human_seconds > 0 ? `~${fmtExactDuration(r.human_seconds)}` : "—"}</td>
                      <td>
                        {r.human_speedup_x ? (
                          <div>
                            <span className="speed-badge">{r.human_speedup_x}× tez</span>
                            <div className="xs muted tabular" style={{ marginTop: 3 }}>
                              {r.realtime_x}× real vaqt
                            </div>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="tabular">
                        {r.human_speedup_x ? (
                          <div>
                            <b>{fmtExactDuration(r.time_saved_seconds)}</b>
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
