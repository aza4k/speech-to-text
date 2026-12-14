"""Audio → gapiruvchilar → matn → vaqtga bog'langan jumlalar.

Bu modul Django'ga bog'liq emas (faqat `run_pipeline` progress callback oladi),
shuning uchun alohida sinash oson.
"""
from __future__ import annotations

import logging
import re
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from . import stt

log = logging.getLogger(__name__)
SR = 16000

ProgressFn = Callable[[int, str], None]


# ---------------------------------------------------------------- audio

def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


def load_audio(path: Path) -> np.ndarray:
    """Istalgan formatdagi audioni 16 kHz mono float32 ga o'giradi (ffmpeg)."""
    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError("Audioni o'qib bo'lmadi: " + proc.stderr.decode(errors="ignore")[-500:])
    audio = np.frombuffer(proc.stdout, np.float32).copy()
    if audio.size < SR // 2:
        raise RuntimeError("Audio juda qisqa yoki bo'sh.")
    return audio


def has_audio_stream(path: Path) -> bool:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    return out.returncode == 0 and bool(out.stdout.strip())


def write_peaks(src: Path, dst: Path, bins: int = 1200) -> list[float]:
    """Pleyer to'lqin shakli uchun: audioni `bins` bo'lakka bo'lib, har biridagi cho'qqi amplituda (0..1)."""
    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-ac", "1", "-ar", "4000", "-f", "f32le", "-"],
        capture_output=True, check=True,
    )
    a = np.abs(np.frombuffer(proc.stdout, np.float32))
    if a.size == 0:
        peaks: list[float] = []
    else:
        n = min(bins, a.size)
        edges = np.linspace(0, a.size, n + 1).astype(int)
        raw = np.array([a[edges[i]:edges[i + 1]].max(initial=0.0) for i in range(n)])
        ref = np.percentile(raw, 98) or 1.0  # bitta baland shovqin hammasini "bosib" qo'ymasin
        peaks = [round(float(min(v / ref, 1.0)) ** 0.7, 3) for v in raw]
    import json
    dst.write_text(json.dumps(peaks))
    return peaks


def make_playback(src: Path, dst: Path) -> None:
    """Brauzerda aniq vaqtga o'tish (seek) uchun CBR MP3 yaratadi.

    VBR MP3 da brauzer vaqtni taxmin qiladi va jumla boshiga noaniq o'tadi,
    shuning uchun doimiy bitreyt (CBR) ishlatamiz.
    """
    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "24000",
         "-c:a", "libmp3lame", "-b:a", "48k", "-write_xing", "0", str(dst)],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError("Audio konvertatsiya xatosi: " + proc.stderr.decode(errors="ignore")[-500:])


# ---------------------------------------------------------------- models (worker ichida bir marta yuklanadi)

_lock = threading.Lock()
_diar_cache: dict = {}


def get_diarizer(seg_model: str, emb_model: str, num_speakers: int | None, threshold: float, threads: int):
    import sherpa_onnx

    key = (num_speakers or -1, threshold)
    with _lock:
        if key not in _diar_cache:
            cfg = sherpa_onnx.OfflineSpeakerDiarizationConfig(
                segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
                    pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=seg_model),
                    num_threads=threads,
                ),
                embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=emb_model, num_threads=threads),
                clustering=sherpa_onnx.FastClusteringConfig(num_clusters=num_speakers or -1, threshold=threshold),
                min_duration_on=0.3,
                min_duration_off=0.5,
            )
            if not cfg.validate():
                raise RuntimeError("Diarizatsiya modeli sozlamalari noto'g'ri (model fayllari topilmadi?)")
            _diar_cache.clear()  # xotirada faqat bittasini ushlaymiz
            _diar_cache[key] = sherpa_onnx.OfflineSpeakerDiarization(cfg)
        return _diar_cache[key]


# ---------------------------------------------------------------- natija tuzilmalari

@dataclass
class Word:
    w: str
    s: float
    e: float
    speaker: int = -1
    p: float = 1.0  # modelning so'zga ishonchi (0..1)


@dataclass
class Utt:
    speaker: int
    start: float
    end: float
    words: list[Word] = field(default_factory=list)
    language: str = ""

    @property
    def text(self) -> str:
        return "".join(w.w for w in self.words).strip()


@dataclass
class PipelineResult:
    duration: float
    language: str
    speakers: list[int]
    utterances: list[Utt]
    voices: dict = field(default_factory=dict)  # speaker -> (embedding, seconds)


# ---------------------------------------------------------------- bosqichlar

