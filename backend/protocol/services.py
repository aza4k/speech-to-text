"""Yozuvni qayta ishlash va natijani bazaga saqlash."""
from __future__ import annotations

import logging
import time
import traceback

from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone

from . import pipeline
from . import audit, stt, voice
from .models import AuditEvent, Recording, Speaker, Utterance, VoiceProfile

log = logging.getLogger(__name__)

SPEAKER_LABEL = "Gapiruvchi {}"


def vocab_names(rec: Recording) -> list[str]:
    """Majlisga tegishli ismlar: rekvizitlar, oldingi nomlangan ishtirokchilar, tanish ovozlar."""
    names = [rec.presiding_judge, rec.secretary, rec.court_name]
    names += list(rec.speakers.exclude(name="").values_list("name", flat=True))
    names += list(VoiceProfile.objects.filter(owner=rec.owner).values_list("name", flat=True)[:20])
    return [n for n in names if n]


def pipeline_config(rec: Recording) -> dict:
    hotwords, prompts = stt.build_vocab(vocab_names(rec), settings.AIP_HOTWORDS)
    return {
        "stt_model": settings.AIP_STT_MODEL,
        "stt_model_ru": settings.AIP_STT_MODEL_RU,
        "lid_model": settings.AIP_LID_MODEL,
        "hotwords": hotwords,
        "prompts": prompts,
        "compute": settings.AIP_STT_COMPUTE,
        "threads": settings.AIP_STT_THREADS,
        "beam": settings.AIP_STT_BEAM,
        "seg_model": settings.AIP_DIAR_SEGMENTATION,
        "emb_model": settings.AIP_DIAR_EMBEDDING,
        "threshold": settings.AIP_DIAR_THRESHOLD,
        "num_speakers": rec.num_speakers,
        "language": rec.language,
    }


class _Progress:
    """Bazaga juda tez-tez yozmaslik uchun (har 1.5 s yoki bosqich o'zgarganda). Har bir yozuv uchun yangi."""

    def __init__(self, rec_id: int):
        self.rec_id, self.t, self.pct, self.stage = rec_id, 0.0, -1, ""

    def __call__(self, pct: int, stage: str):
        now = time.monotonic()
        if stage == self.stage and (pct == self.pct or (now - self.t < 1.5 and pct < 99)):
            return
        self.t, self.pct, self.stage = now, pct, stage
        Recording.objects.filter(pk=self.rec_id).update(
            progress=min(pct, 99), stage=stage, updated_at=timezone.now())


def process_recording(rec: Recording) -> None:
    t0 = time.monotonic()
    rec_id = rec.pk
    try:
        src = rec.original_file.path
        work = rec.work_dir
        work.mkdir(parents=True, exist_ok=True)

        progress = _Progress(rec_id)
        progress(1, "Audio tayyorlanmoqda")
        playback = work / "playback.mp3"
        pipeline.make_playback(src, playback)
        try:
            pipeline.write_peaks(playback, work / "peaks.json")
        except Exception:  # noqa: BLE001 — waveform ixtiyoriy
            log.warning("Waveform hisoblanmadi: #%s", rec_id)

        result = pipeline.run_pipeline(src, pipeline_config(rec), progress)

        with transaction.atomic():
            # Qayta ishlash paytida yozuv o'chirilgan bo'lsa — qayta yaratmaymiz
            if not Recording.objects.select_for_update().filter(pk=rec_id).exists():
                log.info("Yozuv #%s qayta ishlash paytida o'chirilgan", rec_id)
                return
            rec.speakers.all().delete()
            rec.utterances.all().delete()
            names = match_voices(rec, result.voices)
            similar = similar_clusters(result.voices, names)
            spk_objs = {}
            for i in result.speakers:
                emb, secs = result.voices.get(i, (None, 0))
                prof, score = names.get(i) or similar.get(i) or (None, None)
                spk_objs[i] = Speaker.objects.create(
                    recording=rec, label=SPEAKER_LABEL.format(i + 1), order=i,
                    # o'xshash (lekin tasdiqlanmagan) bo'lak avtomatik nomlanmaydi — faqat taklif
                    name=prof.name if i in names else "", embedding=emb, voice_seconds=secs,
                    matched_profile=prof, match_score=round(score, 3) if prof else None,
                )
            Utterance.objects.bulk_create([
                Utterance(
                    recording=rec,
                    speaker=spk_objs.get(u.speaker),
                    index=n,
                    start=round(u.start, 2),
                    end=round(u.end, 2),
                    text=u.text,
                    original_text=u.text,
                    words=[{"w": w.w, "s": round(w.s, 2), "e": round(w.e, 2), "p": round(w.p, 2)} for w in u.words],
                    language=u.language,
                )
                for n, u in enumerate(result.utterances)
            ])
            rec.playback_file = str(playback.relative_to(settings.MEDIA_ROOT))
            rec.duration = round(result.duration, 2)
            rec.detected_language = result.language or ""
            rec.status = Recording.Status.DONE
            rec.progress = 100
            rec.stage = "Tayyor"
            rec.error = ""
            rec.processing_seconds = round(time.monotonic() - t0, 1)
            # Faqat worker maydonlarini yangilaymiz: shu paytda kotib o'zgartirgan rekvizitlar ustidan yozilmasin
            rec.save(update_fields=["playback_file", "duration", "detected_language", "status", "progress", "stage",
                                    "error", "processing_seconds", "updated_at"])
            audit.log(rec, None, AuditEvent.Action.PROCESSED, after={
                "utterances": len(result.utterances), "speakers": len(result.speakers),
                "recognized": {SPEAKER_LABEL.format(i + 1): p.name for i, (p, _) in names.items()},
            })
        log.info("Yozuv #%s tayyor: %d jumla, %d gapiruvchi, %.0f s", rec_id, len(result.utterances),
                 len(result.speakers), rec.processing_seconds)
    except Exception as exc:  # noqa: BLE001 — har qanday xato foydalanuvchiga ko'rsatiladi
        log.error("Yozuv #%s xato: %s\n%s", rec_id, exc, traceback.format_exc())
        Recording.objects.filter(pk=rec_id).update(
            status=Recording.Status.ERROR, error=str(exc)[:2000], stage="Xato",
            processing_seconds=round(time.monotonic() - t0, 1),
        )


