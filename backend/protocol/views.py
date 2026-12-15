import json
import mimetypes
import re
import shutil
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Count, F, Q, Sum
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import mixins, permissions, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.parsers import BaseParser, FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from . import audit, export, facts, metrics, pipeline, textnorm, voice
from .models import AuditEvent, LiveSession, Recording, Speaker, Utterance, VoiceProfile
from .serializers import (AuditEventSerializer, RecordingCreateSerializer, RecordingDetailSerializer,
                          RecordingListSerializer, SpeakerSerializer, UtteranceSerializer, VoiceProfileSerializer)

META_FIELDS = ("title", "case_number", "court_name", "hearing_date", "presiding_judge", "secretary")


# ------------------------------------------------------------------ auth

@ensure_csrf_cookie
@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def csrf(request):
    return Response({"ok": True})


def _user_payload(u):
    return {
        "id": u.pk, "username": u.username, "first_name": u.first_name, "last_name": u.last_name,
        "full_name": u.get_full_name() or u.username, "is_staff": u.is_staff,
    }


class LoginThrottle(ScopedRateThrottle):
    scope = "login"


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([LoginThrottle])
def login_view(request):
    user = authenticate(request, username=request.data.get("username", ""), password=request.data.get("password", ""))
    if user is None:
        return Response({"detail": "Login yoki parol noto'g'ri."}, status=status.HTTP_400_BAD_REQUEST)
    login(request, user)
    return Response(_user_payload(user))


@api_view(["POST"])
def logout_view(request):
    logout(request)
    return Response({"ok": True})


@api_view(["GET", "PATCH"])
@permission_classes([permissions.AllowAny])
def me(request):
    if not request.user.is_authenticated:
        return Response({"detail": "Kirilmagan"}, status=status.HTTP_401_UNAUTHORIZED)
    if request.method == "PATCH":
        u = request.user
        for field in ("first_name", "last_name"):
            if field in request.data:
                value = str(request.data[field]).strip()
                if len(value) > 150:
                    return Response({"detail": "Ism juda uzun."}, status=status.HTTP_400_BAD_REQUEST)
                setattr(u, field, value)
        u.save(update_fields=["first_name", "last_name"])
    return Response(_user_payload(request.user))


@api_view(["POST"])
def change_password(request):
    u = request.user
    if not u.check_password(request.data.get("old_password", "")):
        return Response({"detail": "Joriy parol noto'g'ri."}, status=status.HTTP_400_BAD_REQUEST)
    new = request.data.get("new_password", "")
    try:
        validate_password(new, u)
    except ValidationError as e:
        return Response({"detail": " ".join(e.messages)}, status=status.HTTP_400_BAD_REQUEST)
    u.set_password(new)
    u.save(update_fields=["password"])
    update_session_auth_hash(request, u)  # joriy sessiya saqlanib qoladi
    return Response({"ok": True})


def _own_recordings(request):
    qs = Recording.objects.all()
    if not request.user.is_superuser:
        qs = qs.filter(owner=request.user)
    return qs


@api_view(["GET"])
def stats(request):
    """Bosh sahifadagi «Haftalik faollik» kartasi va Statistika sahifasi uchun."""
    qs = _own_recordings(request)
    week = qs.filter(created_at__gte=timezone.now() - timedelta(days=7))
    agg = week.aggregate(n=Count("id"), secs=Sum("duration"), exported=Count("id", filter=Q(export_count__gt=0)))
    benchmark, recordings_bench = metrics.aggregate_benchmark(qs)
    return Response({
        "week": {"recordings": agg["n"], "minutes": round((agg["secs"] or 0) / 60), "protocols": agg["exported"]},
        "total": {
            "recordings": qs.count(),
            "processing": qs.filter(status__in=[Recording.Status.PENDING, Recording.Status.PROCESSING]).count(),
        },
        "benchmark": benchmark,
        "recordings": recordings_bench,
    })


