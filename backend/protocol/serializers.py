from pathlib import Path

from django.conf import settings
from rest_framework import serializers

from . import metrics
from .models import AuditEvent, Recording, Speaker, Utterance, VoiceProfile

ALLOWED_EXT = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".webm", ".amr", ".wma", ".mp4", ".3gp"}


class SpeakerSerializer(serializers.ModelSerializer):
    display_name = serializers.CharField(read_only=True)
    matched_profile_name = serializers.CharField(source="matched_profile.name", read_only=True, default=None)

    class Meta:
        model = Speaker
        fields = ["id", "label", "name", "display_name", "order", "voice_seconds", "matched_profile",
                  "matched_profile_name", "match_score"]
        read_only_fields = ["id", "label", "order", "voice_seconds", "matched_profile", "match_score"]


class VoiceProfileSerializer(serializers.ModelSerializer):
    source_title = serializers.CharField(source="source_recording.title", read_only=True, default=None)

    class Meta:
        model = VoiceProfile
        fields = ["id", "name", "seconds", "source_recording", "source_title", "created_at"]
        read_only_fields = ["id", "seconds", "source_recording", "source_title", "created_at"]

    def validate_name(self, v):
        v = v.strip()
        if not v:
            raise serializers.ValidationError("Nomini kiriting.")
        return v


class AuditEventSerializer(serializers.ModelSerializer):
    user_name = serializers.SerializerMethodField()
    action_label = serializers.CharField(source="get_action_display", read_only=True)

    class Meta:
        model = AuditEvent
        fields = ["id", "action", "action_label", "user_name", "utterance", "before", "after", "created_at"]

    def get_user_name(self, obj):
        return (obj.user.get_full_name() or obj.user.username) if obj.user else "Tizim"


class UtteranceSerializer(serializers.ModelSerializer):
    edited = serializers.BooleanField(read_only=True)

    class Meta:
        model = Utterance
        fields = ["id", "index", "speaker", "start", "end", "text", "original_text", "words", "language",
                  "verified", "edited", "edited_at"]
        read_only_fields = ["id", "index", "start", "end", "original_text", "words", "language", "edited", "edited_at"]

    def validate_speaker(self, spk):
        if spk is not None and self.instance is not None and spk.recording_id != self.instance.recording_id:
            raise serializers.ValidationError("Gapiruvchi boshqa yozuvga tegishli.")
        return spk


class RecordingListSerializer(serializers.ModelSerializer):
    utterance_count = serializers.IntegerField(read_only=True, default=None)
    verified_count = serializers.IntegerField(read_only=True, default=None)
    speaker_count = serializers.IntegerField(read_only=True, default=None)
    elapsed_seconds = serializers.SerializerMethodField()
    human_speedup_x = serializers.SerializerMethodField()

    class Meta:
        model = Recording
        fields = ["id", "title", "case_number", "court_name", "hearing_date", "original_name", "duration",
                  "language", "status", "stage", "progress", "error", "created_at", "updated_at",
                  "processing_seconds", "processing_started_at", "stage_timings", "elapsed_seconds",
                  "human_speedup_x", "export_count", "utterance_count", "verified_count", "speaker_count"]

    def get_elapsed_seconds(self, obj):
        return metrics.elapsed_seconds(obj)

    def get_human_speedup_x(self, obj):
        if obj.status == Recording.Status.DONE and obj.duration > 0 and obj.processing_seconds > 0:
            wc_map = self.context.get("word_counts")
            wc = wc_map.get(obj.pk, 0) if wc_map is not None else metrics.count_words(
                obj.utterances.values_list("text", flat=True)
            )
            hs = metrics.estimate_human_seconds(obj.duration, wc)
            return round(hs / obj.processing_seconds, 1) if hs > 0 else None
        return None


class RecordingDetailSerializer(serializers.ModelSerializer):
    speakers = SpeakerSerializer(many=True, read_only=True)
    utterances = UtteranceSerializer(many=True, read_only=True)
    audio_url = serializers.SerializerMethodField()
    stats = serializers.SerializerMethodField()
    elapsed_seconds = serializers.SerializerMethodField()

    class Meta:
        model = Recording
        fields = ["id", "title", "case_number", "court_name", "hearing_date", "presiding_judge", "secretary",
                  "original_name", "duration", "language", "num_speakers", "status", "stage", "progress", "error",
                  "detected_language", "processing_seconds", "processing_started_at", "stage_timings",
                  "elapsed_seconds", "created_at", "audio_url", "speakers", "utterances",
                  "stats", "export_count", "last_exported_at", "sha256"]
        read_only_fields = ["original_name", "duration", "status", "stage", "progress", "error",
                            "detected_language", "processing_seconds", "processing_started_at", "stage_timings",
                            "elapsed_seconds", "created_at", "language", "num_speakers",
                            "export_count", "last_exported_at", "sha256"]

    def get_audio_url(self, obj):
        if not obj.playback_file:
            return None
        ver = f"?v={int(obj.updated_at.timestamp())}" if obj.updated_at else ""
        return f"/api/recordings/{obj.pk}/audio/{ver}"

    def get_elapsed_seconds(self, obj):
        return metrics.elapsed_seconds(obj)

    def get_stats(self, obj):
        utts = list(obj.utterances.all())
        spks = list(obj.speakers.all())
        word_count = metrics.count_words(u.text for u in utts)
        return {
            "utterances": len(utts),
            "verified": sum(u.verified for u in utts),
            "edited": sum(u.text != u.original_text for u in utts),
            "words": word_count,
            "benchmark": metrics.recording_benchmark(
                obj,
                word_count=word_count,
                speaker_count=len(spks),
                utterance_count=len(utts),
            ),
        }


class RecordingCreateSerializer(serializers.ModelSerializer):
    file = serializers.FileField(write_only=True)

    class Meta:
        model = Recording
        fields = ["id", "title", "case_number", "court_name", "hearing_date", "presiding_judge", "secretary",
                  "language", "num_speakers", "file"]
        extra_kwargs = {"title": {"required": False, "allow_blank": True}}

    def validate_file(self, f):
        ext = Path(f.name).suffix.lower()
        if ext not in ALLOWED_EXT:
            raise serializers.ValidationError(f"Bu format qo'llanmaydi ({ext}). Ruxsat: {', '.join(sorted(ALLOWED_EXT))}")
        if f.size > settings.AIP_MAX_UPLOAD_MB * 1024 * 1024:
            raise serializers.ValidationError(f"Fayl {settings.AIP_MAX_UPLOAD_MB} MB dan katta.")
        return f

    def validate_num_speakers(self, v):
        if v is not None and not (1 <= v <= 12):
            raise serializers.ValidationError("1 dan 12 gacha bo'lishi kerak.")
        return v

    def create(self, data):
        f = data.pop("file")
        if not data.get("title"):
            data["title"] = Path(f.name).stem[:255]
        rec = Recording(owner=self.context["request"].user, original_name=f.name[:255], **data)
        rec.original_file.save(f.name, f, save=False)
        from .pipeline import has_audio_stream, probe_duration
        if not has_audio_stream(Path(rec.original_file.path)):
            rec.original_file.delete(save=False)
            raise serializers.ValidationError({"file": "Faylda audio topilmadi yoki fayl buzilgan."})
        rec.duration = round(probe_duration(rec.original_file.path), 2)
        from .audit import file_sha256, log
        rec.sha256 = file_sha256(rec.original_file.path)
        rec.save()
        log(rec, self.context["request"].user, AuditEvent.Action.UPLOAD,
            after={"file": rec.original_name, "sha256": rec.sha256, "duration": rec.duration})
        return rec
