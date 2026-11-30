import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { FileAudio, UploadCloud } from "lucide-react";
import { useApp } from "../App.jsx";
import { getPrefs, LANG_LABELS, uploadRecording } from "../api.js";
import { Sheet } from "./ui.jsx";

const ACCEPT = "audio/*,video/mp4,video/webm,.amr,.opus,.m4a,.wma,.3gp";

/** Majlis rekvizitlari maydonlari — yuklash va yozib olishdan keyin bir xil */
export function MetaFields({ form, setForm }) {
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  return (
    <div className="stack">
      <label className="field">
        <span>Nomi</span>
        <input className="input" value={form.title} onChange={set("title")} placeholder="Masalan: Fuqarolik ishi bo'yicha majlis" />
      </label>
      <div className="grid-2">
        <label className="field">
          <span>Ish raqami</span>
          <input className="input" value={form.case_number} onChange={set("case_number")} placeholder="2-1234/2026" />
        </label>
        <label className="field">
          <span>Majlis sanasi</span>
          <input className="input" type="date" value={form.hearing_date} onChange={set("hearing_date")} />
        </label>
      </div>
      <label className="field">
        <span>Sud nomi</span>
        <input className="input" value={form.court_name} onChange={set("court_name")} placeholder="Nukus shahar fuqarolik ishlari sudi" />
      </label>
      <div className="grid-2">
        <label className="field">
          <span>Majlis tili</span>
          <select className="select" value={form.language} onChange={set("language")}>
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
          <input className="input" type="number" min="1" max="12" value={form.num_speakers} onChange={set("num_speakers")} placeholder="Avtomatik" />
        </label>
      </div>
    </div>
  );
}

export function emptyMeta(title = "") {
  const p = getPrefs();
  return {
    title,
    case_number: "",
    court_name: "",
    hearing_date: new Date().toISOString().slice(0, 10),
    language: p.language,
    num_speakers: p.numSpeakers,
  };
}

export function buildFormData(file, form, filename) {
  const fd = new FormData();
  fd.append("file", file, filename || file.name);
  for (const [k, v] of Object.entries(form)) if (v !== "" && v !== null && v !== undefined) fd.append(k, v);
  return fd;
}

export default function UploadSheet({ onClose }) {
  const [file, setFile] = useState(null);
  const [form, setForm] = useState(() => emptyMeta());
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState("");
  const [drag, setDrag] = useState(false);
  const input = useRef();
  const navigate = useNavigate();
  const { refresh, notify } = useApp();

  const pick = (f) => {
    if (!f) return;
    setFile(f);
    setError("");
    if (!form.title) setForm((x) => ({ ...x, title: f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ") }));
  };

  const submit = async () => {
    if (!file) return setError("Audio faylni tanlang.");
    setError("");
    setProgress(0);
    try {
      const rec = await uploadRecording(buildFormData(file, form), setProgress);
      refresh();
      notify("Yozuv yuklandi va navbatga qo'yildi");
      onClose();
      navigate(`/r/${rec.id}`);
    } catch (e) {
      setError(e.message);
      setProgress(null);
    }
  };

  return (
    <Sheet
      title="Audio yuklash"
      onClose={progress === null ? onClose : undefined}
      footer={
        <div className="sheet-actions">
          <button className="btn btn-soft" onClick={onClose} disabled={progress !== null}>
            Bekor qilish
          </button>
          <button className="btn btn-dark" onClick={submit} disabled={!file || progress !== null}>
            {progress !== null ? `Yuklanmoqda · ${progress}%` : "Yuklash"}
          </button>
        </div>
      }
    >
      <div className="stack">
        <div
          className={`dropzone ${drag ? "drag" : ""} ${file ? "has-file" : ""}`}
          onClick={() => input.current.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            pick(e.dataTransfer.files[0]);
          }}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current.click()}
        >
          <input ref={input} type="file" accept={ACCEPT} hidden onChange={(e) => pick(e.target.files[0])} />
          <div className="dz-ic">{file ? <FileAudio size={22} /> : <UploadCloud size={22} />}</div>
          {file ? (
            <>
              <div className="dz-title">{file.name}</div>
              <div className="muted small">{(file.size / 1024 / 1024).toFixed(1)} MB · boshqa fayl tanlash uchun bosing</div>
            </>
          ) : (
            <>
              <div className="dz-title">Faylni shu yerga tashlang yoki tanlang</div>
              <div className="muted small">WAV, MP3, M4A, OGG, OPUS, FLAC, AMR yoki MP4 · 500 MB gacha</div>
            </>
          )}
        </div>
        {progress !== null && (
          <div className="bar">
            <i style={{ width: `${progress}%` }} />
          </div>
        )}
        <MetaFields form={form} setForm={setForm} />
        {error && <div className="form-error">{error}</div>}
      </div>
    </Sheet>
  );
}