def diarize(audio: np.ndarray, cfg: dict, progress: ProgressFn) -> list[tuple[float, float, int]]:
    sd = get_diarizer(cfg["seg_model"], cfg["emb_model"], cfg.get("num_speakers"), cfg["threshold"], cfg["threads"])
    if sd.sample_rate != SR:
        raise RuntimeError("Diarizatsiya modeli 16 kHz kutmoqda")

    def cb(done, total):
        progress(5 + int(25 * done / max(total, 1)), "Gapiruvchilar ajratilmoqda")
        return 0

    result = sd.process(audio, callback=cb).sort_by_start_time()
    return [(seg.start, seg.end, seg.speaker) for seg in result]


def make_chunks(turns: list[tuple[float, float, int]], duration: float,
                merge_gap: float = 1.0, max_len: float = 28.0, min_len: float = 0.4) -> list[tuple[float, float, int]]:
    """Diarizatsiya bo'laklarini STT uchun bo'laklarga aylantiradi.

    - ustma-ust tushgan bo'laklar kesiladi (bir audio ikki marta matnga aylanmasin);
    - bir gapiruvchining yaqin bo'laklari birlashtiriladi (kontekst va tezlik uchun).
    """
    clean: list[list] = []
    for s, e, spk in sorted(turns):
        if clean and s < clean[-1][1]:
            if e <= clean[-1][1]:
                continue  # to'liq ichida — oldingi bo'lak qamrab olgan
            mid = (s + clean[-1][1]) / 2  # chegarani ustma-ust qismning o'rtasiga qo'yamiz
            clean[-1][1] = mid
            s = mid
        if e - s < min_len:
            continue
        clean.append([s, e, spk])
    clean = [c for c in clean if c[1] - c[0] >= min_len]
    merged: list[list] = []
    for s, e, spk in clean:
        if merged and merged[-1][2] == spk and s - merged[-1][1] <= merge_gap and e - merged[-1][0] <= max_len:
            merged[-1][1] = e
        else:
            merged.append([s, e, spk])
    return [(max(0.0, s), min(duration, e), spk) for s, e, spk in merged]


ALLOWED_LANGS = stt.LANGS
collapse_repeats = stt.collapse_repeats  # orqaga moslik (testlar va eski importlar)


def transcribe_chunks(audio: np.ndarray, chunks: list[tuple[float, float, int]], cfg: dict,
                      progress: ProgressFn) -> tuple[list["Word"], list[tuple[float, float, str]], str]:
    """Har bir bo'lakni tilini aniqlab (uz/ru), mos modelda matnga aylantiradi. Batafsil: stt.py."""
    engine = stt.Engine.from_cfg(cfg)
    duration = len(audio) / SR
    forced = cfg.get("language") if cfg.get("language") in ALLOWED_LANGS else None
    ctx = stt.LangContext(forced=forced)

    words: list[Word] = []
    chunk_langs: list[tuple[float, float, str]] = []
    switched = 0
    pad = 0.25
    for n, (s, e, spk) in enumerate(chunks):
        a0, a1 = int(max(0.0, s - pad) * SR), int(min(duration, e + pad) * SR)
        clip = audio[a0:a1]
        offset = a0 / SR
        res = stt.transcribe_clip(engine, clip, ctx, spk=spk, start=s, end=e)
        if len(res.tried) > 1 and res.lang != res.tried[0]:
            switched += 1
        for w in res.words:
            ws, we = offset + w.s, offset + w.e
            mid = (ws + we) / 2
            if mid < s - 0.05 or mid > e + 0.05:  # padding ichidagi so'z — qo'shni bo'lakka tegishli
                continue
            words.append(Word(w=w.w, s=ws, e=we, speaker=spk, p=w.p))
        chunk_langs.append((s, e, res.lang))
        progress(30 + int(65 * (n + 1) / max(len(chunks), 1)), "Nutq matnga aylantirilmoqda")
    if switched:
        log.info("Til tekshiruvi %d ta bo'lakda dastlabki tanlovni tuzatdi", switched)
    return words, chunk_langs, ctx.main_lang


SENT_END = (".", "?", "!", "…")


