// Django REST API bilan ishlash: sessiya cookie + CSRF token.

function getCookie(name) {
  const m = document.cookie.match(new RegExp("(^|;\\s*)" + name + "=([^;]*)"));
  return m ? decodeURIComponent(m[2]) : "";
}

export class ApiError extends Error {
  constructor(status, data) {
    super(extractMessage(data) || (status === 0 ? "Server bilan aloqa yo'q. Internetni tekshiring." : `Xatolik (${status})`));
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

// Fayl yuklash — progressni ko'rsatish uchun XMLHttpRequest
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

// ------------------------------------------------------------------ formatlash

export function fmtTime(sec, withHours) {
  sec = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(s).padStart(2, "0");
  return h > 0 || withHours ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function fmtDuration(sec) {
  sec = Math.round(sec || 0);
  if (sec < 60) return `${sec} s`;
  const h = Math.floor(sec / 3600);
  const m = Math.round((sec % 3600) / 60);
  return h ? `${h} soat ${m} daq` : `${m} daq`;
}

export function fmtExactDuration(sec) {
  if (sec == null || sec <= 0) return "—";
  const n = Number(sec);
  if (n < 60) {
    return `${Number.isInteger(n) ? n : Number(n.toFixed(1))} s`;
  }
  const total = Math.round(n);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return m ? `${h} soat ${m} daq` : `${h} soat`;
  return s ? `${m} daq ${s} s` : `${m} daq`;
}

export function fmtNumber(n) {
  if (n == null || Number.isNaN(Number(n))) return "—";
  return Math.round(Number(n))
    .toString()
    .replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}

export const STAGE_LABELS = {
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
};

const MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"];

export function fmtDate(value) {
  if (!value) return "";
  const d = new Date(value.length === 10 ? value + "T00:00:00" : value);
  return `${d.getDate()}-${MONTHS[d.getMonth()]}${d.getFullYear() !== new Date().getFullYear() ? " " + d.getFullYear() : ""}`;
}

export function fmtRelative(value) {
  const d = new Date(value);
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff < 60) return "hozirgina";
  if (diff < 3600) return `${Math.floor(diff / 60)} daqiqa oldin`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} soat oldin`;
  if (diff < 86400 * 2) return "kecha";
  return fmtDate(value);
}

export function greeting(date = new Date()) {
  const h = date.getHours();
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

// Gapiruvchilar ranglari — yashil palitraga mos, yumshoq va bir-biridan aniq farqli
export const SPEAKER_COLORS = ["#3d7563", "#c27a2c", "#4a6fa8", "#b0544a", "#7a5aa6", "#2f8a8a", "#8c7a2a", "#a0567f", "#5b7a3a", "#64707d"];
export const speakerColor = (order) => SPEAKER_COLORS[(order ?? 0) % SPEAKER_COLORS.length];

export const STATUS_LABELS = {
  pending: "Navbatda",
  processing: "Ishlanmoqda",
  done: "Tayyor",
  error: "Xatolik",
};

export const LANG_LABELS = { auto: "Avto (o'zbek / rus)", uz: "O'zbek tili", ru: "Rus tili" };

// ------------------------------------------------------------------ mahalliy sozlamalar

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