def match_voices(rec: Recording, voices: dict) -> dict:
    """Majlis ovozlarini kotibning tanish ovozlari bilan solishtiradi.

    Ehtiyotkor qoidalar: o'xshashlik chegaradan yuqori, keyingi eng yaxshi profildan aniq ustun
    (margin) va bitta profil bitta majlisda faqat bir kishiga beriladi (eng yuqori balldan boshlab).
    """
    profiles = [(p, p.embedding) for p in VoiceProfile.objects.filter(owner=rec.owner)]
    if not profiles:
        return {}
    candidates = []
    for spk, (emb, secs) in voices.items():
        if not emb:
            continue
        scored = sorted(((voice.similarity(emb, pe), p) for p, pe in profiles), key=lambda x: -x[0])
        best, second = scored[0], (scored[1][0] if len(scored) > 1 else -1.0)
        if best[0] >= voice.MATCH_THRESHOLD and best[0] - second >= 0.08:
            candidates.append((best[0], spk, best[1]))
    out, used = {}, set()
    for score, spk, prof in sorted(candidates, key=lambda x: -x[0]):
        if prof.pk in used or spk in out:
            continue
        out[spk] = (prof, score)
        used.add(prof.pk)
    return out


def similar_clusters(voices: dict, named: dict) -> dict:
    """Nomlanmagan gapiruvchi allaqachon tanilgan ovozga juda o'xshasa (diarizatsiya bitta odamni ikkiga
    bo'lgan bo'lishi mumkin) — birlashtirish taklifi uchun: spk -> (profil, o'xshashlik)."""
    out = {}
    for spk, (emb, _) in voices.items():
        if spk in named or not emb:
            continue
        for other, (prof, _) in named.items():
            other_emb = voices.get(other, (None, 0))[0]
            if other_emb:
                sc = voice.similarity(emb, prof.embedding)
                if sc >= voice.MATCH_THRESHOLD and sc > out.get(spk, (None, 0))[1]:
                    out[spk] = (prof, sc)
    return out


def claim_next() -> Recording | None:
    """Navbatdagi yozuvni olib, 'processing' holatiga o'tkazadi."""
    close_old_connections()
    with transaction.atomic():
        rec = Recording.objects.filter(status=Recording.Status.PENDING).order_by("created_at").first()
        if rec is None:
            return None
        updated = Recording.objects.filter(pk=rec.pk, status=Recording.Status.PENDING).update(
            status=Recording.Status.PROCESSING, progress=0, stage="Boshlanmoqda", error=""
        )
        if not updated:
            return None
    rec.refresh_from_db()
    return rec


def requeue_stale() -> int:
    """Worker qayta ishga tushganda, yarim qolgan ishlarni navbatga qaytaradi."""
    return Recording.objects.filter(status=Recording.Status.PROCESSING).update(
        status=Recording.Status.PENDING, stage="Navbatda (qayta)", progress=0
    )
