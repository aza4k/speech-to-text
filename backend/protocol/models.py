import uuid
from pathlib import Path

from django.conf import settings
from django.db import models


def upload_path(instance, filename):
    ext = Path(filename).suffix.lower()[:10] or ".bin"
    return f"recordings/{instance.uid}/original{ext}"


class Recording(models.Model):
    """Bitta sud majlisi audio yozuvi."""

    class Status(models.TextChoices):
        PENDING = "pending", "Navbatda"
        PROCESSING = "processing", "Qayta ishlanmoqda"
        DONE = "done", "Tayyor"
        ERROR = "error", "Xato"

    class Language(models.TextChoices):
        AUTO = "auto", "Avto (aralash uz/ru)"
        UZ = "uz", "O'zbek"
        RU = "ru", "Rus"

    uid = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recordings")

    # Bayonnoma rekvizitlari
    title = models.CharField("Nomi", max_length=255)
    case_number = models.CharField("Ish raqami", max_length=100, blank=True)
    court_name = models.CharField("Sud nomi", max_length=255, blank=True)
    hearing_date = models.DateField("Majlis sanasi", null=True, blank=True)
    presiding_judge = models.CharField("Raislik qiluvchi", max_length=255, blank=True)
    secretary = models.CharField("Kotib", max_length=255, blank=True)

    # Audio
    original_file = models.FileField(upload_to=upload_path)
    original_name = models.CharField(max_length=255, blank=True)
    playback_file = models.CharField(max_length=500, blank=True)  # MEDIA_ROOT ga nisbatan yo'l
    duration = models.FloatField(default=0)

    # Qayta ishlash parametrlari va holati
    language = models.CharField(max_length=8, choices=Language.choices, default=Language.AUTO)
    num_speakers = models.PositiveSmallIntegerField(null=True, blank=True)  # bilinsa — aniqroq ajratadi
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    stage = models.CharField(max_length=255, blank=True)
    progress = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)
    detected_language = models.CharField(max_length=8, blank=True)
    processing_seconds = models.FloatField(default=0)
    processing_started_at = models.DateTimeField(null=True, blank=True)
    stage_timings = models.JSONField(default=dict, blank=True)
    sha256 = models.CharField("Audio raqamli izi (SHA-256)", max_length=64, blank=True, db_index=True)
    export_count = models.PositiveIntegerField(default=0)
    last_exported_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    @property
    def work_dir(self) -> Path:
        return Path(settings.MEDIA_ROOT) / "recordings" / str(self.uid)


class VoiceProfile(models.Model):
    """Kotib eslab qolgan tanish ovoz (masalan, raislik qiluvchi yoki kotibning o'zi)."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="voice_profiles")
    name = models.CharField(max_length=255)
    embedding = models.JSONField()
    seconds = models.FloatField(default=0)  # izni hosil qilgan nutq davomiyligi
    source_recording = models.ForeignKey("Recording", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]


class Speaker(models.Model):
    recording = models.ForeignKey(Recording, on_delete=models.CASCADE, related_name="speakers")
    label = models.CharField(max_length=32)          # tizim bergan nom: "Gapiruvchi 1"
    name = models.CharField(max_length=255, blank=True)  # kotib bergan nom: "Raislik qiluvchi", "Guvoh"
    order = models.PositiveSmallIntegerField(default=0)
    embedding = models.JSONField(null=True, blank=True)  # shu majlisdagi ovoz izi
    voice_seconds = models.FloatField(default=0)
    matched_profile = models.ForeignKey(VoiceProfile, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    match_score = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["order"]

    @property
    def display_name(self):
        return self.name or self.label


class Utterance(models.Model):
    """Bir gapiruvchining audiodagi vaqtga bog'langan bitta jumlasi."""

    recording = models.ForeignKey(Recording, on_delete=models.CASCADE, related_name="utterances")
    speaker = models.ForeignKey(Speaker, on_delete=models.SET_NULL, null=True, blank=True, related_name="utterances")
    index = models.PositiveIntegerField()
    start = models.FloatField()
    end = models.FloatField()
    text = models.TextField()
    original_text = models.TextField()   # AI bergan asl matn (tahrir tarixini ko'rsatish uchun)
    words = models.JSONField(default=list)  # [{"w": "so'z", "s": 1.2, "e": 1.5}, ...]
    language = models.CharField(max_length=8, blank=True)
    verified = models.BooleanField(default=False)  # kotib audio bilan tekshirdi
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["index"]
        indexes = [models.Index(fields=["recording", "start"])]

    @property
    def edited(self):
        return self.text != self.original_text


class AuditEvent(models.Model):
    """Bayonnoma loyihasidagi har bir o'zgarish: kim, qachon, nimani (oldin → keyin)."""

    class Action(models.TextChoices):
        UPLOAD = "upload", "Yozuv yuklandi"
        PROCESSED = "processed", "Matnga aylantirildi"
        REPROCESS = "reprocess", "Qayta ishlashga yuborildi"
        EDIT_TEXT = "edit_text", "Matn tahrirlandi"
        VERIFY = "verify", "Tekshirildi deb belgilandi"
        UNVERIFY = "unverify", "Tekshiruv belgisi olindi"
        CHANGE_SPEAKER = "change_speaker", "Jumla gapiruvchisi o'zgartirildi"
        RENAME_SPEAKER = "rename_speaker", "Ishtirokchi nomlandi"
        MERGE_SPEAKERS = "merge_speakers", "Ishtirokchilar birlashtirildi"
        META = "meta", "Rekvizitlar o'zgartirildi"
        EXPORT = "export", "Bayonnoma yuklab olindi"
        INTEGRITY = "integrity", "Audio yaxlitligi tekshirildi"
        VOICE_ENROLL = "voice_enroll", "Ovoz eslab qolindi"

    recording = models.ForeignKey(Recording, on_delete=models.CASCADE, related_name="events")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=32, choices=Action.choices)
    utterance = models.ForeignKey(Utterance, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class LiveSession(models.Model):
    """Jonli rejim: yozish paytida audio bo'laklab yuboriladi va matn darhol chiqib boradi.

    Audio `MEDIA_ROOT/live/<uid>/audio.pcm` fayliga (16 kHz, mono, int16) qo'shib boriladi,
    `run_live` jarayoni uni o'qib, sukunat bo'yicha jumlalarga ajratadi va matnga aylantiradi.
    """

    class Status(models.TextChoices):
        ACTIVE = "active", "Yozilmoqda"
        FINISHING = "finishing", "Yakunlanmoqda"
        DONE = "done", "Tugadi"

    uid = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="live_sessions")
    language = models.CharField(max_length=8, default="auto")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    audio_bytes = models.BigIntegerField(default=0)
    cursor = models.FloatField(default=0)           # shu soniyagacha audio yakuniy matnga aylantirilgan
    segments = models.JSONField(default=list)       # [{"s": 0.0, "e": 2.1, "text": "...", "lang": "uz"}]
    partial = models.TextField(blank=True)          # hali yakunlanmagan jumla (taxminiy)
    error = models.TextField(blank=True)
    recording = models.ForeignKey(Recording, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    audio_at = models.DateTimeField(null=True, blank=True)  # oxirgi audio bo'lagi kelgan vaqt

    class Meta:
        ordering = ["-created_at"]

    @property
    def work_dir(self) -> Path:
        return Path(settings.MEDIA_ROOT) / "live" / str(self.uid)

    @property
    def pcm_path(self) -> Path:
        return self.work_dir / "audio.pcm"
