import { getUiLang } from "./i18n.jsx";

function getCookie(name) {
  const m = document.cookie.match(new RegExp("(^|;\\s*)" + name + "=([^;]*)"));
  return m ? decodeURIComponent(m[2]) : "";
}

export class ApiError extends Error {
  constructor(status, data) {
    const lang = getUiLang();
    const netMsg =
      lang === "ru"
        ? "Нет связи с сервером. Проверьте интернет."
        : lang === "en"
          ? "No connection to server. Check your internet."
          : "Server bilan aloqa yo'q. Internetni tekshiring.";
    const errMsg = lang === "ru" ? `Ошибка: ${status}` : lang === "en" ? `Error: ${status}` : `Xatolik: ${status}`;
    super(extractMessage(data) || (status === 0 ? netMsg : errMsg));
    this.status = status;
    this.data = data;
  }
}

function extractMessage(data) {
  if (!data) return "";
  if (typeof data === "string") return data.length < 200 ? data : "";
  if (data.detail) return data.detail;
  const parts = [];
  for (const v of Object.values(data)) parts.push(Array.isArray(v) ? v.join(" ") : String(v));
  return parts.join(" ");
}

let onUnauthorized = () => {};
export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

export async function ensureCsrf() {
  if (!getCookie("csrftoken")) await fetch("/api/auth/csrf/", { credentials: "same-origin" });
}

export async function api(path, { method = "GET", body, signal } = {}) {
  const headers = {};
  const opts = { method, credentials: "same-origin", headers, signal };
  if (method !== "GET") {
    await ensureCsrf();
    headers["X-CSRFToken"] = getCookie("csrftoken");
  }
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError(0, null);
  }
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (res.status === 401 || (res.status === 403 && /credentials|Authentication/i.test(data?.detail || ""))) {
    onUnauthorized();
  }
  if (!res.ok) throw new ApiError(res.status, data);
  return data;
}

export async function uploadRecording(formData, onProgress) {
  await ensureCsrf();
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/recordings/");
    xhr.withCredentials = true;
    xhr.setRequestHeader("X-CSRFToken", getCookie("csrftoken"));
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(Math.round((e.loaded / e.total) * 100));
    xhr.onload = () => {
      let data = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        data = xhr.responseText;
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new ApiError(xhr.status, data));
    };
    xhr.onerror = () => reject(new ApiError(0, null));
    xhr.send(formData);
  });
}

