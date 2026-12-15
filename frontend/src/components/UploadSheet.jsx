import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { FileAudio, UploadCloud } from "lucide-react";
import { useApp } from "../App.jsx";
import { getLangLabels, getPrefs, uploadRecording } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Sheet } from "./ui.jsx";

const ACCEPT = "audio/*,video/mp4,video/webm,.amr,.opus,.m4a,.wma,.3gp";

export function MetaFields({ form, setForm }) {
  const { lang, t } = useI18n();
  const langLabels = getLangLabels(lang);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  return (
    <div className="stack">
      <label className="field">
        <span>{t("meta.title")}</span>
        <input className="input" value={form.title} onChange={set("title")} placeholder={t("meta.titlePh")} />
      </label>
      <div className="grid-2">
        <label className="field">
          <span>{t("meta.caseNum")}</span>
          <input className="input" value={form.case_number} onChange={set("case_number")} placeholder="2-1234/2026" />
        </label>
        <label className="field">
          <span>{t("meta.date")}</span>
          <input className="input" type="date" value={form.hearing_date} onChange={set("hearing_date")} />
        </label>
      </div>
      <label className="field">
        <span>{t("meta.court")}</span>
        <input className="input" value={form.court_name} onChange={set("court_name")} placeholder={t("meta.courtPh")} />
      </label>
      <div className="grid-2">
        <label className="field">
          <span>{t("meta.lang")}</span>
          <select className="select" value={form.language} onChange={set("language")}>
            {Object.entries(langLabels).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>
            {t("meta.speakers")} <small>· {t("common.optional")}</small>
          </span>
          <input className="input" type="number" min="1" max="12" value={form.num_speakers} onChange={set("num_speakers")} placeholder={t("common.auto")} />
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
  const { t } = useI18n();

  const pick = (f) => {
    if (!f) return;
    setFile(f);
    setError("");
    if (!form.title) setForm((x) => ({ ...x, title: f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ") }));
  };

  const submit = async () => {
    if (!file) return setError(t("upload.needFile"));
    setError("");
    setProgress(0);
    try {
      const rec = await uploadRecording(buildFormData(file, form), setProgress);
      refresh();
      notify(t("upload.queued"));
      onClose();
      navigate(`/r/${rec.id}`);
    } catch (e) {
      setError(e.message);
      setProgress(null);
    }
  };

  return (
    <Sheet
      title={t("upload.title")}
      onClose={progress === null ? onClose : undefined}
      footer={
        <div className="sheet-actions">
          <button className="btn btn-soft" onClick={onClose} disabled={progress !== null}>
            {t("common.cancel")}
          </button>
          <button className="btn btn-dark" onClick={submit} disabled={!file || progress !== null}>
            {progress !== null ? t("upload.uploading", { pct: progress }) : t("upload.submit")}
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
              <div className="muted small">{t("upload.otherFile", { mb: (file.size / 1024 / 1024).toFixed(1) })}</div>
            </>
          ) : (
            <>
              <div className="dz-title">{t("upload.dropTitle")}</div>
              <div className="muted small">{t("upload.dropSub")}</div>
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
