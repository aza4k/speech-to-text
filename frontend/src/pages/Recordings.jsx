import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Mic, Search, Upload, X } from "lucide-react";
import { useApp } from "../App.jsx";
import RecordingCard from "../components/RecordingCard.jsx";
import UploadSheet from "../components/UploadSheet.jsx";
import { EmptyArt } from "../components/ui.jsx";

const FILTERS = [
  ["all", "Hammasi"],
  ["done", "Tayyor"],
  ["active", "Jarayonda"],
  ["error", "Xatolik"],
];

export default function RecordingsPage() {
  const { recordings } = useApp();
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState("all");
  const [upload, setUpload] = useState(false);
  const navigate = useNavigate();

  const items = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (recordings || []).filter((r) => {
      if (filter === "done" && r.status !== "done") return false;
      if (filter === "active" && !(r.status === "pending" || r.status === "processing")) return false;
      if (filter === "error" && r.status !== "error") return false;
      if (!needle) return true;
      return [r.title, r.case_number, r.court_name].some((v) => (v || "").toLowerCase().includes(needle));
    });
  }, [recordings, q, filter]);

  const counts = useMemo(() => {
    const c = { all: 0, done: 0, active: 0, error: 0 };
    for (const r of recordings || []) {
      c.all++;
      if (r.status === "done") c.done++;
      else if (r.status === "error") c.error++;
      else c.active++;
    }
    return c;
  }, [recordings]);

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>Yozuvlar</h1>
          <p>Barcha sud majlisi yozuvlari, ularning holati va tekshiruv jarayoni.</p>
        </div>
        <div className="spacer" />
        <button className="btn btn-light" onClick={() => setUpload(true)}>
          <Upload size={17} /> Yuklash
        </button>
        <button className="btn btn-dark" onClick={() => navigate("/record")}>
          <Mic size={17} /> Yozib olish
        </button>
      </div>

      <div className="toolbar">
        <div className="search-input">
          <Search size={18} />
          <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Nomi, ish raqami yoki sud bo'yicha" />
          {q && (
            <button className="tool clear" onClick={() => setQ("")} aria-label="Tozalash">
              <X size={16} />
            </button>
          )}
        </div>
        <div className="segmented" role="tablist">
          {FILTERS.map(([k, label]) => (
            <button key={k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)} role="tab" aria-selected={filter === k}>
              {label}
              {counts[k] > 0 && <span className="faint"> {counts[k]}</span>}
            </button>
          ))}
        </div>
      </div>

      {recordings === null ? (
        <div className="card card-pad muted">Yuklanmoqda…</div>
      ) : items.length === 0 ? (
        <div className="card empty">
          <EmptyArt />
          {recordings.length === 0 ? (
            <>
              <h3>Hali yozuv yo'q</h3>
              <p>Majlisni shu yerda yozib oling yoki tayyor audio faylni yuklang — matn avtomatik tayyorlanadi.</p>
              <div className="row" style={{ justifyContent: "center" }}>
                <button className="btn btn-light" onClick={() => setUpload(true)}>
                  <Upload size={17} /> Fayl yuklash
                </button>
                <button className="btn btn-dark" onClick={() => navigate("/record")}>
                  <Mic size={17} /> Yozib olish
                </button>
              </div>
            </>
          ) : (
            <>
              <h3>Hech narsa topilmadi</h3>
              <p>Qidiruv so'zini yoki filtrni o'zgartirib ko'ring.</p>
            </>
          )}
        </div>
      ) : (
        <div className="rec-list">
          {items.map((r) => (
            <RecordingCard key={r.id} rec={r} />
          ))}
        </div>
      )}
      {upload && <UploadSheet onClose={() => setUpload(false)} />}
    </main>
  );
}
