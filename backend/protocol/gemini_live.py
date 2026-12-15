"""Gemini Live API (`gemini-3.5-transcribe-live`) orqali jonli rejim.

Brauzerdan kelayotgan 16 kHz PCM bo'laklari `LiveSession.pcm_path` dan o'qilib,
Gemini WebSocket sessiyasiga 100 ms (3200 bayt) bo'laklarda uzatiladi.
`interim_input_transcription` -> `sess.partial`, `input_transcription` -> `sess.segments`.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from datetime import timedelta

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from . import gemini_stt, stt
from .models import LiveSession

log = logging.getLogger("protocol.live")
SR = stt.SR
CHUNK_BYTES = 3200          # 100 ms @ 16 kHz, 16-bit mono PCM
IDLE_WS_CLOSE = 90.0        # Gemini 120 s da uzadi — oldinroq toza yopamiz
IDLE_FINISH = timedelta(minutes=10)
DRAIN_SECONDS = 3.5


def _effective_live_lang(session_lang: str) -> tuple[list[str], str | None]:
    g_lang = (getattr(settings, "AIP_GEMINI_LANG", "auto") or "").strip().lower()
    if g_lang in ("uz", "ru"):
        return (["uz-UZ"] if g_lang == "uz" else ["ru-RU"]), g_lang
    if session_lang in ("uz", "ru"):
        return (["uz-UZ"] if session_lang == "uz" else ["ru-RU"]), session_lang
    return ["uz-UZ", "ru-RU"], None


def build_live_config(language: str, vocab_terms: list[str] | None = None):
    from google.genai import types

    lang_codes, eff_lang = _effective_live_lang(language)
    kw: dict = {"language_codes": lang_codes}
    terms: list[str] = []
    seen: set[str] = set()
    if eff_lang == "uz":
        base_terms = stt.UZ_TERMS.split()
    elif eff_lang == "ru":
        base_terms = stt.RU_TERMS.split()
    else:
        base_terms = stt.UZ_TERMS.split() + stt.RU_TERMS.split()
    base = base_terms + list(vocab_terms or [])
    for t in base:
        t = t.strip()
        if len(t) >= 3 and t.lower() not in seen:
            seen.add(t.lower())
            terms.append(t)
    if terms:
        kw["custom_vocabulary"] = terms[:100]
    return types.LiveConnectConfig(
        response_modalities=["TEXT"],
        input_audio_transcription=types.AudioTranscriptionConfig(**kw),
    )


def apply_transcription_event(
    sess: LiveSession,
    *,
    interim: str | None = None,
    final: str | None = None,
    seg_start: float | None = None,
    seg_end: float | None = None,
) -> bool:
    """Qoralama yoki yakuniy matnni sessiya obyektiga qo'llaydi (saqlamaydi)."""
    _, eff_lang = _effective_live_lang(sess.language)
    forced = eff_lang if eff_lang in stt.LANGS else None
    changed = False
    if final is not None:
        text = gemini_stt.sanitize_bilingual_text(final, forced_lang=forced)
        if text:
            s_val = round(sess.cursor if seg_start is None else seg_start, 2)
            e_val = round(max(s_val, (sess.audio_bytes / 2 / SR) if seg_end is None else seg_end), 2)
            sess.segments = list(sess.segments) + [{
                "s": s_val,
                "e": e_val,
                "text": text,
                "lang": gemini_stt.detect_script_lang(text, forced=forced),
            }]
            sess.cursor = e_val
            changed = True
        if sess.partial:
            sess.partial = ""
            changed = True
    elif interim is not None:
        text = gemini_stt.sanitize_bilingual_text(interim, forced_lang=forced)
        if text != sess.partial:
            sess.partial = text
            changed = True
    return changed


def _read_pcm_bytes(path, byte_offset: int, max_bytes: int | None = None) -> bytes:
    try:
        with open(path, "rb") as f:
            f.seek(byte_offset)
            return f.read(-1 if max_bytes is None else max_bytes)
    except FileNotFoundError:
        return b""