@api_view(["GET"])
def global_search(request):
    """Barcha yozuvlar bo'yicha qidiruv."""
    q = (request.query_params.get("q") or "").strip()
    if len(q) < 2:
        return Response({"query": q, "results": [], "total": 0})
    recs = {r.pk: r for r in _own_recordings(request).filter(status=Recording.Status.DONE)}
    speakers = {s.pk: s.display_name for s in Speaker.objects.filter(recording_id__in=recs)}
    results, total = [], 0
    for u in Utterance.objects.filter(recording_id__in=recs).order_by("-recording__created_at", "index"):
        matches = textnorm.find_matches(u.text, q)
        if not matches:
            continue
        total += 1
        if len(results) < 200:
            rec = recs[u.recording_id]
            results.append({
                "recording": rec.pk, "recording_title": rec.title, "case_number": rec.case_number,
                "hearing_date": rec.hearing_date, "utterance": u.pk, "start": u.start,
                "seek": u.start if u.edited else _word_time(u.words, matches[0][0], u.start),
                "speaker": speakers.get(u.speaker_id, ""), "text": u.text, "matches": matches,
            })
    return Response({"query": q, "results": results, "total": total})


# ------------------------------------------------------------------ audio (HTTP Range — jumla boshiga aniq o'tish uchun)

RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


