import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, AudioLines, BarChart3, Clock3, FileText, Mic, Upload } from "lucide-react";
import { useApp } from "../App.jsx";
import { greeting } from "../api.js";
import RecordingCard from "../components/RecordingCard.jsx";
import UploadSheet from "../components/UploadSheet.jsx";
import { DecoWave, EmptyArt } from "../components/ui.jsx";

export default function Home() {
  const { user, recordings, stats } = useApp();
  const [upload, setUpload] = useState(false);
  const navigate = useNavigate();
  const recent = (recordings || []).slice(0, 4);
  const name = user.first_name || user.full_name;

  return (
    <main className="page page-wide">
      <div className="home-grid">
        <section className="hero home-hero">
          <div className="greet">
            <small>{greeting()},</small>
            <h1>{name}</h1>
          </div>

          <div className="mic-stage">
            <div className="mic-row">
              <DecoWave bars={11} seed={1.3} />
              <button className="mic-btn" onClick={() => navigate("/record")} aria-label="Yozib olishni boshlash">
                <Mic size={34} strokeWidth={1.8} />
              </button>
              <DecoWave bars={11} seed={2.1} />
            </div>
            <div className="mic-hint">Majlisni yozib olish uchun bosing</div>
          </div>

          <div className="hero-actions">
            <button className="btn btn-light hero-upload" onClick={() => setUpload(true)}>
              <Upload size={17} /> Tayyor faylni yuklash
            </button>
          </div>

          <div className="activity glass">
            <div className="activity-head">
              <BarChart3 size={16} /> Haftalik faollik
              <div className="spacer" />
              <Link to="/stats" className="link" style={{ fontSize: 13, fontWeight: 600, color: "var(--green-800)", display: "inline-flex", alignItems: "center", gap: 4 }}>
                Statistika <ArrowRight size={14} />
              </Link>
            </div>
            <div className="tiles">
              <div className="tile">
                <div className="tile-ic">
                  <AudioLines size={16} />
                </div>
                <b className="tabular">{stats?.week.recordings ?? "–"}</b>
                <span>Yozuv</span>
              </div>
              <div className="tile">
                <div className="tile-ic">
                  <Clock3 size={16} />
                </div>
                <b className="tabular">{stats ? `${stats.week.minutes}` : "–"}</b>
                <span>Daqiqa</span>
              </div>
              <div className="tile">
                <div className="tile-ic">
                  <FileText size={16} />
                </div>
                <b className="tabular">{stats?.week.protocols ?? "–"}</b>
                <span>Bayonnoma</span>
              </div>
            </div>
          </div>
        </section>

        <div className="side-col">
          <section className="card card-pad">
            <div className="card-title">Qanday ishlaydi</div>
            <div className="steps">
              <div className="step">
                <span className="step-n">1</span>
                <div>
                  <b>Yozib oling yoki yuklang</b>
                  <span>Majlisni shu yerda yozing yoki diktofondagi faylni yuklang.</span>
                </div>
              </div>
              <div className="step">
                <span className="step-n">2</span>
                <div>
                  <b>Matn va gapiruvchilar</b>
                  <span>Har bir gap muallifi va audiodagi vaqti bilan matnga aylanadi.</span>
                </div>
              </div>
              <div className="step">
                <span className="step-n">3</span>
                <div>
                  <b>Tekshiring va tuzating</b>
                  <span>Ism, raqam yoki vaqtni qidiring — jumla asl yozuvdan eshittiriladi.</span>
                </div>
              </div>
              <div className="step">
                <span className="step-n">4</span>
                <div>
                  <b>Bayonnoma loyihasi</b>
                  <span>Tekshirilgan matnni Word hujjati sifatida yuklab oling.</span>
                </div>
              </div>
            </div>
          </section>

          <section>
            <div className="section-title" style={{ marginTop: 6 }}>
              <h2>So'nggi yozuvlar</h2>
              {recordings?.length > 0 && (
                <Link to="/recordings" className="link">
                  Barchasi <ArrowRight size={15} />
                </Link>
              )}
            </div>
            {recordings === null ? (
              <div className="card card-pad muted">Yuklanmoqda…</div>
            ) : recent.length === 0 ? (
              <div className="card empty">
                <EmptyArt />
                <h3>Hali yozuv yo'q</h3>
                <p>Birinchi majlisni yozib oling yoki audio faylni yuklang.</p>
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