def _save_session(sess_id: int, *, segments=None, partial=None, cursor=None, error=None, status=None) -> None:
    close_old_connections()
    updates: dict = {"updated_at": timezone.now()}
    if segments is not None:
        updates["segments"] = segments
    if partial is not None:
        updates["partial"] = partial
    if cursor is not None:
        updates["cursor"] = cursor
    if error is not None:
        updates["error"] = error[:500]
    if status is not None:
        updates["status"] = status
    LiveSession.objects.filter(pk=sess_id).update(**updates)


def _fetch_session(sess_id: int) -> LiveSession | None:
    close_old_connections()
    return LiveSession.objects.filter(pk=sess_id).first()


def _maintenance_sync() -> list[int]:
    close_old_connections()
    now = timezone.now()
    LiveSession.objects.filter(status=LiveSession.Status.ACTIVE, audio_at__lt=now - IDLE_FINISH).update(
        status=LiveSession.Status.FINISHING,
    )
    return list(
        LiveSession.objects.exclude(status=LiveSession.Status.DONE)
        .order_by("updated_at")
        .values_list("pk", flat=True)[:20]
    )


async def _drive_session(client, model: str, sess_id: int, vocab_terms: list[str] | None, stop: dict) -> None:
    from google.genai import types

    sess = await asyncio.to_thread(_fetch_session, sess_id)
    if not sess or sess.status == LiveSession.Status.DONE:
        return

    sent_bytes = int(round(sess.cursor * SR)) * 2
    seg_start_sec = float(sess.cursor)
    live_cfg = build_live_config(sess.language, vocab_terms)

    while not stop["flag"]:
        sess = await asyncio.to_thread(_fetch_session, sess_id)
        if not sess or sess.status == LiveSession.Status.DONE:
            return
        total_bytes = int(sess.audio_bytes) - (int(sess.audio_bytes) % 2)
        if sent_bytes >= total_bytes and sess.status == LiveSession.Status.ACTIVE:
            await asyncio.sleep(0.25)
            continue

        go_away = False
        try:
            async with client.aio.live.connect(model=model, config=live_cfg) as ws:
                log.debug("Gemini Live ulandi: sessiya #%s (sent=%d)", sess_id, sent_bytes)
                last_audio_at = time.monotonic()

                async def receiver():
                    nonlocal go_away, seg_start_sec
                    while True:
                        got_any = False
                        async for msg in ws.receive():
                            got_any = True
                            if getattr(msg, "go_away", None):
                                go_away = True
                                return
                            sc = getattr(msg, "server_content", None)
                            if not sc:
                                continue
                            interim = getattr(sc, "interim_input_transcription", None)
                            final = getattr(sc, "input_transcription", None)
                            if final and getattr(final, "text", None):
                                end_sec = sent_bytes / 2 / SR
                                cur = await asyncio.to_thread(_fetch_session, sess_id)
                                if cur:
                                    if apply_transcription_event(
                                        cur, final=final.text, seg_start=seg_start_sec, seg_end=end_sec,
                                    ):
                                        seg_start_sec = end_sec
                                        await asyncio.to_thread(
                                            _save_session,
                                            sess_id,
                                            segments=cur.segments,
                                            partial="",
                                            cursor=cur.cursor,
                                        )
                            elif interim and getattr(interim, "text", None):
                                cur = await asyncio.to_thread(_fetch_session, sess_id)
                                if cur and apply_transcription_event(cur, interim=interim.text):
                                    await asyncio.to_thread(_save_session, sess_id, partial=cur.partial)
                        if not got_any:
                            return

                recv_task = asyncio.create_task(receiver())
                try:
                    sent_end = False
                    while not stop["flag"] and not recv_task.done() and not go_away:
                        sess = await asyncio.to_thread(_fetch_session, sess_id)
                        if not sess or sess.status == LiveSession.Status.DONE:
                            return
                        avail = int(sess.audio_bytes) - (int(sess.audio_bytes) % 2)
                        if avail > sent_bytes:
                            raw = await asyncio.to_thread(_read_pcm_bytes, sess.pcm_path, sent_bytes, avail - sent_bytes)
                            if raw:
                                raw = raw[: len(raw) - (len(raw) % 2)]
                                for off in range(0, len(raw), CHUNK_BYTES):
                                    chunk = raw[off : off + CHUNK_BYTES]
                                    await ws.send_realtime_input(
                                        audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000"),
                                    )
                                sent_bytes += len(raw)
                                last_audio_at = time.monotonic()
                                continue

                        if sess.status == LiveSession.Status.FINISHING:
                            if not sent_end:
                                # Oxirgi bo'lak yakunlanishi uchun 0.5 s sukunat + audio_stream_end
                                await ws.send_realtime_input(
                                    audio=types.Blob(data=b"\x00" * (SR), mime_type="audio/pcm;rate=16000"),
                                )
                                await ws.send_realtime_input(audio_stream_end=True)
                                sent_end = True
                                drain_until = time.monotonic() + DRAIN_SECONDS
                            elif time.monotonic() >= drain_until:
                                break
                            await asyncio.sleep(0.15)
                        else:
                            if time.monotonic() - last_audio_at > IDLE_WS_CLOSE:
                                log.debug("Gemini Live sessiya #%s sukunat sabab vaqtincha yopildi", sess_id)
                                break
                            await asyncio.sleep(0.2)
                finally:
                    recv_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await recv_task

            # Agar FINISHING bo'lsa, sessiyani DONE holatiga o'tkazamiz (qolgan partial bo'lsa saqlaymiz)
            sess = await asyncio.to_thread(_fetch_session, sess_id)
            if sess and sess.status == LiveSession.Status.FINISHING:
                avail = int(sess.audio_bytes) - (int(sess.audio_bytes) % 2)
                if sent_bytes >= avail:
                    if sess.partial:
                        apply_transcription_event(
                            sess, final=sess.partial, seg_start=seg_start_sec, seg_end=avail / 2 / SR,
                        )
                    await asyncio.to_thread(
                        _save_session,
                        sess_id,
                        segments=sess.segments,
                        partial="",
                        cursor=avail / 2 / SR,
                        status=LiveSession.Status.DONE,
                    )
                    return
        except Exception as exc:  # noqa: BLE001 — bir sessiya xatosi boshqalarini to'xtatmasin
            log.exception("Gemini Live sessiya #%s xato", sess_id)
            sess = await asyncio.to_thread(_fetch_session, sess_id)
            if sess and sess.status == LiveSession.Status.FINISHING:
                await asyncio.to_thread(
                    _save_session,
                    sess_id,
                    error=str(exc),
                    partial="",
                    cursor=sess.audio_bytes / 2 / SR,
                    status=LiveSession.Status.DONE,
                )
                return
            await asyncio.to_thread(_save_session, sess_id, error=str(exc))
            await asyncio.sleep(2.0)