export function fmtTime(sec, withHours) {
  sec = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(s).padStart(2, "0");
  return h > 0 || withHours ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function fmtDuration(sec, lang = getUiLang()) {
  sec = Math.round(sec || 0);
  if (sec < 60) return `${sec} ${lang === "ru" ? "с" : "s"}`;
  const h = Math.floor(sec / 3600);
  const m = Math.round((sec % 3600) / 60);
  if (lang === "ru") return h ? `${h} ч ${m} мин` : `${m} мин`;
  if (lang === "en") return h ? `${h} h ${m} min` : `${m} min`;
  return h ? `${h} soat ${m} daq` : `${m} daq`;
}

export function fmtExactDuration(sec, lang = getUiLang()) {
  if (sec == null || sec <= 0) return "—";
  const uS = lang === "ru" ? "с" : "s";
  const uM = lang === "ru" ? "мин" : lang === "en" ? "min" : "daq";
  const uH = lang === "ru" ? "ч" : lang === "en" ? "h" : "soat";
  const n = Number(sec);
  if (n < 60) {
    return `${Number.isInteger(n) ? n : Number(n.toFixed(1))} ${uS}`;
  }
  const total = Math.round(n);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return m ? `${h} ${uH} ${m} ${uM}` : `${h} ${uH}`;
  return s ? `${m} ${uM} ${s} ${uS}` : `${m} ${uM}`;
}

export function fmtNumber(n) {
  if (n == null || Number.isNaN(Number(n))) return "—";
  return Math.round(Number(n))
    .toString()
    .replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}

const STAGE_MAP = {
  uz: {
    playback: "Audio tayyorlash",
    load_audio: "Audioni o'qish",
    lang_detect: "Tilni aniqlash",
    diarize: "Gapiruvchilarni ajratish",
    transcribe: "Nutqni tanish",
    transcribe_diarize: "Nutq va gapiruvchilar",
    verify_speakers: "Gapiruvchilarni tekshirish",
    refine: "Imlo va tahrir",
    voices: "Ovoz izlari",
    save: "Bazaga saqlash",
  },
  ru: {
    playback: "Подготовка аудио",
    load_audio: "Чтение аудио",
    lang_detect: "Определение языка",
    diarize: "Разделение говорящих",
    transcribe: "Распознавание речи",
    transcribe_diarize: "Речь и говорящие",
    verify_speakers: "Проверка говорящих",
    refine: "Орфография и правка",
    voices: "Голосовые профили",
    save: "Сохранение в базу",
  },
  en: {
    playback: "Audio preparation",
    load_audio: "Reading audio",
    lang_detect: "Language detection",
    diarize: "Speaker diarization",
    transcribe: "Speech recognition",
    transcribe_diarize: "Speech & speakers",
    verify_speakers: "Speaker verification",
    refine: "Proofreading",
    voices: "Voice profiles",
    save: "Saving to database",
  },
};

export const STAGE_LABELS = STAGE_MAP.uz;
export const getStageLabels = (lang = getUiLang()) => STAGE_MAP[lang] || STAGE_MAP.uz;

const MONTHS_UZ = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"];
const MONTHS_RU = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function fmtDate(value, lang = getUiLang()) {
  if (!value) return "";
  const d = new Date(value.length === 10 ? value + "T00:00:00" : value);
  const diffYr = d.getFullYear() !== new Date().getFullYear();
  if (lang === "ru") return `${d.getDate()} ${MONTHS_RU[d.getMonth()]}${diffYr ? " " + d.getFullYear() : ""}`;
  if (lang === "en") return `${MONTHS_EN[d.getMonth()]} ${d.getDate()}${diffYr ? ", " + d.getFullYear() : ""}`;
  return `${d.getDate()}-${MONTHS_UZ[d.getMonth()]}${diffYr ? " " + d.getFullYear() : ""}`;
}

export function fmtRelative(value, lang = getUiLang()) {
  const d = new Date(value);
  const diff = (Date.now() - d.getTime()) / 1000;
  if (lang === "ru") {
    if (diff < 60) return "только что";
    if (diff < 3600) return `${Math.floor(diff / 60)} мин назад`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} ч назад`;
    if (diff < 86400 * 2) return "вчера";
    return fmtDate(value, "ru");
  }
  if (lang === "en") {
    if (diff < 60) return "just now";
    if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
    if (diff < 86400 * 2) return "yesterday";
    return fmtDate(value, "en");
  }
  if (diff < 60) return "hozirgina";
  if (diff < 3600) return `${Math.floor(diff / 60)} daqiqa oldin`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} soat oldin`;
  if (diff < 86400 * 2) return "kecha";
  return fmtDate(value, "uz");
}

export function greeting(date = new Date(), lang = getUiLang()) {
  const h = date.getHours();
  if (lang === "ru") {
    if (h < 5) return "Доброй ночи";
    if (h < 12) return "Доброе утро";
    if (h < 18) return "Добрый день";
    return "Добрый вечер";
  }
  if (lang === "en") {
    if (h < 5) return "Good night";
    if (h < 12) return "Good morning";
    if (h < 18) return "Good afternoon";
    return "Good evening";
  }
  if (h < 5) return "Xayrli tun";
  if (h < 12) return "Xayrli tong";
  if (h < 18) return "Xayrli kun";
  return "Xayrli kech";
}

export function initials(name = "") {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  return (parts[0][0] + (parts[1]?.[0] || "")).toUpperCase();
}

export const SPEAKER_COLORS = ["#3d7563", "#c27a2c", "#4a6fa8", "#b0544a", "#7a5aa6", "#2f8a8a", "#8c7a2a", "#a0567f", "#5b7a3a", "#64707d"];
export const speakerColor = (order) => SPEAKER_COLORS[(order ?? 0) % SPEAKER_COLORS.length];

const STATUS_MAP = {
  uz: { pending: "Navbatda", processing: "Ishlanmoqda", done: "Tayyor", error: "Xatolik" },
  ru: { pending: "В очереди", processing: "Обработка", done: "Готово", error: "Ошибка" },
  en: { pending: "Queued", processing: "Processing", done: "Ready", error: "Error" },
};

export const STATUS_LABELS = STATUS_MAP.uz;
export const getStatusLabels = (lang = getUiLang()) => STATUS_MAP[lang] || STATUS_MAP.uz;

const LANG_MAP = {
  uz: { auto: "Avto: o'zbek / rus", uz: "O'zbek tili", ru: "Rus tili" },
  ru: { auto: "Авто: узбекский / русский", uz: "Узбекский язык", ru: "Русский язык" },
  en: { auto: "Auto: Uzbek / Russian", uz: "Uzbek", ru: "Russian" },
};

export const LANG_LABELS = LANG_MAP.uz;
export const getLangLabels = (lang = getUiLang()) => LANG_MAP[lang] || LANG_MAP.uz;

const PREFS_KEY = "aip.prefs";
const DEFAULT_PREFS = { language: "auto", numSpeakers: "", follow: true, notifications: true };

export function getPrefs() {
  try {
    return { ...DEFAULT_PREFS, ...JSON.parse(localStorage.getItem(PREFS_KEY) || "{}") };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export function setPrefs(patch) {
  const next = { ...getPrefs(), ...patch };
  localStorage.setItem(PREFS_KEY, JSON.stringify(next));
  return next;
}
