// Jonli rejim: mikrofon ovozini 16 kHz PCM (int16) ga o'girib, serverga har ~1 s da yuboradi
// va tayyor matnni so'rab turadi. Tarmoq uzilsa bo'laklar navbatda qoladi va keyin yuboriladi.
import { api, ensureCsrf } from "./api.js";

const TARGET_SR = 16000;
const SEND_EVERY_MS = 1000;

function getCookie(name) {
  const m = document.cookie.match(new RegExp("(^|;\\s*)" + name + "=([^;]*)"));
  return m ? decodeURIComponent(m[2]) : "";
}

/** Oddiy chiziqli interpolyatsiya bilan qayta diskretlash (48k/44.1k → 16k).
 *  `carry` oldingi bo'lakdan qolgan namunalar va kasr o'rnini saqlaydi (bo'laklar chegarasida uzilish bo'lmasin). */
function resample(input, fromSr, carry) {
  const ratio = fromSr / TARGET_SR;
  let buf = input;
  if (carry.tail?.length) {
    buf = new Float32Array(carry.tail.length + input.length);
    buf.set(carry.tail);
    buf.set(input, carry.tail.length);
  }
  const out = [];
  let pos = carry.pos;
  while (pos + 1 < buf.length) {
    const i = Math.floor(pos);
    const f = pos - i;
    out.push(buf[i] * (1 - f) + buf[i + 1] * f);
    pos += ratio;
  }
  const keepFrom = Math.floor(pos);
  carry.tail = buf.slice(keepFrom);
  carry.pos = pos - keepFrom;
  return out;
}

export class LiveTranscriber {
  constructor({ onUpdate, language = "auto" }) {
    this.onUpdate = onUpdate;
    this.language = language;
    this.id = null;
    this.sent = 0; // serverga yetkazilgan baytlar
    this.pending = []; // Int16Array bo'laklari
    this.acc = [];
    this.carry = { pos: 0, tail: null };
    this.paused = false;
    this.closed = false;
    this.sending = false;
    this.failed = false;
  }

  async start(ctx, source) {
    const s = await api("/api/live/", { method: "POST", body: { language: this.language } });
    this.id = s.id;
    this.onUpdate?.(s);
    // ScriptProcessor barcha brauzerlarda ishlaydi (AudioWorklet HTTP/eski Safari'da muammoli)
    const proc = ctx.createScriptProcessor(4096, 1, 1);
    const mute = ctx.createGain();
    mute.gain.value = 0;
    proc.onaudioprocess = (e) => {
      if (this.paused || this.closed) return;
      const res = resample(e.inputBuffer.getChannelData(0), ctx.sampleRate, this.carry);
      for (const v of res) this.acc.push(v);
    };
    source.connect(proc);
    proc.connect(mute);
    mute.connect(ctx.destination);
    this.proc = proc;
    this.flushTimer = setInterval(() => this.flush(), SEND_EVERY_MS);
    this.pollTimer = setInterval(() => this.poll(), 1000);
  }

  pause() {
    this.paused = true;
  }

  resume() {
    this.paused = false;
  }

  flush() {
    if (!this.acc.length) return this.send();
    const pcm = new Int16Array(this.acc.length);
    for (let i = 0; i < this.acc.length; i++) {
      const v = Math.max(-1, Math.min(1, this.acc[i]));
      pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
    }
    this.acc = [];
    this.pending.push(pcm);
    return this.send();
  }

  async send() {
    if (this.sending || !this.id) return;
    this.sending = true;
    try {
      await ensureCsrf();
      while (this.pending.length) {
        const chunk = this.pending[0];
        const res = await fetch(`/api/live/${this.id}/audio/?offset=${this.sent}`, {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/octet-stream", "X-CSRFToken": getCookie("csrftoken") },
          body: chunk.buffer,
        });
        if (res.status === 409) {
          const d = await res.json().catch(() => ({}));
          if (typeof d.size === "number" && d.size > this.sent) {
            this.sent = d.size; // server oldinroq qabul qilgan — davom etamiz
            this.pending.shift();
            continue;
          }
          this.failed = true;
          break;
        }
        if (!res.ok) break; // keyinroq qayta urinamiz
        this.sent = (await res.json()).size;
        this.pending.shift();
      }
    } catch {
      /* tarmoq uzildi — bo'laklar navbatda qoladi */
    } finally {
      this.sending = false;
    }
  }

  async poll() {
    if (!this.id) return null;
    try {
      const s = await api(`/api/live/${this.id}/`);
      this.onUpdate?.(s);
      return s;
    } catch {
      return null;
    }
  }

  /** Yozuv to'xtadi: qolgan audioni yuborib, server oxirgi jumlani yakunlashini kutamiz */
  async stop() {
    if (this.closed) return;
    this.closed = true;
    clearInterval(this.flushTimer);
    try {
      this.proc?.disconnect();
    } catch {
      /* allaqachon uzilgan */
    }
    if (!this.id) return;
    await this.flush();
    for (let i = 0; i < 5 && this.pending.length; i++) {
      await new Promise((r) => setTimeout(r, 400));
      await this.send();
    }
    try {
      this.onUpdate?.(await api(`/api/live/${this.id}/finish/`, { method: "POST" }));
    } catch {
      /* server oxir-oqibat o'zi yopadi */
    }
    // yakuniy matnni ~30 s gacha kutamiz
    clearInterval(this.pollTimer);
    for (let i = 0; i < 30; i++) {
      const s = await this.poll();
      if (!s || s.status === "done") break;
      await new Promise((r) => setTimeout(r, 1000));
    }
  }

  dispose() {
    this.closed = true;
    clearInterval(this.flushTimer);
    clearInterval(this.pollTimer);
    try {
      this.proc?.disconnect();
    } catch {
      /* */
    }
  }
}
