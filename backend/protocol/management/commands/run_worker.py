import logging
import signal
import time

from django.core.management.base import BaseCommand

from protocol import services

log = logging.getLogger("protocol.worker")


class Command(BaseCommand):
    help = "Audio yozuvlarni navbat bo'yicha qayta ishlaydigan fon jarayoni"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Navbatni bir marta bo'shatib chiqish")
        parser.add_argument("--poll", type=float, default=2.0)

    def handle(self, *args, **opts):
        stop = {"flag": False}

        def _stop(*_):
            stop["flag"] = True
            log.info("To'xtash signali olindi; joriy ish tugagach chiqaman")

        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)

        n = services.requeue_stale()
        if n:
            log.info("%d ta yarim qolgan yozuv navbatga qaytarildi", n)
        log.info("Worker ishga tushdi")

        while not stop["flag"]:
            rec = services.claim_next()
            if rec is None:
                if opts["once"]:
                    break
                time.sleep(opts["poll"])
                continue
            log.info("Qayta ishlanmoqda: #%s %s", rec.pk, rec.title)
            services.process_recording(rec)
        log.info("Worker to'xtadi")