def _file_iter(path, start, length, chunk=64 * 1024):
    with open(path, "rb") as f:
        f.seek(start)
        remaining = length
        while remaining > 0:
            data = f.read(min(chunk, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


def ranged_file_response(request, path: Path, content_type: str):
    size = path.stat().st_size
    m = RANGE_RE.match(request.headers.get("Range", ""))
    if m and (m.group(1) or m.group(2)):
        if m.group(1):
            start = int(m.group(1))
            end = int(m.group(2)) if m.group(2) else size - 1
        else:  # bytes=-500 — oxirgi 500 bayt
            start = max(size - int(m.group(2)), 0)
            end = size - 1
        end = min(end, size - 1)
        if start > end or start >= size:
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{size}"
            return resp
        length = end - start + 1
        resp = StreamingHttpResponse(_file_iter(path, start, length), status=206, content_type=content_type)
        resp["Content-Range"] = f"bytes {start}-{end}/{size}"
        resp["Content-Length"] = str(length)
    else:
        resp = FileResponse(open(path, "rb"), content_type=content_type)
        resp["Content-Length"] = str(size)
    resp["Accept-Ranges"] = "bytes"
    resp["Cache-Control"] = "private, max-age=3600"
    return resp


# ------------------------------------------------------------------ recordings

class RecordingViewSet(viewsets.ModelViewSet):
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    http_method_names = ["get", "post", "patch", "delete"]

    def get_queryset(self):
        qs = Recording.objects.all()
        if not self.request.user.is_superuser:
            qs = qs.filter(owner=self.request.user)
        if self.action == "retrieve":
            qs = qs.prefetch_related("speakers", "utterances")
        if self.action == "list":
            qs = qs.annotate(
                utterance_count=Count("utterances", distinct=True),
                verified_count=Count("utterances", filter=Q(utterances__verified=True), distinct=True),
                speaker_count=Count("speakers", distinct=True),
            )
            q = (self.request.query_params.get("q") or "").strip()
            if q:
                qs = qs.filter(Q(title__icontains=q) | Q(case_number__icontains=q) | Q(court_name__icontains=q))
            st = self.request.query_params.get("status")
            if st in Recording.Status.values:
                qs = qs.filter(status=st)
        return qs

    def get_serializer_class(self):
        if self.action == "create":
            return RecordingCreateSerializer
        if self.action == "list":
            return RecordingListSerializer
        return RecordingDetailSerializer

    def list(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(qs)
        recs = list(page if page is not None else qs)
        ctx = self.get_serializer_context()
        ctx["word_counts"] = metrics.word_counts_for_ids([r.pk for r in recs])
        ser = RecordingListSerializer(recs, many=True, context=ctx)
        if page is not None:
            return self.get_paginated_response(ser.data)
        return Response(ser.data)

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        rec = ser.save()
        return Response(RecordingListSerializer(rec).data, status=status.HTTP_201_CREATED)

    def perform_update(self, ser):
        rec = ser.instance
        before = {f: str(getattr(rec, f) or "") for f in META_FIELDS}
        ser.save()
        after = {f: str(getattr(rec, f) or "") for f in META_FIELDS}
        changed = {k: (before[k], after[k]) for k in META_FIELDS if before[k] != after[k]}
        if changed:
            audit.log(rec, self.request.user, AuditEvent.Action.META,
                      before={k: v[0] for k, v in changed.items()}, after={k: v[1] for k, v in changed.items()})

    def destroy(self, request, *args, **kwargs):
        rec = self.get_object()
        if rec.status == Recording.Status.PROCESSING:
            return Response({"detail": "Yozuv hozir qayta ishlanmoqda. Tugashini kuting, keyin o'chiring."},
                            status=status.HTTP_409_CONFLICT)
        self.perform_destroy(rec)
        return Response(status=status.HTTP_204_NO_CONTENT)

    def perform_destroy(self, rec):
        work = rec.work_dir
        rec.original_file.delete(save=False)
        rec.delete()
        if work.exists() and work.is_relative_to(Path(settings.MEDIA_ROOT)):
            shutil.rmtree(work, ignore_errors=True)

    @action(detail=True, methods=["get"])
    def status(self, request, pk=None):
        rec = self.get_object()
        return Response(RecordingListSerializer(rec).data)

    @action(detail=True, methods=["get"])
    def audio(self, request, pk=None):
        rec = self.get_object()
        if rec.playback_file:
            path = Path(settings.MEDIA_ROOT) / rec.playback_file
        else:  # hali qayta ishlanmagan — asl faylni beramiz
            path = Path(rec.original_file.path)
        ext = path.suffix.lower()
        if ext in (".m4a", ".mp4"):
            ctype = "audio/mp4"
        elif ext == ".mp3":
            ctype = "audio/mpeg"
        else:
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if not path.exists():
            raise Http404
        return ranged_file_response(request, path, ctype)

    @action(detail=True, methods=["post"])
    def reprocess(self, request, pk=None):
        rec = self.get_object()
        if rec.status == Recording.Status.PROCESSING:
            return Response({"detail": "Yozuv hozir qayta ishlanmoqda."}, status=status.HTTP_409_CONFLICT)
        if rec.utterances.filter(verified=True).exists() or any(u.edited for u in rec.utterances.all()):
            if request.data.get("confirm") is not True:
                return Response({"detail": "Tahrirlangan/tekshirilgan matn o'chib ketadi. Tasdiqlang.",
                                 "needs_confirm": True}, status=status.HTTP_409_CONFLICT)
        if "language" in request.data:
            lang = request.data["language"] or "auto"
            if lang not in Recording.Language.values:
                return Response({"detail": "Til noto'g'ri."}, status=status.HTTP_400_BAD_REQUEST)
            rec.language = lang
        if "num_speakers" in request.data:
            n = request.data["num_speakers"]
            try:
                n = int(n) if n not in (None, "") else None
            except (TypeError, ValueError):
                n = -1
            if n is not None and not 1 <= n <= 12:
                return Response({"detail": "Gapiruvchilar soni 1 dan 12 gacha bo'lishi kerak."},
                                status=status.HTTP_400_BAD_REQUEST)
            rec.num_speakers = n
        rec.status = Recording.Status.PENDING
        rec.progress = 0
        rec.stage = "Navbatda"
        rec.error = ""
        rec.processing_started_at = None
        rec.processing_seconds = 0
        rec.stage_timings = {}
        rec.save()
        audit.log(rec, request.user, AuditEvent.Action.REPROCESS,
                  after={"language": rec.language, "num_speakers": rec.num_speakers})
        return Response(RecordingListSerializer(rec).data)

    @action(detail=True, methods=["get"])
    def search(self, request, pk=None):
        """Matn bo'yicha qidiruv (sonlar so'z bilan yozilgan bo'lsa ham) + audio vaqti bo'yicha o'tish."""
        rec = self.get_object()
        q = (request.query_params.get("q") or "").strip()
        if not q:
            return Response({"query": q, "results": [], "time_jump": None})
        speakers = {s.pk: s.display_name for s in rec.speakers.all()}
        results = []
        for u in rec.utterances.all():
            matches = textnorm.find_matches(u.text, q)
            if matches:
                first_word = matches[0][0]
                # so'z vaqtini topamiz: tahrirlanmagan bo'lsa words indeksi matn so'zlariga mos
                seek = u.start
                if not u.edited:
                    seek = _word_time(u.words, first_word, u.start)
                results.append({
                    "utterance": u.pk, "start": u.start, "end": u.end, "seek": seek,
                    "speaker": speakers.get(u.speaker_id, ""), "text": u.text, "matches": matches,
                })
        # "18:30" yoki "1:02:03" — audio ichidagi vaqt sifatida ham taklif qilamiz
        time_jump = None
        tm = re.fullmatch(r"(?:(\d{1,2}):)?(\d{1,3}):(\d{2})", q)
        if tm:
            h, mnt, s = int(tm.group(1) or 0), int(tm.group(2)), int(tm.group(3))
            sec = h * 3600 + mnt * 60 + s
            if s < 60 and sec <= rec.duration:
                time_jump = sec
        return Response({"query": q, "results": results, "time_jump": time_jump})

    @action(detail=True, methods=["get"], url_path="export")
    def export_doc(self, request, pk=None):
        rec = self.get_object()
        if rec.status != Recording.Status.DONE:
            return Response({"detail": "Yozuv hali tayyor emas."}, status=status.HTTP_409_CONFLICT)
        fmt = "txt" if request.query_params.get("type") == "txt" else "docx"
        base = re.sub(r"[^\w\-]+", "_", rec.case_number or rec.title or f"yozuv_{rec.pk}").strip("_")[:60]
        name = f"bayonnoma_{base or rec.pk}.{fmt}"
        ascii_name = name.encode("ascii", "ignore").decode() or f"bayonnoma_{rec.pk}.{fmt}"
        if fmt == "txt":
            resp = HttpResponse(export.export_txt(rec), content_type="text/plain; charset=utf-8")
        else:
            resp = HttpResponse(
                export.export_docx(rec),
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        # RFC 6266: lotin bo'lmagan nomlar (kirill ish raqami) uchun filename*
        resp["Content-Disposition"] = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
        Recording.objects.filter(pk=rec.pk).update(export_count=F("export_count") + 1, last_exported_at=timezone.now())
        audit.log(rec, request.user, AuditEvent.Action.EXPORT, after={"format": fmt})
        return resp

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        rec = self.get_object()
        qs = rec.events.select_related("user")
        u = request.query_params.get("utterance")
        if u:
            qs = qs.filter(utterance_id=u)
        return Response(AuditEventSerializer(qs[:300], many=True).data)

    @action(detail=True, methods=["post"])
    def integrity(self, request, pk=None):
        """Asl audio faylni qayta hisoblab, yuklangandagi raqamli iz bilan solishtiradi."""
        rec = self.get_object()
        try:
            current = audit.file_sha256(rec.original_file.path)
        except FileNotFoundError:
            return Response({"ok": False, "detail": "Asl audio fayl topilmadi."}, status=status.HTTP_404_NOT_FOUND)
        if not rec.sha256:  # eski yozuvlar uchun iz birinchi marta yoziladi
            Recording.objects.filter(pk=rec.pk).update(sha256=current)
            rec.sha256 = current
        ok = current == rec.sha256
        audit.log(rec, request.user, AuditEvent.Action.INTEGRITY, after={"ok": ok, "sha256": current})
        return Response({"ok": ok, "stored": rec.sha256, "current": current, "checked_at": timezone.now()})

    @action(detail=True, methods=["get"], url_path="facts")
    def facts_list(self, request, pk=None):
        """Majlisda tilga olingan vaqt, sana, summa va moddalar — har biri audiodagi joyi bilan."""
        rec = self.get_object()
        speakers = {s.pk: s.display_name for s in rec.speakers.all()}
        out = []
        for u in rec.utterances.all():
            for f in facts.extract(u.text):
                out.append({
                    **f, "utterance": u.pk, "speaker": speakers.get(u.speaker_id, ""),
                    "seek": u.start if u.edited else _word_time(u.words, f["start_word"], u.start),
                    "context": u.text,
                })
        return Response(out)

    @action(detail=True, methods=["get"])
    def peaks(self, request, pk=None):
        """Pleyerdagi to'lqin shakli (waveform) uchun amplituda cho'qqilari."""
        rec = self.get_object()
        if not rec.playback_file:
            return Response({"peaks": []})
        cache = rec.work_dir / "peaks.json"
        if not cache.exists():
            try:
                pipeline.write_peaks(Path(settings.MEDIA_ROOT) / rec.playback_file, cache)
            except Exception:  # noqa: BLE001 — waveform ixtiyoriy
                return Response({"peaks": []})
        resp = Response({"peaks": json.loads(cache.read_text())})
        resp["Cache-Control"] = "private, max-age=86400"
        return resp


def _word_time(words, text_word_index, default):
    """Matndagi (bo'sh joy bo'yicha) so'z indeksiga mos whisper so'zining boshlanish vaqti."""
    n = 0
    for w in words:
        parts = w["w"].split()
        if not parts:
            continue
        if text_word_index < n + len(parts):
            return w["s"]
        n += len(parts)
    return default


class _OwnedMixin:
    def get_queryset(self):
        qs = self.queryset
        if not self.request.user.is_superuser:
            qs = qs.filter(recording__owner=self.request.user)
        return qs


class UtteranceViewSet(_OwnedMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    queryset = Utterance.objects.select_related("recording")
    serializer_class = UtteranceSerializer
    http_method_names = ["patch"]

    def perform_update(self, ser):
        u = ser.instance
        before = {"text": u.text, "verified": u.verified, "speaker": u.speaker.display_name if u.speaker else None}
        extra = {}
        if "text" in ser.validated_data and ser.validated_data["text"] != u.text:
            extra["edited_at"] = timezone.now()
        ser.save(**extra)
        user, rec = self.request.user, u.recording
        if before["text"] != u.text:
            audit.log(rec, user, AuditEvent.Action.EDIT_TEXT, u, {"text": before["text"]}, {"text": u.text})
        if before["verified"] != u.verified:
            audit.log(rec, user, AuditEvent.Action.VERIFY if u.verified else AuditEvent.Action.UNVERIFY, u)
        new_spk = u.speaker.display_name if u.speaker else None
        if before["speaker"] != new_spk:
            audit.log(rec, user, AuditEvent.Action.CHANGE_SPEAKER, u, {"speaker": before["speaker"]}, {"speaker": new_spk})


class SpeakerViewSet(_OwnedMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    queryset = Speaker.objects.select_related("recording")
    serializer_class = SpeakerSerializer
    http_method_names = ["patch", "post"]

    def perform_update(self, ser):
        before = ser.instance.display_name
        ser.save()
        if before != ser.instance.display_name:
            audit.log(ser.instance.recording, self.request.user, AuditEvent.Action.RENAME_SPEAKER,
                      before={"name": before}, after={"name": ser.instance.display_name})

    @action(detail=True, methods=["post"])
    def remember(self, request, pk=None):
        """Shu ishtirokchining ovozini eslab qolish: keyingi majlislarda u avtomatik taniladi."""
        spk = self.get_object()
        rec = spk.recording
        name = (request.data.get("name") or spk.name or "").strip()
        if not name:
            return Response({"detail": "Avval ishtirokchiga nom bering (masalan, «Raislik qiluvchi»)."},
                            status=status.HTTP_400_BAD_REQUEST)
        emb, secs = spk.embedding, spk.voice_seconds
        if not emb:  # eski yozuvlar: izni hozir hisoblaymiz
            spans = list(spk.utterances.values_list("start", "end"))
            secs = round(sum(e - s for s, e in spans), 1)
            try:
                audio_data = pipeline.load_audio(Path(rec.original_file.path))
                emb = voice.embed(settings.AIP_DIAR_EMBEDDING, voice.collect(audio_data, spans))
            except Exception as e:  # noqa: BLE001
                return Response({"detail": f"Ovoz izini hisoblab bo'lmadi: {e}"}, status=status.HTTP_400_BAD_REQUEST)
            Speaker.objects.filter(pk=spk.pk).update(embedding=emb, voice_seconds=secs)
        if not emb:
            return Response({"detail": f"Bu ishtirokchining nutqi juda qisqa (kamida {voice.MIN_SECONDS} soniya kerak)."},
                            status=status.HTTP_400_BAD_REQUEST)
        prof, created = VoiceProfile.objects.update_or_create(
            owner=request.user, name=name,
            defaults={"embedding": emb, "seconds": secs, "source_recording": rec},
        )
        spk.name = name
        spk.matched_profile = prof
        spk.match_score = 1.0
        spk.save(update_fields=["name", "matched_profile", "match_score"])
        audit.log(rec, request.user, AuditEvent.Action.VOICE_ENROLL, after={"name": name, "seconds": secs})
        return Response({"profile": VoiceProfileSerializer(prof).data, "created": created,
                         "speaker": SpeakerSerializer(spk).data})

    @action(detail=True, methods=["post"])
    def merge(self, request, pk=None):
        """Diarizatsiya bitta odamni ikkiga bo'lib yuborsa: shu gapiruvchining barcha jumlalari `into` ga o'tadi."""
        src = self.get_object()
        try:
            dst = self.get_queryset().get(pk=int(request.data.get("into")), recording_id=src.recording_id)
        except (Speaker.DoesNotExist, TypeError, ValueError):
            return Response({"detail": "Birlashtiriladigan gapiruvchi shu yozuvda topilmadi."},
                            status=status.HTTP_400_BAD_REQUEST)
        if dst.pk == src.pk:
            return Response({"detail": "O'zini o'ziga birlashtirib bo'lmaydi."}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            moved = src.utterances.update(speaker=dst)
            audit.log(src.recording, request.user, AuditEvent.Action.MERGE_SPEAKERS,
                      before={"name": src.display_name}, after={"name": dst.display_name, "moved": moved})
            src.delete()
        return Response({"merged_into": dst.pk, "moved": moved})


class VoiceProfileViewSet(mixins.ListModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
                          viewsets.GenericViewSet):
    serializer_class = VoiceProfileSerializer
    http_method_names = ["get", "patch", "delete"]

    def get_queryset(self):
        return VoiceProfile.objects.filter(owner=self.request.user).select_related("source_recording")


# ------------------------------------------------------------------ React SPA

def spa_index(request, *args, **kwargs):
    index = Path(settings.FRONTEND_DIST) / "index.html"
    if not index.exists():
        return HttpResponse(
            "Frontend hali build qilinmagan: `cd frontend && npm run build`.", status=503, content_type="text/plain"
        )
    resp = HttpResponse(index.read_bytes(), content_type="text/html; charset=utf-8")
    resp["Cache-Control"] = "no-cache"
    return resp


# ------------------------------------------------------------------ jonli rejim

def _live_payload(sess: LiveSession) -> dict:
    return {
        "id": sess.pk, "status": sess.status, "language": sess.language,
        "audio_seconds": round(sess.audio_bytes / 2 / 16000, 1), "processed_seconds": round(sess.cursor, 1),
        "segments": sess.segments, "partial": sess.partial, "error": sess.error,
    }


class RawAudioParser(BaseParser):
    """Jonli rejim PCM bo'laklari (application/octet-stream). Busiz DRF CSRF tekshiruvi paytida
    request.POST ni o'qiydi va noma'lum Content-Type uchun 415 qaytaradi."""

    media_type = "application/octet-stream"

    def parse(self, stream, media_type=None, parser_context=None):
        return stream.read() if stream is not None else b""


class LiveSessionViewSet(viewsets.ViewSet):
    """Jonli rejim: POST /api/live/ — boshlash; POST /api/live/{id}/audio/?offset=N — PCM bo'lak (16 kHz, int16);
    GET /api/live/{id}/ — matn; POST /api/live/{id}/finish/ — yakunlash."""

    def _get(self, request, pk):
        qs = LiveSession.objects.all()
        if not request.user.is_superuser:
            qs = qs.filter(owner=request.user)
        try:
            return qs.get(pk=pk)
        except (LiveSession.DoesNotExist, ValueError):
            raise Http404

    def create(self, request):
        lang = request.data.get("language") or "auto"
        if lang not in Recording.Language.values:
            return Response({"detail": "Til noto'g'ri."}, status=status.HTTP_400_BAD_REQUEST)
        sess = LiveSession.objects.create(owner=request.user, language=lang, audio_at=timezone.now())
        sess.work_dir.mkdir(parents=True, exist_ok=True)
        sess.pcm_path.touch()
        return Response(_live_payload(sess), status=status.HTTP_201_CREATED)

    def retrieve(self, request, pk=None):
        return Response(_live_payload(self._get(request, pk)))

    @action(detail=True, methods=["post"], parser_classes=[RawAudioParser])
    def audio(self, request, pk=None):
        """Bo'laklar tartib bilan keladi; `offset` — shu bo'lak boshining bayt o'rni (takror yuborish xavfsiz)."""
        sess = self._get(request, pk)
        if sess.status != LiveSession.Status.ACTIVE:
            return Response({"detail": "Sessiya yakunlangan."}, status=status.HTTP_409_CONFLICT)
        data = request.data if isinstance(request.data, (bytes, bytearray)) else b""
        if len(data) % 2:
            return Response({"detail": "PCM int16 kutilgan."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            offset = int(request.query_params.get("offset", "-1"))
        except ValueError:
            offset = -1
        with transaction.atomic():
            sess = LiveSession.objects.select_for_update().get(pk=sess.pk)
            size = sess.audio_bytes
            if offset >= 0 and offset + len(data) <= size:  # allaqachon qabul qilingan (qayta yuborish)
                return Response({"size": size})
            if offset >= 0 and offset != size:
                return Response({"detail": "Bo'lak tartibi buzildi.", "size": size}, status=status.HTTP_409_CONFLICT)
            if size + len(data) > settings.AIP_LIVE_MAX_HOURS * 3600 * 32000:
                return Response({"detail": "Jonli sessiya juda uzun."}, status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
            with open(sess.pcm_path, "ab") as f:
                f.write(data)
            LiveSession.objects.filter(pk=sess.pk).update(
                audio_bytes=F("audio_bytes") + len(data), audio_at=timezone.now(), updated_at=timezone.now())
        return Response({"size": size + len(data)})

    @action(detail=True, methods=["post"])
    def finish(self, request, pk=None):
        sess = self._get(request, pk)
        if sess.status == LiveSession.Status.ACTIVE:
            LiveSession.objects.filter(pk=sess.pk, status=LiveSession.Status.ACTIVE).update(
                status=LiveSession.Status.FINISHING, updated_at=timezone.now())
            sess.refresh_from_db()
        return Response(_live_payload(sess))
