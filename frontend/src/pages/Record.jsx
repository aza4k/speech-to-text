import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Captions, ChevronDown, ChevronLeft, Lock, Mic, Pause, Play, Square, Upload } from "lucide-react";
import { useApp } from "../App.jsx";
import { fmtTime, uploadRecording } from "../api.js";
import { buildFormData, emptyMeta, MetaFields } from "../components/UploadSheet.jsx";
import { Brand, drawBars, Sheet, useResizeRedraw } from "../components/ui.jsx";
import { LangSwitch, useI18n } from "../i18n.jsx";
import { LiveTranscriber } from "../live.js";

const MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
const extFor = (mime = "") => (mime.includes("ogg") ? "ogg" : mime.includes("mp4") ? "m4a" : "webm");

function pickMime() {
  if (typeof MediaRecorder === "undefined") return "";
  return MIME_CANDIDATES.find((m) => MediaRecorder.isTypeSupported?.(m)) || "";
}

export default function Record() {
  const navigate = useNavigate();
  const { t } = useI18n();
  const secure = window.isSecureContext && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined";
  const [state, setState] = useState("idle");
  const [devices, setDevices] = useState([]);
  const [deviceId, setDeviceId] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);

  const streamRef = useRef(null);
  const recRef = useRef(null);
  const chunksRef = useRef([]);
  const ctxRef = useRef(null);
  const analyserRef = useRef(null);
  const levelsRef = useRef([]);
  const clockRef = useRef({ acc: 0, since: 0 });
  const canvasRef = useRef(null);
  const wakeRef = useRef(null);
  const fileInput = useRef(null);
  const liveRef = useRef(null);
  const [liveOn, setLiveOn] = useState(() => localStorage.getItem("aip.live") !== "0");
  const [liveData, setLiveData] = useState(null);
  const [liveError, setLiveError] = useState("");
  const toggleLive = () => {
    localStorage.setItem("aip.live", liveOn ? "0" : "1");
    setLiveOn(!liveOn);
  };

  const loadDevices = useCallback(async () => {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    const list = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput");
    setDevices(list);
  }, []);
  useEffect(() => {
    loadDevices();
  }, [loadDevices]);

  const now = () => performance.now();
  const currentElapsed = () => {
    const c = clockRef.current;
    return (c.acc + (c.since ? now() - c.since : 0)) / 1000;
  };

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    const g = canvas.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const bar = 3;
    const gap = 3;
    const head = Math.round(w * 0.62);
    const n = Math.floor(head / (bar + gap));
    const lv = levelsRef.current;
    for (let i = 0; i < n; i++) {
      const v = lv[lv.length - n + i];
      if (v === undefined) continue;
      const bh = Math.max(3, v * h * 0.95);
      const x = head - (n - i) * (bar + gap);
      g.fillStyle = `rgba(255,255,255,${0.55 + 0.45 * (i / n)})`;
      g.fillRect(x, (h - bh) / 2, bar, bh);
    }
    g.fillStyle = "rgba(255,255,255,.28)";
    for (let x = head + 8; x < w; x += bar + gap) g.fillRect(x, h / 2 - 9, 2, 18);
    g.fillStyle = "#fff";
    g.fillRect(head, 4, 2, h - 8);
  }, []);
  useResizeRedraw(canvasRef, draw);

  useEffect(() => {
    if (state !== "recording" && state !== "paused") return;
    let raf;
    let last = 0;
    const buf = new Float32Array(2048);
    const loop = (tm) => {
      if (tm - last > 60) {
        last = tm;
        if (state === "recording" && analyserRef.current) {
          analyserRef.current.getFloatTimeDomainData(buf);
          let sum = 0;
          for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
          const rms = Math.sqrt(sum / buf.length);
          levelsRef.current.push(Math.min(1, Math.pow(rms * 4.5, 0.75)));
          if (levelsRef.current.length > 20000) levelsRef.current.splice(0, 5000);
        }
        setElapsed(currentElapsed());
        draw();
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [state, draw]);

  useEffect(() => {
    if (state !== "recording" && state !== "paused") return;
    const h = (e) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [state]);

  const cleanup = () => {
    streamRef.current?.getTracks().forEach((tr) => tr.stop());
    streamRef.current = null;
    ctxRef.current?.close().catch(() => {});
    ctxRef.current = null;
    wakeRef.current?.release?.().catch(() => {});
    wakeRef.current = null;
  };
  useEffect(() => () => cleanup(), []);
  useEffect(() => () => liveRef.current?.dispose(), []);

  const start = async () => {
    setError("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { deviceId: deviceId ? { exact: deviceId } : undefined, echoCancellation: false, noiseSuppression: true, autoGainControl: true },
      });
      streamRef.current = stream;
      loadDevices();
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 2048;
      const source = ctx.createMediaStreamSource(stream);
      source.connect(analyser);
      ctxRef.current = ctx;
      analyserRef.current = analyser;

      liveRef.current?.dispose();
      liveRef.current = null;
      setLiveData(null);
      setLiveError("");
      if (liveOn) {
        const lt = new LiveTranscriber({ onUpdate: setLiveData });
        liveRef.current = lt;
        lt.start(ctx, source).catch(() => setLiveError(t("rec.liveFail")));
      }

      const mime = pickMime();
      const rec = new MediaRecorder(stream, mime ? { mimeType: mime, audioBitsPerSecond: 64000 } : undefined);
      chunksRef.current = [];
      rec.ondataavailable = (e) => e.data.size && chunksRef.current.push(e.data);
      rec.onstop = () => {
        const type = rec.mimeType || mime || "audio/webm";
        const blob = new Blob(chunksRef.current, { type });
        const stamp = new Date().toISOString().slice(0, 16).replace("T", "_").replace(":", "-");
        const file = new File([blob], `majlis_${stamp}.${extFor(type)}`, { type });
        setResult({ file, url: URL.createObjectURL(blob), peaks: compress(levelsRef.current), duration: currentElapsed() });
        setState("review");
        cleanup();
      };
      rec.start(1000);
      recRef.current = rec;
      levelsRef.current = [];
      clockRef.current = { acc: 0, since: now() };
      setElapsed(0);
      setState("recording");
      try {
        wakeRef.current = await navigator.wakeLock?.request("screen");
      } catch {}
    } catch (e) {
      cleanup();
      setError(
        e.name === "NotAllowedError"
          ? t("rec.errDenied")
          : e.name === "NotFoundError"
            ? t("rec.errNotFound")
            : t("rec.errOther", { msg: e.message })
      );
    }
  };

  const pause = () => {
    const r = recRef.current;
    if (!r) return;
    const c = clockRef.current;
    if (state === "recording") {
      r.pause();
      liveRef.current?.pause();
      c.acc += now() - c.since;
      c.since = 0;
      setState("paused");
    } else {
      r.resume();
      liveRef.current?.resume();
      c.since = now();
      setState("recording");
    }
  };

  const stop = () => {
    const c = clockRef.current;
    if (c.since) {
      c.acc += now() - c.since;
      c.since = 0;
    }
    liveRef.current?.stop();
    recRef.current?.stop();
  };

  const back = () => {
    if ((state === "recording" || state === "paused") && !confirm(t("rec.confirmBack"))) return;
    if (state === "recording" || state === "paused") {
      recRef.current.onstop = null;
      recRef.current.stop();
      cleanup();
    }
    liveRef.current?.dispose();
    navigate(-1);
  };

  const pickFile = (f) => {
    if (!f) return;
    setResult({ file: f, url: URL.createObjectURL(f), peaks: null, duration: null });
    setState("review");
  };

  const discard = () => {
    if (result?.url) URL.revokeObjectURL(result.url);
    setResult(null);
    setElapsed(0);
    levelsRef.current = [];
    setState("idle");
  };

  const live = state === "recording" || state === "paused";

  return (
    <div className="recorder">
      <div className="rec-top">
        <button className="icon-btn glass" onClick={back} aria-label={t("common.back")}>
          <ChevronLeft size={20} />
        </button>
        <Brand />
        <LangSwitch glass />
      </div>

      {secure && (
        <label className="mic-pill">
          <Mic size={15} />
          <select value={deviceId} onChange={(e) => setDeviceId(e.target.value)} disabled={live} aria-label={t("rec.mic")}>
            <option value="">{t("rec.defaultMic")}</option>
            {devices
              .filter((d) => d.deviceId && d.deviceId !== "default")
              .map((d, i) => (
                <option key={d.deviceId} value={d.deviceId}>
                  {d.label || t("rec.micNth", { n: i + 1 })}
                </option>
              ))}
          </select>
          <ChevronDown size={15} className="chev" />
        </label>
      )}

      <h1 className="rec-headline">
        <span className="spark">
          <Mic size={17} />
        </span>
        {t("rec.headlinePre")}
        <mark>{t("rec.headlineMark")}</mark>
      </h1>

      {live ? (
        <>
          <div className={`rec-state ${state === "recording" ? "live" : "paused"}`}>
            <i /> {state === "recording" ? t("rec.live") : t("rec.paused")}
          </div>
          <div className="rec-timer">{fmtTime(elapsed)}</div>
          {liveOn && <LiveTranscript data={liveData} error={liveError} />}
          <canvas ref={canvasRef} className="live-wave" />
          <div className="rec-controls">
            <button className="btn btn-glass" onClick={stop}>
              <Square size={16} fill="currentColor" /> {t("rec.stop")}
            </button>
            <button className="btn btn-glass" onClick={pause}>
              {state === "recording" ? (
                <>
                  <Pause size={16} fill="currentColor" /> {t("rec.pause")}
                </>
              ) : (
                <>
                  <Play size={16} fill="currentColor" /> {t("rec.resume")}
                </>
              )}
            </button>
          </div>
        </>
      ) : secure ? (
        <>
          <div className="rec-state" style={{ opacity: 0.7 }}>
            {t("rec.ready")}
          </div>
          <div className="rec-timer" style={{ opacity: 0.35 }}>
            00:00
          </div>
          <button className="rec-start" onClick={start} aria-label={t("rec.startAria")}>
            <i />
          </button>
          <div className="rec-start-hint">{t("rec.startHint")}</div>
          <button className={`live-toggle ${liveOn ? "on" : ""}`} onClick={toggleLive} aria-pressed={liveOn}>
            <Captions size={15} /> {t("rec.liveToggle", { state: liveOn ? t("rec.on") : t("rec.off") })}
          </button>
          {error && (
            <div className="notice error" style={{ marginTop: 16, maxWidth: 520 }}>
              {error}
            </div>
          )}
        </>
      ) : (
        <div className="rec-notice stack">
          <div className="notice warn">
            <Lock size={18} />
            <div>
              <b>{t("rec.httpsTitle")}</b>
              <div className="small" style={{ marginTop: 4 }}>
                {t("rec.httpsDesc")}
              </div>
            </div>
          </div>
          <button className="btn btn-dark btn-block" style={{ height: 54 }} onClick={() => fileInput.current.click()}>
            <Mic size={18} /> {t("rec.pickDict")}
          </button>
        </div>
      )}

      {state === "review" && liveOn && liveData?.segments?.length > 0 && <LiveTranscript data={liveData} error={liveError} />}
      {state === "review" && result && <ReviewSheet result={result} onDiscard={discard} />}
      {state === "idle" && secure && (
        <button className="btn btn-glass btn-sm" style={{ marginTop: 18 }} onClick={() => fileInput.current?.click()}>
          <Upload size={15} /> {t("rec.pickReady")}
        </button>
      )}
      <input
        ref={fileInput}
        type="file"
        accept="audio/*"
        hidden
        onChange={(e) => {
          pickFile(e.target.files[0]);
          e.target.value = "";
        }}
      />
    </div>
  );
}

const LANG_LABEL = { uz: "UZ", ru: "RU" };

function LiveTranscript({ data, error }) {
  const { t } = useI18n();
  const box = useRef(null);
  const segs = data?.segments || [];
  const partial = data?.partial || "";
  useEffect(() => {
    const el = box.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [segs.length, partial]);
  const lag = data ? Math.max(0, data.audio_seconds - data.processed_seconds) : 0;
  return (
    <div className="live-transcript" ref={box} aria-live="polite">
      {error ? (
        <div className="lt-muted">{error}</div>
      ) : !segs.length && !partial ? (
        <div className="lt-muted">{data ? t("rec.liveWait") : t("rec.liveConn")}</div>
      ) : (
        <>
          {segs.map((s, i) => (
            <p key={i}>
              <span className="lt-time">{fmtTime(s.s)}</span>
              <span className={`lt-lang ${s.lang}`}>{LANG_LABEL[s.lang] || s.lang}</span>
              {s.text}
            </p>
          ))}
          {partial && <p className="lt-partial">{partial}</p>}
        </>
      )}
      {data?.status === "finishing" && <div className="lt-muted">{t("rec.liveFinishing")}</div>}
      {lag > 6 && data?.status === "active" && <div className="lt-muted">{t("rec.liveLag", { sec: Math.round(lag) })}</div>}
    </div>
  );
}

function compress(levels, n = 600) {
  if (!levels.length) return [];
  const out = [];
  for (let i = 0; i < n; i++) {
    const a = Math.floor((i / n) * levels.length);
    const b = Math.max(a + 1, Math.floor(((i + 1) / n) * levels.length));
    let m = 0;
    for (let k = a; k < b && k < levels.length; k++) m = Math.max(m, levels[k]);
    out.push(m);
  }
  return out;
}

function ReviewSheet({ result, onDiscard }) {
  const navigate = useNavigate();
  const { refresh, notify } = useApp();
  const { lang, t } = useI18n();
  const [form, setForm] = useState(() =>
    emptyMeta(t("rec.defaultTitle", { date: new Date().toLocaleDateString(lang === "ru" ? "ru-RU" : lang === "en" ? "en-US" : "uz-UZ") }))
  );
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState("");
  const [playing, setPlaying] = useState(false);
  const [pos, setPos] = useState(0);
  const [dur, setDur] = useState(result.duration || 0);
  const audio = useRef();
  const canvas = useRef();

  const redraw = useCallback(() => {
    drawBars(canvas.current, result.peaks, { progress: dur ? pos / dur : 0, played: "#0f1513", rest: "rgba(15,21,19,.22)", bar: 2, gap: 2 });
  }, [result.peaks, pos, dur]);
  useResizeRedraw(canvas, redraw);
  useEffect(redraw, [redraw]);

  const save = async () => {
    setError("");
    setProgress(0);
    try {
      const rec = await uploadRecording(buildFormData(result.file, form), setProgress);
      URL.revokeObjectURL(result.url);
      refresh();
      notify(t("rec.saved"));
      navigate(`/r/${rec.id}`, { replace: true });
    } catch (e) {
      setError(e.message);
      setProgress(null);
    }
  };

  const cancel = () => {
    if (progress !== null) return;
    if (result.duration && !confirm(t("rec.confirmDiscard"))) return;
    onDiscard();
  };

  return (
    <Sheet
      title={t("rec.reviewTitle")}
      onClose={cancel}
      footer={
        <div className="sheet-actions">
          <button className="btn btn-soft" onClick={cancel} disabled={progress !== null}>
            {t("common.cancel")}
          </button>
          <button className="btn btn-dark" onClick={save} disabled={progress !== null}>
            {progress !== null ? t("upload.uploading", { pct: progress }) : t("common.save")}
          </button>
        </div>
      }
    >
      <div className="stack">
        <div className="mini-player">
          <button className="btn btn-light" onClick={() => (audio.current.paused ? audio.current.play() : audio.current.pause())} aria-label={t("rec.listenAria")}>
            {playing ? <Pause size={16} fill="currentColor" /> : <Play size={16} fill="currentColor" />}
          </button>
          {result.peaks ? <canvas ref={canvas} /> : <span className="muted small" style={{ flex: 1 }}>{result.file.name}</span>}
          <span className="dur">
            <i /> {fmtTime(playing || pos ? pos : dur, dur >= 3600)}
          </span>
          <audio
            ref={audio}
            src={result.url}
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
            onTimeUpdate={(e) => setPos(e.currentTarget.currentTime)}
            onLoadedMetadata={(e) => isFinite(e.currentTarget.duration) && setDur(e.currentTarget.duration)}
            onEnded={() => setPos(0)}
          />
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
