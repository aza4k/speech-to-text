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
_whisper = None
_diar_cache: dict = {}


def get_whisper(model_path: str, compute_type: str, threads: int):
    global _whisper
    with _lock:
        if _whisper is None:
            from faster_whisper import WhisperModel
            log.info("STT model yuklanmoqda: %s", model_path)
            _whisper = WhisperModel(model_path, device="cpu", compute_type=compute_type, cpu_threads=threads)
        return _whisper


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


ALLOWED_LANGS = ("uz", "ru")


def collapse_repeats(words, max_n: int = 4, min_rep: int = 3):
    """Whisper ba'zan bir iborani takrorlab yuboradi ("qo'lga ko'p qo'lga ko'p qo'lga ko'p").
    Ketma-ket >= min_rep marta takrorlangan 1..max_n so'zli iborani bittaga qisqartiradi."""
    words = list(words)
    key = [w.word.strip().lower().strip(".,!?") for w in words]
    i, out = 0, []
    while i < len(words):
        collapsed = False
        for n in range(1, max_n + 1):
            if i + n * min_rep > len(words):
                break
            reps = 1
            while i + (reps + 1) * n <= len(words) and key[i + reps * n: i + (reps + 1) * n] == key[i: i + n]:
                reps += 1
            if reps >= min_rep:
                out.extend(words[i: i + n])
                i += reps * n
                collapsed = True
                break
        if not collapsed:
            out.append(words[i])
            i += 1
    return out


def pick_language(model, clip: np.ndarray) -> tuple[str, float]:
    """Faqat o'zbek va rus orasidan tanlaydi (boshqa tillar ehtimoli e'tiborga olinmaydi)."""
    _, _, probs = model.detect_language(audio=clip)
    p = {k: v for k, v in probs if k in ALLOWED_LANGS}
    lang = max(ALLOWED_LANGS, key=lambda k: p.get(k, 0.0))
    total = sum(p.values()) or 1.0
    return lang, p.get(lang, 0.0) / total


def transcribe_chunks(audio: np.ndarray, chunks: list[tuple[float, float, int]], cfg: dict,
                      progress: ProgressFn) -> tuple[list["Word"], list[tuple[float, float, str]], str]:
    model = get_whisper(cfg["stt_model"], cfg["compute"], cfg["threads"])
    duration = len(audio) / SR
    forced = cfg.get("language") if cfg.get("language") in ALLOWED_LANGS else None

    # Umumiy til (qisqa bo'laklar uchun): yozuvning dastlabki 30 soniyasi bo'yicha
    default_lang = forced or pick_language(model, audio[: SR * 30])[0]
    spk_lang: dict[int, str] = {}
    lang_count: dict[str, float] = {}

    words: list[Word] = []
    chunk_langs: list[tuple[float, float, str]] = []
    pad = 0.25
    for n, (s, e, spk) in enumerate(chunks):
        a0, a1 = int(max(0.0, s - pad) * SR), int(min(duration, e + pad) * SR)
        clip = audio[a0:a1]
        offset = a0 / SR
        if forced:
            lang = forced
        else:
            lang, conf = pick_language(model, clip)
            long_enough = e - s >= 2.5
            if conf < (0.65 if long_enough else 0.85):
                # Ishonch past (ko'pincha qisqa bo'lak): oldingi bo'lak yaqin bo'lsa uning tilini,
                # bo'lmasa shu gapiruvchining oldingi tilini olamiz.
                prev = chunk_langs[-1] if chunk_langs else None
                if prev and s - prev[1] < 1.5:
                    lang = prev[2]
                else:
                    lang = spk_lang.get(spk, default_lang if not long_enough else lang)
        spk_lang[spk] = lang
        lang_count[lang] = lang_count.get(lang, 0.0) + (e - s)

        segments, _ = model.transcribe(
            clip,
            language=lang,
            beam_size=cfg.get("beam", 1),
            word_timestamps=True,
            vad_filter=False,  # bo'lak allaqachon nutq
            condition_on_previous_text=False,
            temperature=[0.0, 0.4],  # qayta dekodlashni cheklaymiz (tezlik)
            hallucination_silence_threshold=1.5,
            no_speech_threshold=0.6,
        )
        for seg in segments:
            if seg.no_speech_prob > 0.8 and seg.avg_logprob < -0.8:
                continue  # sukunatdagi "gallyutsinatsiya"
            for w in collapse_repeats(seg.words or []):
                if not w.word.strip():
                    continue
                ws, we = offset + float(w.start), offset + float(w.end)
                mid = (ws + we) / 2
                if mid < s - 0.05 or mid > e + 0.05:  # padding ichidagi so'z — qo'shni bo'lakka tegishli
                    continue
                words.append(Word(w=w.word, s=ws, e=we, speaker=spk, p=float(w.probability)))
        chunk_langs.append((s, e, lang))
        progress(30 + int(65 * (n + 1) / max(len(chunks), 1)), "Nutq matnga aylantirilmoqda")

    main_lang = max(lang_count, key=lang_count.get) if lang_count else default_lang
    return words, chunk_langs, main_lang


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
