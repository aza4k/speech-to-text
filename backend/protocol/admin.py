from django.contrib import admin

from .models import Recording, Speaker, Utterance


class SpeakerInline(admin.TabularInline):
    model = Speaker
    extra = 0


@admin.register(Recording)
class RecordingAdmin(admin.ModelAdmin):
    list_display = ["id", "title", "case_number", "owner", "status", "progress", "duration", "created_at"]
    list_filter = ["status", "language"]
    search_fields = ["title", "case_number", "court_name"]
    inlines = [SpeakerInline]


@admin.register(Utterance)
class UtteranceAdmin(admin.ModelAdmin):
    list_display = ["id", "recording", "index", "speaker", "start", "end", "verified"]
    list_filter = ["verified"]
    search_fields = ["text"]