async def _run_loop(poll: float, stop: dict) -> None:
    from google import genai

    api_key = settings.GEMINI_API_KEY
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY sozlanmagan (.env faylini tekshiring)")
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    model = settings.AIP_GEMINI_LIVE_MODEL
    vocab_terms = [t.strip() for t in settings.AIP_HOTWORDS.replace(",", " ").split() if len(t.strip()) >= 3] or None

    tasks: dict[int, asyncio.Task] = {}
    log.info("Gemini Live rejim ishga tushdi (model=%s)", model)
    try:
        while not stop["flag"]:
            for sid in [k for k, t in tasks.items() if t.done()]:
                t = tasks.pop(sid)
                with contextlib.suppress(Exception):
                    t.result()
            active_ids = await asyncio.to_thread(_maintenance_sync)
            for sid in active_ids:
                if sid not in tasks:
                    tasks[sid] = asyncio.create_task(_drive_session(client, model, sid, vocab_terms, stop))
            await asyncio.sleep(poll)
    finally:
        for t in tasks.values():
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks.values(), return_exceptions=True)
        log.info("Gemini Live rejim to'xtadi")


def run_forever(poll: float = 0.3, stop_flag: dict | None = None) -> None:
    stop = stop_flag if stop_flag is not None else {"flag": False}
    asyncio.run(_run_loop(poll, stop))
