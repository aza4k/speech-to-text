from django.contrib import admin
from django.db.models import Count, Prefetch

from . import metrics
from .models import Recording, Speaker, Utterance


class SpeakerInline(admin.TabularInline):
    model = Speaker
    extra = 0


@admin.register(Recording)
class RecordingAdmin(admin.ModelAdmin):
    list_display = [
        "id", "title", "status", "progress", "audio_duration_col", "ai_time_col",
        "speakers_col", "utterances_col", "realtime_col", "human_speedup_col",
        "time_saved_col", "created_at",
    ]
    list_filter = ["status", "language"]
    search_fields = ["title", "case_number", "court_name"]
    readonly_fields = ["processing_started_at", "processing_seconds", "stage_timings", "benchmark_summary"]
    inlines = [SpeakerInline]

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .annotate(
                _speaker_count=Count("speakers", distinct=True),
                _utterance_count=Count("utterances", distinct=True),
            )
            .prefetch_related(
                Prefetch("utterances", queryset=Utterance.objects.only("recording_id", "text"))
            )
        )

    def _bench(self, obj) -> dict:
        wc = metrics.count_words(u.text for u in obj.utterances.all())
        sc = getattr(obj, "_speaker_count", None)
        if sc is None:
            sc = obj.speakers.count()
        uc = getattr(obj, "_utterance_count", None)
        if uc is None:
            uc = obj.utterances.count()
        return metrics.recording_benchmark(obj, word_count=wc, speaker_count=sc, utterance_count=uc)

    @admin.display(description="Audio uzunligi", ordering="duration")
    def audio_duration_col(self, obj):
        return metrics.format_duration_exact(obj.duration)

    @admin.display(description="Ishlov vaqti", ordering="processing_seconds")
    def ai_time_col(self, obj):
        if obj.status == Recording.Status.PROCESSING:
            el = metrics.elapsed_seconds(obj)
            return f"{metrics.format_duration_exact(el)} (jarayonda)"
        return metrics.format_duration_exact(obj.processing_seconds)

    @admin.display(description="Gapiruvchilar", ordering="_speaker_count")
    def speakers_col(self, obj):
        return getattr(obj, "_speaker_count", 0)

    @admin.display(description="Jumlalar", ordering="_utterance_count")
    def utterances_col(self, obj):
        return getattr(obj, "_utterance_count", 0)

    @admin.display(description="Real vaqtdan")
    def realtime_col(self, obj):
        bm = self._bench(obj)
        return f"{bm['realtime_x']}×" if bm["realtime_x"] else "—"

    @admin.display(description="Odamdan tez")
    def human_speedup_col(self, obj):
        bm = self._bench(obj)
        return f"{bm['human_speedup_x']}× tezroq" if bm["human_speedup_x"] else "—"

    @admin.display(description="Tejalgan vaqt")
    def time_saved_col(self, obj):
        bm = self._bench(obj)
        if not bm["human_speedup_x"]:
            return "—"
        return f"{metrics.format_duration_exact(bm['time_saved_seconds'])} ({bm['time_saved_pct']}%)"

    @admin.display(description="Samaradorlik xulosasi")
    def benchmark_summary(self, obj):
        bm = self._bench(obj)
        lines = [
            f"Audio uzunligi: {metrics.format_duration_exact(bm['duration'])}",
            f"Ishlov vaqti: {metrics.format_duration_exact(bm['processing_seconds'])}",
            f"Gapiruvchilar: {bm['speaker_count']} | Jumlalar: {bm['utterance_count']} | So'zlar: {bm['word_count']}",
        ]
        if bm["human_speedup_x"]:
            lines.extend([
                f"Kotib bahosi ({bm['human_wpm']} so'z/daq): ~{metrics.format_duration_exact(bm['human_seconds'])}",
                f"Real vaqtdan tezlik: {bm['realtime_x']}×",
                f"Odamdan tezlik: {bm['human_speedup_x']}× tezroq",
                f"Tejalgan vaqt: {metrics.format_duration_exact(bm['time_saved_seconds'])} ({bm['time_saved_pct']}%)",
                f"Tizim tezligi: {bm['ai_wpm']} so'z/daq (Kotib: ~{bm['human_wpm']} so'z/daq)",
            ])
        if bm["stage_timings"]:
            stage_parts = [
                f"  • {metrics.STAGE_LABELS.get(k, k)}: {metrics.format_duration_exact(v)}"
                for k, v in bm["stage_timings"].items()
                if k != "total"
            ]
            if stage_parts:
                lines.append("Bosqichlar:")
                lines.extend(stage_parts)
        return "\n".join(lines)


@admin.register(Utterance)
class UtteranceAdmin(admin.ModelAdmin):
    list_display = ["id", "recording", "index", "speaker", "start", "end", "verified"]
    list_filter = ["verified"]
    search_fields = ["text"]