def group_utterances(words: list[Word], seg_langs: list[tuple], max_len: float = 25.0, pause: float = 1.2) -> list[Utt]:
    """So'zlarni jumlalarga yig'adi: gapiruvchi almashsa, uzun pauza bo'lsa yoki
    jumla tugab, bo'lak juda uzun bo'lsa — yangi jumla boshlanadi."""
    utts: list[Utt] = []
    cur: Utt | None = None
    for w in words:
        new = (
            cur is None
            or w.speaker != cur.speaker
            or w.s - cur.end > pause
            or (cur.end - cur.start > max_len)
            or (cur.words and cur.words[-1].w.strip().endswith(SENT_END) and cur.end - cur.start > 8)
        )
        if new:
            cur = Utt(speaker=w.speaker, start=w.s, end=w.e)
            utts.append(cur)
        cur.words.append(w)
        cur.end = max(cur.end, w.e)
    # har bir jumlaning tili — u tushgan whisper segmentining tili
    for u in utts:
        mid = (u.start + u.end) / 2
        for s, e, lang in seg_langs:
            if s - 0.5 <= mid <= e + 0.5:
                u.language = lang
                break
    return utts


_PUNCT_ONLY = re.compile(r"^[\s.,!?…;:]+$")


def clean_punctuation(utts: list[Utt]) -> None:
    """Whisper ba'zan alohida tinish belgisini qo'shadi ("mumkin. ."): yolg'iz belgini oldingi so'zga
    yopishtiramiz, oldingi so'z allaqachon tinish belgisi bilan tugasa — tashlab yuboramiz."""
    for u in utts:
        out: list[Word] = []
        for w in u.words:
            if _PUNCT_ONLY.match(w.w) and out:
                prev = out[-1]
                if not prev.w.rstrip()[-1:] in ".,!?…;:":
                    prev.w = prev.w.rstrip() + w.w.strip()[:1]
                    prev.e = max(prev.e, w.e)
                continue
            if _PUNCT_ONLY.match(w.w):  # jumla boshidagi yolg'iz belgi
                continue
            out.append(w)
        u.words = out


def capitalize_sentences(utts: list[Utt]) -> None:
    """Model matnni kichik harf bilan yozadi; bayonnoma uchun gap boshini katta harf qilamiz."""
    for u in utts:
        start_of_sentence = True
        for w in u.words:
            core = w.w.lstrip()
            if start_of_sentence and core[:1].isalpha():
                lead = w.w[: len(w.w) - len(core)]
                w.w = lead + core[0].upper() + core[1:]
            if core:
                start_of_sentence = core.rstrip("\"»)").endswith(SENT_END)


def relabel(utts: list[Utt]) -> list[int]:
    """Gapiruvchilarni birinchi chiqish tartibida 0,1,2... deb qayta raqamlaydi."""
    mapping: dict[int, int] = {}
    for u in utts:
        if u.speaker not in mapping:
            mapping[u.speaker] = len(mapping)
        u.speaker = mapping[u.speaker]
        for w in u.words:
            w.speaker = u.speaker
    return list(range(len(mapping)))


def run_pipeline(audio_path: Path, cfg: dict, progress: ProgressFn) -> PipelineResult:
    progress(2, "Audio tayyorlanmoqda")
    audio = load_audio(audio_path)
    duration = len(audio) / SR

    turns = diarize(audio, cfg, progress)
    log.info("Diarizatsiya: %d bo'lak, %d gapiruvchi", len(turns), len({t[2] for t in turns}))
    if not turns:  # nutq topilmadi yoki diarizatsiya ishlamadi — butun audio bitta gapiruvchi
        turns = [(0.0, duration, 0)]

    progress(30, "Nutq matnga aylantirilmoqda")
    chunks = make_chunks(turns, duration)
    words, chunk_langs, lang = transcribe_chunks(audio, chunks, cfg, progress)

    progress(97, "Jumlalar tuzilmoqda")
    utts = group_utterances(words, chunk_langs)
    clean_punctuation(utts)
    utts = [u for u in utts if u.words]
    capitalize_sentences(utts)
    speakers = relabel(utts)

    # Har bir gapiruvchining ovoz izi — tanish ovozlar bilan solishtirish uchun
    voices = {}
    if cfg.get("emb_model"):
        from . import voice
        for spk in speakers:
            spans = [(u.start, u.end) for u in utts if u.speaker == spk]
            secs = sum(e - s for s, e in spans)
            try:
                emb = voice.embed(cfg["emb_model"], voice.collect(audio, spans))
            except Exception:  # noqa: BLE001 — ovoz izi ixtiyoriy
                log.warning("Ovoz izi hisoblanmadi (gapiruvchi %s)", spk)
                emb = None
            voices[spk] = (emb, round(secs, 1))
    return PipelineResult(duration=duration, language=lang, speakers=speakers, utterances=utts, voices=voices)
