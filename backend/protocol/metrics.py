"""Tizim ishlov vaqti va kotib tezligi bilan solishtirish metrikalari."""
from __future__ import annotations

from typing import Iterable

from django.conf import settings
from django.db.models import Count
from django.utils import timezone

STAGE_LABELS = {
    "playback": "Audio tayyorlash",
    "load_audio": "Audioni o'qish",
    "lang_detect": "Tilni aniqlash",
    "diarize": "Gapiruvchilarni ajratish",
    "transcribe": "Nutqni tanish",
    "transcribe_diarize": "Nutq va gapiruvchilar",
    "verify_speakers": "Gapiruvchilarni tekshirish",
    "refine": "Imlo va tahrir",
    "voices": "Ovoz izlari",
    "save": "Bazaga saqlash",
}


def human_wpm() -> int:
    return max(1, int(getattr(settings, "AIP_HUMAN_WPM", 80)))


def count_words(texts: Iterable[str]) -> int:
    total = 0
    for text in texts:
        if text:
            total += len(text.split())
    return total


def word_counts_for_ids(recording_ids: Iterable[int]) -> dict[int, int]:
    from .models import Utterance

    ids = list(recording_ids)
    counts: dict[int, int] = {}
    if not ids:
        return counts
    for rid, text in Utterance.objects.filter(recording_id__in=ids).values_list("recording_id", "text"):
        if text:
            counts[rid] = counts.get(rid, 0) + len(text.split())
    return counts


def estimate_human_seconds(duration: float, word_count: int, wpm: int | None = None) -> float:
    """Inson kotib sarflaydigan haqiqiyroq vaqt (sekund): so'z/80 daq yoki kamida audio uzunligi."""
    wpm = max(1, wpm or human_wpm())
    dur = max(0.0, float(duration or 0))
    typing_seconds = (word_count * 60.0 / wpm) if word_count > 0 else 0.0
    if dur <= 0 and typing_seconds <= 0:
        return 0.0
    return round(max(dur, typing_seconds), 1)


def elapsed_seconds(rec) -> float | None:
    if rec.status == "processing" and rec.processing_started_at:
        return round(max(0.0, (timezone.now() - rec.processing_started_at).total_seconds()), 1)
    return None


def format_duration_exact(sec: float | None) -> str:
    if sec is None or sec <= 0:
        return "—"
    sec = float(sec)
    if sec < 60:
        if abs(sec - round(sec)) < 0.05:
            return f"{int(round(sec))} s"
        return f"{sec:.1f} s"
    total = int(round(sec))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h} soat {m} daq" if m else f"{h} soat"
    return f"{m} daq {s} s" if s else f"{m} daq"


def recording_benchmark(
    rec,
    *,
    word_count: int = 0,
    speaker_count: int = 0,
    utterance_count: int = 0,
) -> dict:
    wpm = human_wpm()

    duration = round(float(rec.duration or 0), 2)
    processing_seconds = round(float(rec.processing_seconds or 0), 1)
    human_seconds = estimate_human_seconds(duration, word_count, wpm)

    if rec.status == "done" and processing_seconds > 0 and duration > 0:
        realtime_x = round(duration / processing_seconds, 1)
        human_speedup_x = round(human_seconds / processing_seconds, 1) if human_seconds > 0 else None
        time_saved_seconds = round(max(0.0, human_seconds - processing_seconds), 1)
        time_saved_pct = round(100.0 * time_saved_seconds / human_seconds, 1) if human_seconds > 0 else 0.0
        ai_wpm = round(word_count / (processing_seconds / 60.0), 1) if word_count > 0 else 0.0
    else:
        realtime_x = None
        human_speedup_x = None
        time_saved_seconds = 0.0
        time_saved_pct = None
        ai_wpm = None

    return {
        "duration": duration,
        "processing_seconds": processing_seconds,
        "elapsed_seconds": elapsed_seconds(rec),
        "word_count": word_count,
        "speaker_count": speaker_count,
        "utterance_count": utterance_count,
        "human_wpm": wpm,
        "human_seconds": human_seconds,
        "realtime_x": realtime_x,
        "human_speedup_x": human_speedup_x,
        "time_saved_seconds": time_saved_seconds,
        "time_saved_pct": time_saved_pct,
        "ai_wpm": ai_wpm,
        "stage_timings": dict(rec.stage_timings or {}),
    }


