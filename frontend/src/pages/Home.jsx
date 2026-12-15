import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, AudioLines, BarChart3, Clock3, FileText, Mic, Upload } from "lucide-react";
import { useApp } from "../App.jsx";
import { greeting } from "../api.js";
import RecordingCard from "../components/RecordingCard.jsx";
import UploadSheet from "../components/UploadSheet.jsx";
import { DecoWave, EmptyArt } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";

export default function Home() {
  const { user, recordings, stats } = useApp();
  const { lang, t } = useI18n();
  const [upload, setUpload] = useState(false);
  const navigate = useNavigate();
  const recent = (recordings || []).slice(0, 4);
  const name = user.first_name || user.full_name;

  return (
    <main className="page page-wide">
      <div className="home-grid">
        <section className="hero home-hero">
          <div className="greet">
            <small>{greeting(new Date(), lang)},</small>
            <h1>{name}</h1>
          </div>

          <div className="mic-stage">
            <div className="mic-row">
              <DecoWave bars={11} seed={1.3} />
              <button className="mic-btn" onClick={() => navigate("/record")} aria-label={t("home.recAria")}>
                <Mic size={34} strokeWidth={1.8} />
              </button>
              <DecoWave bars={11} seed={2.1} />
            </div>
            <div className="mic-hint">{t("home.recHint")}</div>
          </div>

          <div className="hero-actions">
            <button className="btn btn-light hero-upload" onClick={() => setUpload(true)}>
              <Upload size={17} /> {t("home.uploadBtn")}
            </button>
          </div>

          <div className="activity glass">
            <div className="activity-head">
              <BarChart3 size={16} /> {t("home.weekly")}
              <div className="spacer" />
              <Link to="/stats" className="link" style={{ fontSize: 13, fontWeight: 600, color: "var(--green-800)", display: "inline-flex", alignItems: "center", gap: 4 }}>
                {t("home.statsLink")} <ArrowRight size={14} />
              </Link>
            </div>
            <div className="tiles">
              <div className="tile">
                <div className="tile-ic">
                  <AudioLines size={16} />
                </div>
                <b className="tabular">{stats?.week.recordings ?? "–"}</b>
                <span>{t("home.tileRec")}</span>
              </div>
              <div className="tile">
                <div className="tile-ic">
                  <Clock3 size={16} />
                </div>
                <b className="tabular">{stats ? `${stats.week.minutes}` : "–"}</b>
                <span>{t("home.tileMin")}</span>
              </div>
              <div className="tile">
                <div className="tile-ic">
                  <FileText size={16} />
                </div>
                <b className="tabular">{stats?.week.protocols ?? "–"}</b>
                <span>{t("home.tileProto")}</span>
              </div>
            </div>
          </div>
        </section>

        <div className="side-col">
          <section className="card card-pad">
            <div className="card-title">{t("home.howTitle")}</div>
            <div className="steps">
              <div className="step">
                <span className="step-n">1</span>
                <div>
                  <b>{t("home.step1Title")}</b>
                  <span>{t("home.step1Text")}</span>
                </div>
              </div>
              <div className="step">
                <span className="step-n">2</span>
                <div>
                  <b>{t("home.step2Title")}</b>
                  <span>{t("home.step2Text")}</span>
                </div>
              </div>
              <div className="step">
                <span className="step-n">3</span>
                <div>
                  <b>{t("home.step3Title")}</b>
                  <span>{t("home.step3Text")}</span>
                </div>
              </div>
              <div className="step">
                <span className="step-n">4</span>
                <div>
                  <b>{t("home.step4Title")}</b>
                  <span>{t("home.step4Text")}</span>
                </div>
              </div>
            </div>
          </section>

          <section>
            <div className="section-title" style={{ marginTop: 6 }}>
              <h2>{t("home.recent")}</h2>
              {recordings?.length > 0 && (
                <Link to="/recordings" className="link">
                  {t("home.all")} <ArrowRight size={15} />
                </Link>
              )}
            </div>
            {recordings === null ? (
              <div className="card card-pad muted">{t("common.loading")}</div>
            ) : recent.length === 0 ? (
              <div className="card empty">
                <EmptyArt />
                <h3>{t("home.emptyTitle")}</h3>
                <p>{t("home.emptyText")}</p>
              </div>
            ) : (
              <div className="rec-list">
                {recent.map((r) => (
                  <RecordingCard key={r.id} rec={r} compact />
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
      {upload && <UploadSheet onClose={() => setUpload(false)} />}
    </main>
  );
}
