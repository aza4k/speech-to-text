"""Jonli rejim jarayoni: faol sessiyalardagi yangi audioni darhol matnga aylantiradi.

Asosiy worker uzun yozuvlar bilan band bo'lganda ham jonli matn kechikmasligi uchun
alohida jarayon sifatida ishlaydi (o'z modellari bilan).
"""
import logging
import signal
import time
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from protocol import live, stt
from protocol.models import LiveSession

log = logging.getLogger("protocol.live")
IDLE_FINISH = timedelta(minutes=10)   # shuncha vaqt audio kelmasa sessiya yopiladi


def live_config() -> dict:
    hot, prompts = stt.build_vocab([], settings.AIP_HOTWORDS)
    return {
        "stt_model": settings.AIP_STT_MODEL,
        "stt_model_ru": getattr(settings, "AIP_LIVE_STT_MODEL_RU", "") or settings.AIP_STT_MODEL_RU,
        "lid_model": settings.AIP_LID_MODEL,
        "compute": settings.AIP_STT_COMPUTE,
        "threads": settings.AIP_LIVE_THREADS,
        "beam": 1,
        "hotwords": hot,
        "prompts": prompts,
    }


class Command(BaseCommand):
    help = "Jonli rejim: yozish paytida matnni real vaqtda chiqaradi"

    def add_arguments(self, parser):
        parser.add_argument("--poll", type=float, default=0.3)

    def handle(self, *args, **opts):
        stop = {"flag": False}

        def _stop(*_):
            stop["flag"] = True

        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)

        if settings.AIP_STT_ENGINE == "gemini":
            from protocol import gemini_live

            gemini_live.run_forever(poll=opts["poll"], stop_flag=stop)
            return

        proc = live.LiveProcessor(stt.Engine.from_cfg(live_config()))
        log.info("Jonli rejim jarayoni ishga tushdi")
        while not stop["flag"]:
            close_old_connections()
            busy = False
            now = timezone.now()
            # Uzoq vaqt audio kelmagan faol sessiyalarni yakunlashga o'tkazamiz
            LiveSession.objects.filter(status=LiveSession.Status.ACTIVE, audio_at__lt=now - IDLE_FINISH).update(
                status=LiveSession.Status.FINISHING)
            for sess in LiveSession.objects.exclude(status=LiveSession.Status.DONE).order_by("updated_at")[:20]:
                try:
                    changed = proc.step(sess)
                except Exception as exc:  # noqa: BLE001 — bitta sessiya xatosi boshqalarini to'xtatmasin
                    log.exception("Jonli sessiya #%s xato", sess.pk)
                    sess.error, changed = str(exc)[:500], True
                    if sess.status == LiveSession.Status.FINISHING:
                        sess.cursor = sess.audio_bytes / 2 / live.SR
                fields = ["segments", "partial", "cursor", "error", "updated_at"]
                if sess.status == LiveSession.Status.FINISHING and sess.cursor * live.SR >= sess.audio_bytes // 2:
                    sess.status, sess.partial, changed = LiveSession.Status.DONE, "", True
                    fields.append("status")
                    proc.forget(sess.pk)
                if changed:
                    # audio_bytes ni yozmaymiz: shu paytda web jarayon yangi bo'lak qo'shgan bo'lishi mumkin
                    sess.save(update_fields=fields)
                    busy = True
            if not busy:
                time.sleep(opts["poll"])
        log.info("Jonli rejim jarayoni to'xtadi")