def aggregate_benchmark(qs) -> tuple[dict, list[dict]]:
    from .models import Recording, Speaker, Utterance

    wpm = human_wpm()

    recent_recs = list(qs.order_by("-created_at")[:50])
    done_recs = list(qs.filter(status=Recording.Status.DONE))
    all_ids = {r.pk for r in recent_recs} | {r.pk for r in done_recs}

    word_counts: dict[int, int] = {}
    utt_counts: dict[int, int] = {}
    spk_counts: dict[int, int] = {}

    if all_ids:
        for rid, text in Utterance.objects.filter(recording_id__in=all_ids).values_list("recording_id", "text"):
            utt_counts[rid] = utt_counts.get(rid, 0) + 1
            if text:
                word_counts[rid] = word_counts.get(rid, 0) + len(text.split())
        for row in Speaker.objects.filter(recording_id__in=all_ids).values("recording_id").annotate(c=Count("id")):
            spk_counts[row["recording_id"]] = row["c"]

    total_audio_seconds = 0.0
    total_processing_seconds = 0.0
    measured_audio = 0.0
    measured_words = 0
    total_human_seconds = 0.0
    total_words = 0
    total_speakers = 0
    total_utterances = 0
    measured_count = 0

    for rec in done_recs:
        dur = float(rec.duration or 0)
        proc = float(rec.processing_seconds or 0)
        wc = word_counts.get(rec.pk, 0)
        sc = spk_counts.get(rec.pk, 0)
        uc = utt_counts.get(rec.pk, 0)

        total_audio_seconds += dur
        total_words += wc
        total_speakers += sc
        total_utterances += uc

        if dur > 0 and proc > 0:
            measured_count += 1
            measured_audio += dur
            measured_words += wc
            total_processing_seconds += proc
            total_human_seconds += estimate_human_seconds(dur, wc, wpm)

    total_time_saved = max(0.0, total_human_seconds - total_processing_seconds)
    time_saved_pct = round(100.0 * total_time_saved / total_human_seconds, 1) if total_human_seconds > 0 else None
    avg_realtime_x = round(measured_audio / total_processing_seconds, 1) if total_processing_seconds > 0 else None
    avg_human_speedup_x = (
        round(total_human_seconds / total_processing_seconds, 1) if total_processing_seconds > 0 else None
    )
    avg_ai_wpm = (
        round(measured_words / (total_processing_seconds / 60.0), 1)
        if total_processing_seconds > 0 and measured_words > 0
        else None
    )

    benchmark = {
        "completed_count": len(done_recs),
        "measured_count": measured_count,
        "total_audio_seconds": round(total_audio_seconds, 1),
        "total_processing_seconds": round(total_processing_seconds, 1),
        "total_words": total_words,
        "total_speakers": total_speakers,
        "total_utterances": total_utterances,
        "total_human_seconds": round(total_human_seconds, 1),
        "total_time_saved_seconds": round(total_time_saved, 1),
        "time_saved_pct": time_saved_pct,
        "avg_realtime_x": avg_realtime_x,
        "avg_human_speedup_x": avg_human_speedup_x,
        "avg_ai_wpm": avg_ai_wpm,
        "human_wpm": wpm,
    }

    recordings_out = []
    for rec in recent_recs:
        bm = recording_benchmark(
            rec,
            word_count=word_counts.get(rec.pk, 0),
            speaker_count=spk_counts.get(rec.pk, 0),
            utterance_count=utt_counts.get(rec.pk, 0),
        )
        recordings_out.append({
            "id": rec.pk,
            "title": rec.title,
            "case_number": rec.case_number,
            "status": rec.status,
            "progress": rec.progress,
            "stage": rec.stage,
            "created_at": rec.created_at,
            "processing_started_at": rec.processing_started_at,
            **bm,
        })

    return benchmark, recordings_out
