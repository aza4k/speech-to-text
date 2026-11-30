import { useCallback, useEffect, useRef, useState } from "react";
import { Pause, Play, RotateCcw, RotateCw } from "lucide-react";
import { fmtTime } from "../api.js";
import { drawBars, useResizeRedraw } from "./ui.jsx";

const RATES = [0.75, 1, 1.25, 1.5, 2];

/** Yashil pleyer kartasi: to'lqin shakli (peaks), gapiruvchilar chizig'i, qidiruv belgilari. */
export default function Player({ audioRef, src, duration, peaks, utterances, speakerMap, hits, onUserAction, children }) {
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState(1);
  const [dur, setDur] = useState(duration || 0);
  const [hover, setHover] = useState(null);
  const canvas = useRef(null);
  const wrap = useRef(null);
  const total = dur || duration || 1;

  useEffect(() => {
    const a = audioRef.current;
    if (!a) return;
    const onTime = () => setT(a.currentTime);
    const onPlay = () => setPlaying(true);
    const onPause = () => setPlaying(false);
    const onMeta = () => isFinite(a.duration) && a.duration > 0 && setDur(a.duration);
    a.addEventListener("timeupdate", onTime);
    a.addEventListener("seeked", onTime);
    a.addEventListener("play", onPlay);
    a.addEventListener("pause", onPause);
    a.addEventListener("loadedmetadata", onMeta);
    return () => {
      a.removeEventListener("timeupdate", onTime);
      a.removeEventListener("seeked", onTime);
      a.removeEventListener("play", onPlay);
      a.removeEventListener("pause", onPause);
      a.removeEventListener("loadedmetadata", onMeta);
    };
  }, [audioRef]);

  useEffect(() => {
    if (audioRef.current) audioRef.current.playbackRate = rate;
  }, [rate, audioRef]);

  const redraw = useCallback(() => drawBars(canvas.current, peaks, { progress: t / total, bar: 2.5, gap: 2 }), [peaks, t, total]);
  useResizeRedraw(canvas, redraw);
  useEffect(redraw, [redraw]);

  const posFromEvent = (e) => {
    const r = wrap.current.getBoundingClientRect();
    return { x: e.clientX - r.left, t: Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1) * total };
  };
  const jump = (sec) => {
    onUserAction?.();
    audioRef.current.currentTime = Math.min(Math.max(sec, 0), total);
  };
  const toggle = () => {
    const a = audioRef.current;
    onUserAction?.();
    a.paused ? a.play().catch(() => {}) : a.pause();
  };

  return (
    <div className="player-card">
      <audio ref={audioRef} src={src} preload="auto" />
      <div className="player-row">
        <button className="skip-btn" onClick={() => jump(t - 5)} aria-label="5 soniya orqaga" title="5 soniya orqaga (Alt + ←)">
          <RotateCcw size={17} />
        </button>
        <button className="play-btn" onClick={toggle} aria-label={playing ? "Pauza" : "Ijro"} title="Ijro / pauza (Space)">
          {playing ? <Pause size={22} fill="currentColor" /> : <Play size={22} fill="currentColor" style={{ marginLeft: 3 }} />}
        </button>
        <button className="skip-btn" onClick={() => jump(t + 5)} aria-label="5 soniya oldinga" title="5 soniya oldinga (Alt + →)">
          <RotateCw size={17} />
        </button>
        <span className="time" style={{ marginLeft: 6 }}>
          {fmtTime(t, total >= 3600)} <span>/ {fmtTime(total, total >= 3600)}</span>
        </span>
        <div className="spacer" />
        <select className="rate-pill" value={rate} onChange={(e) => setRate(Number(e.target.value))} aria-label="Ijro tezligi">
          {RATES.map((r) => (
            <option key={r} value={r}>
              {r}×
            </option>
          ))}
        </select>
      </div>

      <div
        className="wave-wrap"
        ref={wrap}
        onClick={(e) => jump(posFromEvent(e).t)}
        onMouseMove={(e) => setHover(posFromEvent(e))}
        onMouseLeave={() => setHover(null)}
      >
        <canvas ref={canvas} />
        {hover && (
          <div className="wave-hover" style={{ left: hover.x }}>
            {fmtTime(hover.t)}
          </div>
        )}
      </div>
      <div className="spk-strip" aria-hidden="true">
        {utterances.map((u) => (
          <i
            key={u.id}
            style={{
              left: `${(100 * u.start) / total}%`,
              width: `${Math.max((100 * (u.end - u.start)) / total, 0.25)}%`,
              background: speakerMap[u.speaker]?.color || "#94a3b8",
            }}
          />
        ))}
        {hits.map((h, i) => (
          <i key={"h" + i} className="hit" style={{ left: `${(100 * h) / total}%` }} />
        ))}
      </div>
      {children}
    </div>
  );
}
