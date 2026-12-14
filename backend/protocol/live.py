"""Jonli rejim: yozish paytida kelayotgan audioni jumlalarga bo'lib, darhol matnga aylantirish.

Ishlash tartibi (har bir faol sessiya uchun `step`):

1. `cursor` dan keyingi hali yakunlanmagan audio o'qiladi.
2. Silero VAD (faster-whisper ichida bor) nutq bo'laklarini topadi.
3. Nutqdan keyin >= 0.6 s sukunat bo'lsa yoki bufer juda uzun bo'lsa (eng katta pauzadan
   kesiladi) — jumla yakunlanadi va to'liq sifatda (til tekshiruvi bilan) matnga aylantiriladi.
4. Aks holda har ~1.2 s da tezkor "qoralama" (partial) matn yangilanadi.

Yakuniy, aniq bayonnoma baribir to'liq yozuv yuklangandan keyin asosiy pipeline'da
(diarizatsiya bilan) tayyorlanadi; jonli matn — kotib uchun darhol ko'rinadigan oyna.
"""
from __future__ import annotations

import copy
import logging
import time

import numpy as np

from . import stt

log = logging.getLogger(__name__)
SR = stt.SR

FINAL_SILENCE = 0.6     # shuncha sukunat — jumla tugadi
MAX_SEG = 18.0          # bundan uzun buferni eng katta pauzadan kesamiz
MIN_SPEECH = 0.35       # bundan qisqa "nutq" — shovqin
PARTIAL_EVERY = 1.2     # qoralama matnni yangilash oralig'i (s)
DROP_SILENCE = 8.0      # shuncha nutqsiz bufer — tashlab yuboriladi


def read_pcm(path, start: int, end: int | None = None) -> np.ndarray:
    """int16 PCM fayldan [start, end) namunalarni float32 sifatida o'qiydi."""
    try:
        with open(path, "rb") as f:
            f.seek(start * 2)
            data = f.read(-1 if end is None else max(0, end - start) * 2)
    except FileNotFoundError:
        return np.zeros(0, np.float32)
    data = data[: len(data) // 2 * 2]
    return np.frombuffer(data, np.int16).astype(np.float32) / 32768.0


def speech_spans(buf: np.ndarray) -> list[tuple[int, int]]:
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    opts = VadOptions(threshold=0.45, min_silence_duration_ms=250, speech_pad_ms=120, min_speech_duration_ms=200)
    return [(t["start"], t["end"]) for t in get_speech_timestamps(buf, opts)]


def plan_cut(spans: list[tuple[int, int]], n: int, final: bool = False) -> int | None:
    """Buferning qayerigacha jumla sifatida yakunlash mumkin (namuna indeksi) yoki None.

    final=True — sessiya tugadi, qolgan hamma narsa yakunlanadi.
    """
    if not spans:
        return None
    if final:
        return n
    last_end = spans[-1][1]
    if (n - last_end) / SR >= FINAL_SILENCE:
        return min(n, last_end + int(0.15 * SR))
    if n / SR > MAX_SEG:
        limit = int(MAX_SEG * SR)
        best, gap = None, 0
        for (_, e1), (s2, _) in zip(spans, spans[1:]):
            if s2 <= limit and s2 - e1 > gap:
                best, gap = (e1 + s2) // 2, s2 - e1
        return best if best and gap >= int(0.15 * SR) else limit
    return None


class LiveProcessor:
    """Bir jarayonda bir nechta sessiyani navbatma-navbat qayta ishlaydi."""

    def __init__(self, engine: stt.Engine):
        self.engine = engine
        self.ctx: dict[int, stt.LangContext] = {}
        self.partial_at: dict[int, tuple[float, int]] = {}  # sid -> (vaqt, bufer uzunligi)

    def _ctx(self, sess) -> stt.LangContext:
        c = self.ctx.get(sess.pk)
        if c is None:
            forced = sess.language if sess.language in stt.LANGS else None
            c = stt.LangContext(forced=forced)
            if sess.segments:  # jarayon qayta ishga tushgan bo'lsa — oxirgi tilni tiklaymiz
                last = sess.segments[-1]
                c.remember(None, last["s"], last["e"], last["lang"], 0.7)
            self.ctx[sess.pk] = c
        return c

    def step(self, sess) -> bool:
        """Sessiyada bir qadam ish qiladi. Ish bo'lgan bo'lsa True. Sessiya obyekti yangilanadi (saqlamaydi)."""
        final = sess.status == sess.Status.FINISHING
        total = sess.audio_bytes // 2
        start = int(round(sess.cursor * SR))
        n = total - start
        if n < SR // 2 and not final:
            return False
        buf = read_pcm(sess.pcm_path, start, total)
        n = len(buf)
        spans = speech_spans(buf) if n >= SR // 4 else []
        spans = [s for s in spans if (s[1] - s[0]) / SR >= MIN_SPEECH] or spans

        if not spans:
            changed = False
            if final:
                sess.cursor = total / SR
                changed = True
            elif n / SR > DROP_SILENCE:
                sess.cursor = (total - SR) / SR  # oxirgi 1 s ni qoldiramiz (gap boshi bo'lishi mumkin)
                changed = True
            if sess.partial:
                sess.partial, changed = "", True
            return changed

        cut = plan_cut(spans, n, final)
        if cut is not None:
            s0 = max(0, spans[0][0] - int(0.1 * SR))
            clip = buf[s0:cut]
            abs0 = (start + s0) / SR
            if len(clip) >= int(MIN_SPEECH * SR):
                t0 = time.monotonic()
                res = stt.transcribe_clip(self.engine, clip, self._ctx(sess), start=abs0)
                text = res.text
                if text:
                    sess.segments = sess.segments + [{
                        "s": round(abs0, 2), "e": round((start + cut) / SR, 2), "text": text, "lang": res.lang,
                    }]
                log.debug("Jonli #%s: %.1f s audio %.2f s da (%s)", sess.pk, len(clip) / SR, time.monotonic() - t0, res.lang)
            sess.cursor = (start + cut) / SR
            sess.partial = ""
            self.partial_at.pop(sess.pk, None)
            return True

        # Qoralama: tez-tez, lekin bufer o'sgandagina
        last_t, last_n = self.partial_at.get(sess.pk, (0.0, 0))
        if time.monotonic() - last_t < PARTIAL_EVERY or n - last_n < SR // 3:
            return False
        s0 = max(0, spans[0][0] - int(0.1 * SR))
        ctx = copy.deepcopy(self._ctx(sess))  # qoralama kontekstni "ifloslantirmasin"
        res = stt.transcribe_clip(self.engine, buf[s0:], ctx, start=(start + s0) / SR, fast=True)
        self.partial_at[sess.pk] = (time.monotonic(), n)
        if res.text != sess.partial:
            sess.partial = res.text
            return True
        return False

    def forget(self, sid: int):
        self.ctx.pop(sid, None)
        self.partial_at.pop(sid, None)
