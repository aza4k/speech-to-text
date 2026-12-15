import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertCircle, AudioLines, CalendarDays, Clock3, Hash, Loader2, MoreHorizontal, RotateCcw, Trash2, Users } from "lucide-react";
import { useApp } from "../App.jsx";
import { api, fmtDate, fmtDuration, fmtRelative } from "../api.js";
import { translateStage, useI18n } from "../i18n.jsx";
import { StatusChip } from "./ui.jsx";

export default function RecordingCard({ rec, compact }) {
  const navigate = useNavigate();
  const { refresh, notify } = useApp();
  const { lang, t } = useI18n();
  const [menu, setMenu] = useState(false);
  const menuRef = useRef();

  const verifiedPct = rec.utterance_count ? Math.round((100 * rec.verified_count) / rec.utterance_count) : 0;

  const remove = async (e) => {
    e.stopPropagation();
    setMenu(false);
    if (!confirm(t("card.confirmDelete", { title: rec.title }))) return;
    try {
      await api(`/api/recordings/${rec.id}/`, { method: "DELETE" });
      notify(t("card.deleted"));
      refresh();
    } catch (err) {
      alert(err.message);
    }
  };

  const retry = async (e) => {
    e.stopPropagation();
    setMenu(false);
    try {
      await api(`/api/recordings/${rec.id}/reprocess/`, { method: "POST", body: {} });
      notify(t("card.requeued"));
      refresh();
    } catch (err) {
      alert(err.message);
    }
  };

  return (
    <div className="rec-card" onClick={() => navigate(`/r/${rec.id}`)} role="link" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && navigate(`/r/${rec.id}`)}>
      <div className={`rec-ic ${rec.status}`}>
        {rec.status === "done" ? <AudioLines size={22} /> : rec.status === "error" ? <AlertCircle size={22} /> : <Loader2 size={22} className="spin" />}
      </div>
      <div style={{ minWidth: 0 }}>
        <div className="rec-title">{rec.title}</div>
        <div className="rec-meta">
          {rec.case_number && (
            <span>
              <Hash size={13} /> {rec.case_number}
            </span>
          )}
          {rec.hearing_date ? (
            <span>
              <CalendarDays size={13} /> {fmtDate(rec.hearing_date, lang)}
            </span>
          ) : (
            <span>{fmtRelative(rec.created_at, lang)}</span>
          )}
          {rec.duration > 0 && (
            <span>
              <Clock3 size={13} /> {fmtDuration(rec.duration, lang)}
            </span>
          )}
          {!compact && rec.speaker_count > 0 && (
            <span>
              <Users size={13} /> {t("card.speakersCount", { n: rec.speaker_count })}
            </span>
          )}
        </div>
        {rec.status === "processing" && (
          <div className="rec-progress">
            <div className="bar thin">
              <i style={{ width: `${rec.progress}%` }} />
            </div>
            <span className="xs muted nowrap">{translateStage(rec.stage, lang)}</span>
          </div>
        )}
        {rec.status === "done" && !compact && rec.utterance_count > 0 && (
          <div className="rec-progress">
            <div className="bar thin">
              <i style={{ width: `${verifiedPct}%` }} />
            </div>
            <span className="xs muted nowrap">
              {t("card.verifiedOf", { v: rec.verified_count, t: rec.utterance_count })}
            </span>
          </div>
        )}
        {rec.status === "error" && !compact && <div className="xs" style={{ color: "var(--danger)", marginTop: 6 }}>{rec.error}</div>}
      </div>
      <div className="rec-side">
        <StatusChip status={rec.status} progress={rec.progress} />
        {!compact && (
          <div className="popover-wrap" ref={menuRef}>
            <button
              className="tool"
              aria-label={t("common.actions")}
              onClick={(e) => {
                e.stopPropagation();
                setMenu((v) => !v);
              }}
              onBlur={(e) => !menuRef.current.contains(e.relatedTarget) && setMenu(false)}
            >
              <MoreHorizontal size={18} />
            </button>
            {menu && (
              <div className="popover menu" onClick={(e) => e.stopPropagation()}>
                {rec.status === "error" && (
                  <button onClick={retry}>
                    <RotateCcw size={16} /> {t("common.reprocess")}
                  </button>
                )}
                <button onClick={remove} className="btn-danger" disabled={rec.status === "processing"}>
                  <Trash2 size={16} /> {t("common.delete")}
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
