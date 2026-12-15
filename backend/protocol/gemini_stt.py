"""Google Gemini orqali nutqni matnga aylantirish (o'zbek tili va ko'p gapiruvchi uchun).

1-bosqich: `gemini-3.5-transcribe` (`uz-UZ`, `diarization_mode="speaker"`, so'z vaqtlari)
           asl audioda (15 MB gacha inline, kattaroq bo'lsa Files API) matn va gapiruvchilarni
           bir so'rovda aniqlaydi.
2-bosqich: `gemini-4-hydrogen` audioni ~6 daqiqalik oynalarda parallel eshitib, o'zbekcha imlo,
           ishtirokchi ismlari va yuridik atamalarni tuzatadi (structured JSON).
"""
from __future__ import annotations

import base64
import io
import json
import logging
import re
import subprocess
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import stt

log = logging.getLogger(__name__)
SR = stt.SR
MAX_INLINE_BYTES = 15 * 1024 * 1024
_MIME_BY_EXT = {
    ".mp3": "audio/mp3",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".m4a": "audio/m4a",
    ".aac": "audio/aac",
    ".webm": "audio/webm",
    ".opus": "audio/opus",
}
_LANG_MAP = {"uz": ["uz-UZ"], "ru": ["ru-RU"]}
_CYR = re.compile(r"[Ѐ-ӿ]")
_LAT = re.compile(r"[A-Za-z]")
_UZ_CYR_ONLY = set("ўқғҳЎҚҒҲ")
_PUNCT_SPACE = re.compile(r"([.?!])([A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ])")
_SPK_NUM = re.compile(r"(\d+)")

_CYR_MAP = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ж": "j", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x",
    "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "'", "ы": "i", "ь": "",
    "э": "e", "ю": "yu", "я": "ya", "ё": "yo", "ў": "o'", "қ": "q", "ғ": "g'",
    "ҳ": "h",
}

_REFINE_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "idx": {"type": "integer"},
                    "text": {"type": "string"},
                },
                "required": ["idx", "text"],
            },
        },
    },
    "required": ["items"],
}


@dataclass
class GWord:
    w: str
    s: float
    e: float
    p: float = 1.0
    speaker: int | None = None


def cyrillic_to_uzbek_latin(text: str) -> str:
    """Kirill yozuvidagi o'zbekcha so'zlarni lotin yozuviga o'giradi."""
    if not text or not _CYR.search(text):
        return text
    out: list[str] = []
    n = len(text)
    for i, ch in enumerate(text):
        low = ch.lower()
        if low == "е":
            prev = text[i - 1].lower() if i > 0 else ""
            rep = "ye" if (i == 0 or not prev.isalpha() or prev in "аеёиоуыэюяў") else "e"
        elif low in _CYR_MAP:
            rep = _CYR_MAP[low]
        else:
            out.append(ch)
            continue
        if ch.isupper() and rep:
            nxt = text[i + 1] if i + 1 < n else ""
            rep = rep.upper() if nxt.isupper() and len(rep) > 1 else (rep[0].upper() + rep[1:])
        out.append(rep)
    return "".join(out)


def has_foreign_script(text: str) -> bool:
    """Lotin va kirilldan boshqa alifbo (bengal, telugu, grek, arab va h.k.) bor-yo'qligini tekshiradi."""
    for ch in text or "":
        if not ch.isalpha():
            continue
        code = ord(ch)
        is_lat = (0x0041 <= code <= 0x024F) or (0x1E00 <= code <= 0x1EFF)
        is_cyr = 0x0400 <= code <= 0x04FF
        if not (is_lat or is_cyr):
            return True
    return False


def fix_punctuation_spacing(text: str) -> str:
    """Tinish belgisidan keyin qolib ketgan bo'shliqni qo'shadi ('tayyormisiz?yaxshi.' -> '...miz? Yaxshi.')."""
    if not text:
        return ""
    return _PUNCT_SPACE.sub(lambda m: f"{m.group(1)} {m.group(2).upper()}", text)


def sanitize_text(text: str, *, uz_only: bool = False) -> str:
    """Chet alifbo tokenlarini olib tashlaydi, tinish bo'shliqlarini va kerak bo'lsa lotin alifbosini tuzatadi."""
    tokens = [tok for tok in (text or "").split() if not has_foreign_script(tok)]
    cleaned = fix_punctuation_spacing(" ".join(tokens))
    if uz_only:
        cleaned = cyrillic_to_uzbek_latin(cleaned)
    return cleaned.strip()


def sanitize_bilingual_text(text: str, *, forced_lang: str | None = None) -> str:
    """O'zbek (lotin) va rus (kirill) tillarini buzmasdan matnni tozalaydi."""
    tokens = [tok for tok in (text or "").split() if not has_foreign_script(tok)]
    cleaned = fix_punctuation_spacing(" ".join(tokens)).strip()
    if not cleaned:
        return ""
    if forced_lang == "ru":
        return cleaned
    if forced_lang == "uz":
        return cyrillic_to_uzbek_latin(cleaned)
    # Avto rejimda: agar jumla o'zbekcha bo'lsa (lotin yoki ў/қ/ғ/ҳ bo'lsa) — lotinga o'giramiz, ruscha kirillga tegmaymiz
    if detect_script_lang(cleaned) == "uz" and _CYR.search(cleaned):
        return cyrillic_to_uzbek_latin(cleaned)
    return cleaned


def normalize_audio(clip: np.ndarray) -> np.ndarray:
    """Past ovozli yozuvlarni klipingsiz me'yorga keltiradi."""
    if clip.size == 0:
        return clip
    peak = float(np.max(np.abs(clip)))
    if 1e-4 < peak < 0.85:
        return (clip * (0.90 / peak)).astype(np.float32)
    return clip


def float32_to_wav_bytes(clip: np.ndarray, sr: int = SR) -> bytes:
    """Mono float32 [-1, 1] signalni xotira ichida 16-bit PCM WAV baytlariga o'giradi."""
    pcm16 = (np.clip(clip, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16)
    return buf.getvalue()


def encode_audio_inline(clip: np.ndarray, sr: int = SR) -> tuple[str, str]:
    """Inline yuborish uchun (base64, mime_type). 45 s dan uzun audioni 128k MP3 ga siqadi."""
    if len(clip) > 45 * sr:
        try:
            proc = subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-f", "f32le", "-ar", str(sr),
                 "-ac", "1", "-i", "-", "-b:a", "128k", "-f", "mp3", "-"],
                input=clip.astype("<f4").tobytes(),
                capture_output=True,
                timeout=60,
            )
            if proc.returncode == 0 and proc.stdout:
                return base64.b64encode(proc.stdout).decode("ascii"), "audio/mp3"
        except (OSError, subprocess.SubprocessError):
            pass
    return base64.b64encode(float32_to_wav_bytes(clip, sr)).decode("ascii"), "audio/wav"


def encode_source_or_clip(clip: np.ndarray, audio_path: Path | None = None, sr: int = SR) -> tuple[str, str]:
    """Asl audio fayl <= 15 MB va qo'llab-quvvatlanadigan formatda bo'lsa, qayta siqmasdan yuboradi."""
    if audio_path:
        p = Path(audio_path)
        mime = _MIME_BY_EXT.get(p.suffix.lower())
        if mime and p.is_file() and 0 < p.stat().st_size <= MAX_INLINE_BYTES:
            return base64.b64encode(p.read_bytes()).decode("ascii"), mime
    return encode_audio_inline(normalize_audio(clip), sr)


def prepare_audio_input(
    client, clip: np.ndarray, audio_path: Path | None = None, sr: int = SR,
) -> tuple[dict, str | None]:
    """Asl audioni inline (<= 15 MB) yoki Files API (> 15 MB) orqali tayyorlaydi."""
    if audio_path:
        p = Path(audio_path)
        mime = _MIME_BY_EXT.get(p.suffix.lower())
        if mime and p.is_file():
            size = p.stat().st_size
            if 0 < size <= MAX_INLINE_BYTES:
                b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                return {"type": "audio", "data": b64, "mime_type": mime}, None
            if size > MAX_INLINE_BYTES and hasattr(client, "files"):
                up = client.files.upload(file=str(p))
                return {"type": "audio", "uri": up.uri, "mime_type": up.mime_type or mime}, getattr(up, "name", None)
    b64, mime = encode_audio_inline(normalize_audio(clip), sr)
    return {"type": "audio", "data": b64, "mime_type": mime}, None


def parse_offset(val) -> float:
    """'1.600s' / '5s' / float qiymatni soniyalarga aylantiradi."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return max(0.0, float(val))
    s = str(val).strip()
    if s.endswith("s"):
        s = s[:-1]
    try:
        return max(0.0, float(s))
    except ValueError:
        return 0.0


def parse_speaker_id(val) -> int | None:
    """'spk:0' / 'spk_1' / 0 qiymatidan gapiruvchi raqamini oladi."""
    if val is None:
        return None
    if isinstance(val, int):
        return val
    m = _SPK_NUM.search(str(val))
    return int(m.group(1)) if m else None


def detect_script_lang(text: str, forced: str | None = None) -> str:
    """Matn yozuviga qarab 'uz' yoki 'ru' qaytaradi (majburiy til bo'lmasa)."""
    if forced in stt.LANGS:
        return forced
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return "uz"
    cyr = sum(1 for c in letters if _CYR.match(c))
    lat = sum(1 for c in letters if _LAT.match(c))
    if cyr > lat and not any(c in _UZ_CYR_ONLY for c in text):
        return "ru"
    return "uz"


def extract_word_annotations(response) -> list[GWord]:
    """Interactions javobidan `word_info` annotatsiyalarini GWord ro'yxatiga o'giradi."""
    out: list[GWord] = []
    for step in getattr(response, "steps", None) or []:
        for content in getattr(step, "content", None) or []:
            for ann in getattr(content, "annotations", None) or []:
                if getattr(ann, "type", None) != "word_info":
                    continue
                token = (getattr(ann, "text", None) or "").strip()
                if not token:
                    continue
                s = parse_offset(getattr(ann, "start_offset", None))
                e = max(s, parse_offset(getattr(ann, "end_offset", None)))
                spk = parse_speaker_id(getattr(ann, "speaker", None))
                out.append(GWord(w=f" {token}", s=s, e=e, p=1.0, speaker=spk))
    return out


def proportional_words(text: str, duration: float, speaker: int | None = None) -> list[GWord]:
    """So'z vaqtlari kelmasa, matnni bo'lak uzunligi bo'ylab proporsional taqsimlaydi."""
    tokens = [t for t in (text or "").split() if t]
    if not tokens:
        return []
    dur = max(0.1, float(duration))
    weights = [max(1, len(t)) for t in tokens]
    total = sum(weights)
    pos = 0.0
    out: list[GWord] = []
    for tok, wt in zip(tokens, weights):
        span = dur * wt / total
        out.append(GWord(w=f" {tok}", s=pos, e=pos + span, p=1.0, speaker=speaker))
        pos += span
    return out


def plan_windows(chunks: list[tuple[float, float, int]], duration: float,
                 max_window: float = 24 * 60.0) -> list[tuple[float, float]]:
    """Audioni kontekstni yo'qotmaslik uchun kam sonli katta oynalarga bo'ladi (24 daqiqagacha = 1 oyna)."""
    if duration <= 0:
        return []
    if duration <= max_window:
        return [(0.0, duration)]
    windows: list[tuple[float, float]] = []
    start = 0.0
    if chunks:
        for s, e, _ in sorted(chunks):
            if e - start > max_window and s > start:
                windows.append((start, s))
                start = s
            while e - start > max_window:
                windows.append((start, start + max_window))
                start += max_window
    while duration - start > max_window:
        windows.append((start, start + max_window))
        start += max_window
    if duration > start:
        windows.append((start, duration))
    return windows


def assign_speaker(mid: float, chunks: list[tuple[float, float, int]], prev_spk: int | None) -> int:
    """So'z o'rta vaqti bo'yicha diarizatsiyadan gapiruvchi ID sini topadi."""
    if not chunks:
        return 0 if prev_spk is None else prev_spk
    best_inside = None
    best_dist = float("inf")
    for s, e, spk in chunks:
        if s - 0.15 <= mid <= e + 0.15:
            d = abs(mid - (s + e) / 2)
            if d < best_dist:
                best_dist = d
                best_inside = spk
    if best_inside is not None:
        return best_inside

    nearest_spk = None
    nearest_gap = float("inf")
    for s, e, spk in chunks:
        gap = 0.0 if s <= mid <= e else (s - mid if mid < s else mid - e)
        if gap < nearest_gap:
            nearest_gap = gap
            nearest_spk = spk
    if nearest_spk is not None and nearest_gap <= 2.5:
        return nearest_spk
    return prev_spk if prev_spk is not None else chunks[0][2]


def effective_lang_codes(cfg: dict) -> tuple[list[str], str | None]:
    """Foydalanuvchi/muhit sozlamasiga ko'ra BCP-47 tillar va majburiy til kodini qaytaradi (hech qachon [])."""
    g_lang = (cfg.get("gemini_lang") or "").strip().lower()
    if g_lang in _LANG_MAP:
        return _LANG_MAP[g_lang], g_lang
    rec_lang = (cfg.get("language") or "").strip().lower()
    if rec_lang in _LANG_MAP:
        return _LANG_MAP[rec_lang], rec_lang
    return ["uz-UZ", "ru-RU"], None


def _transcription_config(
    mode: str, lang_codes: list[str], custom_vocabulary: list[str] | None, diarize: bool = False,
) -> dict:
    tcfg: dict = {"language_codes": lang_codes}
    if mode == "smart":
        tcfg["mode"] = "smart"
        if custom_vocabulary:
            tcfg["custom_vocabulary"] = list(custom_vocabulary[:100])
    else:
        m: dict = {"type": "verbatim", "timestamp_granularities": ["word"]}
        if diarize:
            m["diarization_mode"] = "speaker"
        tcfg["mode"] = m
    return tcfg


def _make_client(api_key: str, api_version: str | None = "v1beta"):
    from google import genai

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY sozlanmagan (.env faylini tekshiring)")
    kw = {"http_options": {"api_version": api_version}} if api_version else {}
    return genai.Client(api_key=api_key, **kw)


def transcribe_clip(
    client,
    clip: np.ndarray,
    *,
    model: str = "gemini-3.5-transcribe",
    mode: str = "verbatim",
    lang_codes: list[str] | None = None,
    forced_lang: str | None = None,
    custom_vocabulary: list[str] | None = None,
    audio_path: Path | None = None,
    diarize: bool = False,
) -> tuple[list[GWord], str]:
    """Bitta audio bo'lakni (yoki oynani) Gemini Transcribe orqali matnga aylantiradi."""
    if clip.size < int(0.1 * SR):
        return [], (forced_lang if forced_lang in stt.LANGS else "uz")

    codes = lang_codes or _LANG_MAP.get(forced_lang, ["uz-UZ", "ru-RU"])
    tcfg = _transcription_config(mode, codes, custom_vocabulary, diarize=diarize)
    audio_part, uploaded_name = prepare_audio_input(client, clip, audio_path=audio_path, sr=SR)
    audio_input = [audio_part]

    try:
        try:
            resp = client.interactions.create(
                model=model,
                input=audio_input,
                generation_config={"transcription_config": tcfg},
            )
        except Exception:
            if mode == "smart" and "custom_vocabulary" in tcfg:
                log.warning("Gemini smart mode custom_vocabulary bilan rad etildi — lug'atsiz qayta urinamiz")
                tcfg.pop("custom_vocabulary", None)
                resp = client.interactions.create(
                    model=model,
                    input=audio_input,
                    generation_config={"transcription_config": tcfg},
                )
            else:
                raise
    finally:
        if uploaded_name and hasattr(client, "files"):
            try:
                client.files.delete(name=uploaded_name)
            except Exception:  # noqa: BLE001
                pass

    dur = len(clip) / SR
    raw_text = (getattr(resp, "output_text", None) or "").strip()
    clean_full = sanitize_bilingual_text(raw_text, forced_lang=forced_lang)

    raw_words = extract_word_annotations(resp) if mode != "smart" else []
    words: list[GWord] = []
    for w in raw_words:
        tok = sanitize_bilingual_text(w.w, forced_lang=forced_lang)
        if not tok:
            continue
        parts = tok.split()
        if len(parts) == 1:
            words.append(GWord(w=f" {parts[0]}", s=w.s, e=w.e, p=w.p, speaker=w.speaker))
        else:
            span = max(0.02, w.e - w.s)
            step = span / len(parts)
            for idx, p in enumerate(parts):
                words.append(
                    GWord(w=f" {p}", s=w.s + idx * step, e=w.s + (idx + 1) * step, p=w.p, speaker=w.speaker),
                )

    if not words and clean_full:
        words = proportional_words(clean_full, dur)

    lang = detect_script_lang(clean_full or "".join(w.w for w in words), forced=forced_lang)
    return words, lang


def smooth_speaker_glitches(words: list[GWord]) -> None:
    """Bir so'zlik zich sakrashni (dur < 0.35 s, ikki tomonda gap < 0.15 s) qo'shni gapiruvchiga tekislaydi."""
    for i in range(1, len(words) - 1):
        prev_w, cur_w, next_w = words[i - 1], words[i], words[i + 1]
        if prev_w.speaker is None or cur_w.speaker is None or next_w.speaker is None:
            continue
        if prev_w.speaker == next_w.speaker and cur_w.speaker != prev_w.speaker:
            dur = cur_w.e - cur_w.s
            gap_l = cur_w.s - prev_w.e
            gap_r = next_w.s - cur_w.e
            if dur < 0.35 and gap_l < 0.15 and gap_r < 0.15:
                cur_w.speaker = prev_w.speaker


def _reconcile_window_speakers(
    audio: np.ndarray, windows_words: list[list[GWord]], emb_model: str | None,
) -> list[GWord]:
    """24 daqiqadan uzun audiolarda keyingi oynalar gapiruvchilarini ovoz izi bo'yicha birlashtiradi."""
    if len(windows_words) == 1:
        return windows_words[0]

    def _window_embs(wlist: list[GWord]) -> dict[int, list[float]]:
        if not emb_model:
            return {}
        from . import voice
        by_spk: dict[int, list[tuple[float, float]]] = {}
        for w in wlist:
            if w.speaker is not None:
                by_spk.setdefault(w.speaker, []).append((w.s, w.e))
        out = {}
        for spk, spans in by_spk.items():
            try:
                emb = voice.embed(emb_model, voice.collect(audio, spans, min_seg=0.35), min_seconds=1.2)
                if emb:
                    out[spk] = emb
            except Exception:  # noqa: BLE001
                pass
        return out

    from . import voice
    global_embs = _window_embs(windows_words[0])
    next_id = max((w.speaker for w in windows_words[0] if w.speaker is not None), default=-1) + 1
    combined = list(windows_words[0])

    for wlist in windows_words[1:]:
        local_embs = _window_embs(wlist)
        mapping: dict[int, int] = {}
        local_spks = sorted({w.speaker for w in wlist if w.speaker is not None})
        for lspk in local_spks:
            lemb = local_embs.get(lspk)
            best_g, best_sim = None, 0.0
            if lemb and global_embs:
                for gspk, gemb in global_embs.items():
                    sim = voice.similarity(lemb, gemb)
                    if sim > best_sim:
                        best_sim = sim
                        best_g = gspk
            if best_g is not None and best_sim >= 0.58:
                mapping[lspk] = best_g
            else:
                mapping[lspk] = next_id
                if lemb:
                    global_embs[next_id] = lemb
                next_id += 1
        for w in wlist:
            if w.speaker is not None:
                w.speaker = mapping.get(w.speaker, w.speaker)
            combined.append(w)
    return combined


_LANG_DETECT_SCHEMA = {
    "type": "object",
    "properties": {
        "lang": {"type": "string", "enum": ["uz", "ru", "mixed"]},
    },
    "required": ["lang"],
}


def detect_audio_language(audio: np.ndarray, cfg: dict) -> str:
    """Avto rejimda audio sof o'zbek ('uz'), sof rus ('ru') yoki aralash ('mixed') ekanini tez aniqlaydi."""
    if audio.size < SR:
        return "mixed"
    duration = len(audio) / SR
    if duration <= 45.0:
        probe_clip = audio
    else:
        slices = []
        win_sec = 14.0
        for frac in (0.10, 0.50, 0.80):
            s0 = int(max(0.0, min(duration - win_sec, duration * frac - win_sec / 2)) * SR)
            s1 = int(min(len(audio), s0 + int(win_sec * SR)))
            seg = audio[s0:s1]
            if seg.size >= SR:
                slices.append(seg)
        probe_clip = np.concatenate(slices) if slices else audio[: int(42.0 * SR)]

    try:
        client = cfg.get("gemini_refine_client") or _make_client(cfg.get("gemini_api_key", ""), api_version=None)
        model = cfg.get("gemini_refine_model") or "gemini-4-hydrogen"
        b64, mime = encode_audio_inline(normalize_audio(probe_clip), SR)
        prompt = (
            "Audiodagi nutq tilini aniqlang. "
            "Agar butun nutq asosan o'zbek tilida bo'lsa (faqat bir-ikki ruscha atama yoki F.I.Sh. qo'shilishi mumkin) — 'uz' qaytaring. "
            "Agar butun nutq asosan rus tilida bo'lsa — 'ru' qaytaring. "
            "Agar ikkala tilda ham sezilarli gaplar/jumlalar bo'lsa — 'mixed' qaytaring."
        )
        resp = client.interactions.create(
            model=model,
            input=[{"type": "text", "text": prompt}, {"type": "audio", "data": b64, "mime_type": mime}],
            generation_config={"thinking_level": "low"},
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": _LANG_DETECT_SCHEMA,
            },
        )
        data = json.loads(resp.output_text or "{}")
        lang = (data.get("lang") or "").strip().lower()
        if lang in ("uz", "ru", "mixed"):
            log.info("Oldindan til aniqlandi (avto): %s", lang)
            return lang
    except Exception as exc:  # noqa: BLE001
        log.warning("Oldindan til aniqlash o'tkazib yuborildi: %s", exc)
    return "mixed"


def _has_active_speech(clip: np.ndarray, min_rms: float = 0.012, min_peak: float = 0.08) -> bool:
    if clip.size < SR:
        return False
    for off in range(0, len(clip) - SR + 1, SR):
        seg = clip[off : off + SR]
        rms = float(np.sqrt(np.mean(seg * seg)))
        peak = float(np.max(np.abs(seg)))
        if rms >= min_rms and peak >= min_peak:
            return True
    return False


def _recover_opening_speech(
    audio: np.ndarray,
    all_gwords: list[GWord],
    client,
    *,
    model: str,
    mode: str,
    lang_codes: list[str],
    forced_lang: str | None,
    vocab: list[str] | None,
    emb_model: str | None,
    embed_fn=None,
) -> list[GWord]:
    """Agar birinchi nutq >= 5.0 s dan boshlansa va boshida nutq energiyasi bo'lsa, kirish gaplarini tiklaydi."""
    if not all_gwords:
        return all_gwords
    first_s = all_gwords[0].s
    if first_s < 5.0:
        return all_gwords
    prefix_end = int(max(0.0, first_s - 0.3) * SR)
    if not _has_active_speech(audio[:prefix_end]):
        return all_gwords

    try:
        duration = len(audio) / SR
        head_clip = audio[: int(min(duration, first_s + 0.5) * SR)]
        head_words, _ = transcribe_clip(
            client, head_clip, model=model, mode=mode, lang_codes=lang_codes,
            forced_lang=forced_lang, custom_vocabulary=vocab, audio_path=None, diarize=True,
        )
        recovered = [w for w in head_words if (w.s + w.e) / 2 < first_s - 0.15]
        if not recovered:
            return all_gwords

        # Gapiruvchi ID larini asosiy matn gapiruvchilari bilan ovoz izi bo'yicha moslashtiramiz
        next_id = max((w.speaker for w in all_gwords if w.speaker is not None), default=-1) + 1
        main_by_spk: dict[int, list[tuple[float, float]]] = {}
        for w in all_gwords:
            if w.speaker is not None:
                main_by_spk.setdefault(w.speaker, []).append((w.s, w.e))
        head_by_spk: dict[int, list[tuple[float, float]]] = {}
        for idx, w in enumerate(recovered):
            spk = 0 if w.speaker is None else w.speaker
            w.speaker = spk
            head_by_spk.setdefault(spk, []).append((w.s, w.e))

        def _get_emb(spans):
            if embed_fn:
                return embed_fn(spans)
            if not emb_model:
                return None
            from . import voice
            return voice.embed(emb_model, voice.collect(audio, spans, min_seg=0.25), min_seconds=0.8)

        main_embs: dict[int, list[float]] = {}
        if embed_fn or emb_model:
            for mspk, spans in main_by_spk.items():
                try:
                    emb = _get_emb(spans)
                    if emb:
                        main_embs[mspk] = emb
                except Exception:  # noqa: BLE001
                    pass

        mapping: dict[int, int] = {}
        if main_embs:
            from . import voice
            for hspk, spans in sorted(head_by_spk.items()):
                try:
                    hemb = _get_emb(spans)
                except Exception:  # noqa: BLE001
                    hemb = None
                best_m, best_sim = None, 0.0
                if hemb:
                    for mspk, memb in main_embs.items():
                        sim = voice.similarity(hemb, memb)
                        if sim > best_sim:
                            best_sim = sim
                            best_m = mspk
                if best_m is not None and best_sim >= 0.58:
                    mapping[hspk] = best_m
                else:
                    mapping[hspk] = next_id
                    if hemb:
                        main_embs[next_id] = hemb
                    next_id += 1
        else:
            for hspk in sorted(head_by_spk):
                mapping[hspk] = next_id
                next_id += 1

        for w in recovered:
            w.speaker = mapping[w.speaker]

        log.info("Kirish qismi tiklandi (0..%.1f s): %d so'z", first_s, len(recovered))
        return recovered + all_gwords
    except Exception as exc:  # noqa: BLE001
        log.warning("Kirish qismini tiklash o'tkazib yuborildi: %s", exc)
        return all_gwords


def transcribe_with_diarization(audio: np.ndarray, cfg: dict, progress):
    """Gemini'ning o'z diarizatsiyasi + so'z vaqtlari bilan audioni matnga aylantiradi."""
    from .pipeline import Word

    client = cfg.get("gemini_client") or _make_client(cfg.get("gemini_api_key", ""), "v1beta")
    model = cfg.get("gemini_model") or "gemini-3.5-transcribe"
    mode = cfg.get("gemini_mode") or "verbatim"
    if mode == "smart":
        return None
    vocab = cfg.get("vocab_terms") or None
    lang_codes, forced_lang = effective_lang_codes(cfg)

    duration = len(audio) / SR
    windows = plan_windows([], duration)
    windows_words: list[list[GWord]] = []

    for n, (ws, we) in enumerate(windows):
        a0, a1 = int(ws * SR), int(min(duration, we) * SR)
        clip = audio[a0:a1]
        ap = cfg.get("audio_path") if len(windows) == 1 else None
        dwords, _ = transcribe_clip(
            client, clip, model=model, mode=mode, lang_codes=lang_codes,
            forced_lang=forced_lang, custom_vocabulary=vocab, audio_path=ap, diarize=True,
        )
        for dw in dwords:
            dw.s = ws + dw.s
            dw.e = max(dw.s, ws + dw.e)
        windows_words.append(dwords)
        progress(10 + int(65 * (n + 1) / max(len(windows), 1)), "Nutq va gapiruvchilar aniqlanmoqda")

    all_gwords = _reconcile_window_speakers(audio, windows_words, cfg.get("emb_model"))
    if not all_gwords or all(w.speaker is None for w in all_gwords):
        return None

    all_gwords = _recover_opening_speech(
        audio, all_gwords, client,
        model=model, mode=mode, lang_codes=lang_codes, forced_lang=forced_lang,
        vocab=vocab, emb_model=cfg.get("emb_model"), embed_fn=cfg.get("embed_fn"),
    )

    smooth_speaker_glitches(all_gwords)
    words: list[Word] = []
    cur_spk = 0
    for gw in all_gwords:
        if gw.speaker is not None:
            cur_spk = gw.speaker
        words.append(Word(w=gw.w, s=gw.s, e=gw.e, speaker=cur_spk, p=gw.p))

    # Har bir uzluksiz gapiruvchi oralig'i uchun til segmentlari
    chunk_langs: list[tuple[float, float, str]] = []
    totals: dict[str, float] = {}
    run_s, run_e, run_spk, run_txt = words[0].s, words[0].e, words[0].speaker, [words[0].w]
    for w in words[1:]:
        if w.speaker == run_spk and w.s - run_e <= 2.5:
            run_e = max(run_e, w.e)
            run_txt.append(w.w)
        else:
            lg = detect_script_lang("".join(run_txt), forced=forced_lang)
            chunk_langs.append((run_s, run_e, lg))
            totals[lg] = totals.get(lg, 0.0) + max(0.0, run_e - run_s)
            run_s, run_e, run_spk, run_txt = w.s, w.e, w.speaker, [w.w]
    lg = detect_script_lang("".join(run_txt), forced=forced_lang)
    chunk_langs.append((run_s, run_e, lg))
    totals[lg] = totals.get(lg, 0.0) + max(0.0, run_e - run_s)

    main_lang = max(totals, key=totals.get) if totals else (forced_lang or "uz")
    log.info("Gemini diarizatsiya: %d so'z, %d gapiruvchi", len(words), len({w.speaker for w in words}))
    return words, chunk_langs, main_lang


def transcribe_full_audio(audio: np.ndarray, cfg: dict) -> tuple[list[GWord], str]:
    """Butun audioni (<= 24 daqiqa) diarizatsiya bilan parallel dekodlaydi."""
    client = cfg.get("gemini_client") or _make_client(cfg.get("gemini_api_key", ""), "v1beta")
    model = cfg.get("gemini_model") or "gemini-3.5-transcribe"
    mode = cfg.get("gemini_mode") or "verbatim"
    vocab = cfg.get("vocab_terms") or None
    lang_codes, forced_lang = effective_lang_codes(cfg)
    return transcribe_clip(
        client, audio, model=model, mode=mode, lang_codes=lang_codes,
        forced_lang=forced_lang, custom_vocabulary=vocab, audio_path=cfg.get("audio_path"),
    )


def align_words_to_chunks(
    dwords: list[GWord], chunks: list[tuple[float, float, int]], cfg: dict,
) -> tuple[list, list[tuple[float, float, str]], str]:
    """So'zlarni lokal diarizatsiya bo'laklariga bog'lab, Word ro'yxati va tillarni qaytaradi."""
    from .pipeline import Word

    _, forced_lang = effective_lang_codes(cfg)
    words: list[Word] = []
    prev_spk: int | None = None
    for dw in dwords:
        mid = (dw.s + dw.e) / 2
        spk = assign_speaker(mid, chunks, prev_spk)
        prev_spk = spk
        words.append(Word(w=dw.w, s=dw.s, e=dw.e, speaker=spk, p=dw.p))

    chunk_langs: list[tuple[float, float, str]] = []
    totals: dict[str, float] = {}
    for s, e, _ in chunks:
        seg_text = "".join(w.w for w in words if s - 0.1 <= (w.s + w.e) / 2 <= e + 0.1)
        lg = detect_script_lang(seg_text, forced=forced_lang)
        chunk_langs.append((s, e, lg))
        totals[lg] = totals.get(lg, 0.0) + max(0.0, e - s)

    main_lang = max(totals, key=totals.get) if totals else (forced_lang or "uz")
    return words, chunk_langs, main_lang


def transcribe_chunks(audio: np.ndarray, chunks: list[tuple[float, float, int]], cfg: dict, progress):
    """To'liq audioni katta oynalarda Gemini'da dekodlab, so'zlarni lokal gapiruvchilarga bog'laydi."""
    client = cfg.get("gemini_client") or _make_client(cfg.get("gemini_api_key", ""), "v1beta")
    model = cfg.get("gemini_model") or "gemini-3.5-transcribe"
    mode = cfg.get("gemini_mode") or "verbatim"
    vocab = cfg.get("vocab_terms") or None
    lang_codes, forced_lang = effective_lang_codes(cfg)

    duration = len(audio) / SR
    windows = plan_windows(chunks, duration)
    dwords_all: list[GWord] = []

    for n, (ws, we) in enumerate(windows):
        a0, a1 = int(ws * SR), int(min(duration, we) * SR)
        clip = audio[a0:a1]
        ap = cfg.get("audio_path") if len(windows) == 1 else None
        dwords, _ = transcribe_clip(
            client, clip, model=model, mode=mode, lang_codes=lang_codes,
            forced_lang=forced_lang, custom_vocabulary=vocab, audio_path=ap,
        )
        for dw in dwords:
            abs_s = ws + dw.s
            abs_e = max(abs_s, ws + dw.e)
            dwords_all.append(GWord(w=dw.w, s=abs_s, e=abs_e, p=dw.p))
        progress(30 + int(50 * (n + 1) / max(len(windows), 1)), "Nutq matnga aylantirilmoqda")

    return align_words_to_chunks(dwords_all, chunks, cfg)


def plan_refine_batches(utts: list, max_seconds: float = 360.0, max_utts: int = 45) -> list[tuple[int, list]]:
    """Jumlalarni 6 daqiqalik (yoki 45 jumlalik) audio oynalarga ajratadi."""
    batches: list[tuple[int, list]] = []
    cur: list = []
    cur_start = 0
    for idx, u in enumerate(utts):
        if cur and (len(cur) >= max_utts or u.end - cur[0].start > max_seconds):
            batches.append((cur_start, cur))
            cur = []
            cur_start = idx
        cur.append(u)
    if cur:
        batches.append((cur_start, cur))
    return batches


def _refine_prompt(forced_lang: str | None, opening_context: str, vocab: list[str], draft: list[dict]) -> str:
    vocab_hint = f" Ishga oid atamalar/ismlar: {', '.join(vocab[:40])}." if vocab else ""
    ctx_hint = (
        f"\nMajlis boshida e'lon qilingan ishtirokchilar/ish konteksti (ismlar imlosi uchun tayanch): {opening_context}\n"
        if opening_context else ""
    )
    if forced_lang == "ru":
        vocab_ru = f" Термины/ФИО по делу: {', '.join(vocab[:40])}." if vocab else ""
        ctx_ru = (
            f"\nКонтекст участников/дела из начала заседания (ориентир для написания ФИО): {opening_context}\n"
            if opening_context else ""
        )
        return (
            "Вы редактор официальных и судебных аудиостенограмм на русском языке. "
            "Аудио на русском языке (строго кириллица; не переходите на латиницу или другие алфавиты)."
            f"{vocab_ru}{ctx_ru}"
            "Внимательно прослушайте каждый отрезок [start, end] и исправьте неверно распознанные слова, "
            "юридические термины (истец, ответчик, подсудимый, потерпевший, ходатайство, определение, "
            "постановление, приговор, решение суда, статья), ФИО участников, орфографию и пунктуацию. "
            "Не переводите, не объединяйте и не сокращайте реплики, строго сохраняйте порядок idx.\n"
            + json.dumps(draft, ensure_ascii=False)
        )
    if forced_lang == "uz":
        return (
            "Siz o'zbek tilidagi sud va rasmiy audio stenogrammalarini tuzatuvchi muharrirsiz. "
            "Audio faqat o'zbek tilida (lotin yozuvi: o', g', sh, ch). Kirill yoki boshqa alifbo ishlatmang."
            f"{vocab_hint}{ctx_hint}"
            "Har bir [start, end] vaqt oralig'idagi audioni diqqat bilan eshitib, xom matndagi noto'g'ri eshitilgan "
            "so'zlarni, yuridik atamalarni (masalan 'xalq tili qarori'->'hal qiluv qarori', 'davogar'->'da'vogar'), "
            "atoqli otlar/familiyalarni (masalan ajrimda da'vogar va javobgar ismini chalg'itib yubormasdan audiodagi asl ismni), "
            "imlo va o'/g' harflarini hamda tinish belgilarini to'g'rilang. "
            "Gaplarni birlashtirmang, qisqartirmang va idx tartibini aynan saqlang.\n"
            + json.dumps(draft, ensure_ascii=False)
        )
    return (
        "Siz o'zbek (lotin) va rus (kirill) tillaridagi sud va rasmiy audio stenogrammalarini tuzatuvchi muharrirsiz. "
        "Har bir [start, end] vaqt oralig'idagi audioni diqqat bilan eshitib, gap qaysi tilda aytilgan bo'lsa, "
        "o'sha tilda xatosiz yozing: o'zbekcha nutqni faqat o'zbek lotin yozuvida (o', g', sh, ch; kirillsiz), "
        "ruscha nutqni esa faqat rus kirill yozuvida yozing. Tillar orasida tarjima qilmang va boshqa alifbo ishlatmang."
        f"{vocab_hint}{ctx_hint}"
        "Noto'g'ri eshitilgan so'zlarni, yuridik atamalarni (da'vogar, javobgar, hal qiluv qarori, ajrim / "
        "истец, ответчик, ходатайство, определение, постановление, приговор, статья), "
        "atoqli otlar/familiyalarni, imlo va tinish belgilarini to'g'rilang. "
        "Gaplarni birlashtirmang, qisqartirmang va idx tartibini aynan saqlang.\n"
        + json.dumps(draft, ensure_ascii=False)
    )


def _refine_batch(
    client,
    model: str,
    audio: np.ndarray,
    duration: float,
    start_idx: int,
    batch_utts: list,
    forced_lang: str | None,
    opening_context: str,
    vocab: list[str],
    single_batch_audio_path: Path | None,
) -> list[tuple[int, str]]:
    b_start = max(0.0, batch_utts[0].start - 1.0)
    b_end = min(duration, batch_utts[-1].end + 1.0)
    a0, a1 = int(b_start * SR), int(b_end * SR)
    clip = audio[a0:a1]
    offset = 0.0 if single_batch_audio_path else b_start

    draft = [
        {
            "idx": start_idx + i,
            "start": round(max(0.0, u.start - offset), 1),
            "end": round(max(0.0, u.end - offset), 1),
            "text": u.text,
        }
        for i, u in enumerate(batch_utts)
    ]
    prompt = _refine_prompt(forced_lang, opening_context, vocab, draft)

    if single_batch_audio_path:
        b64, mime = encode_source_or_clip(clip, audio_path=single_batch_audio_path, sr=SR)
    else:
        b64, mime = encode_audio_inline(normalize_audio(clip), SR)
    inp = [{"type": "text", "text": prompt}, {"type": "audio", "data": b64, "mime_type": mime}]

    resp = client.interactions.create(
        model=model,
        input=inp,
        generation_config={"thinking_level": "low"},
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema": _REFINE_SCHEMA,
        },
    )
    data = json.loads(resp.output_text or "{}")
    out: list[tuple[int, str]] = []
    for item in data.get("items") or []:
        idx = item.get("idx")
        txt = item.get("text")
        if isinstance(idx, int) and isinstance(txt, str):
            out.append((idx, txt))
    return out


def refine_utterances(audio: np.ndarray, utts: list, cfg: dict, progress) -> None:
    """2-bosqich: audioni 6 daqiqalik oynalarda eshitib o'zbek/rus imlo va ismlarni tuzatadi."""
    from .pipeline import Word

    if not utts:
        return
    _, forced_lang = effective_lang_codes(cfg)
    model = cfg.get("gemini_refine_model") or "gemini-4-hydrogen"
    vocab = cfg.get("vocab_terms") or []
    duration = len(audio) / SR

    opening_parts: list[str] = []
    total_chars = 0
    for u in utts[:20]:
        opening_parts.append(u.text)
        total_chars += len(u.text)
        if total_chars >= 1500:
            break
    opening_context = " ".join(opening_parts)[:1500]

    batches = plan_refine_batches(utts)
    single_ap = cfg.get("audio_path") if len(batches) == 1 else None
    client = cfg.get("gemini_refine_client") or _make_client(cfg.get("gemini_api_key", ""), api_version=None)

    results: list[tuple[int, str]] = []
    try:
        if len(batches) == 1 or cfg.get("gemini_refine_client") is not None:
            for start_idx, b_utts in batches:
                results.extend(_refine_batch(
                    client, model, audio, duration, start_idx, b_utts,
                    forced_lang, opening_context, vocab, single_ap,
                ))
        else:
            with ThreadPoolExecutor(max_workers=min(3, len(batches))) as pool:
                futs = [
                    pool.submit(
                        _refine_batch, client, model, audio, duration, start_idx, b_utts,
                        forced_lang, opening_context, vocab, None,
                    )
                    for start_idx, b_utts in batches
                ]
                for fut in futs:
                    results.extend(fut.result())
    except Exception as exc:  # noqa: BLE001 — xom natija saqlanadi
        log.warning("Imlo tuzatish (2-bosqich) o'tkazib yuborildi: %s", exc)
        return

    updated = 0
    for idx, raw_txt in results:
        if not (0 <= idx < len(utts)):
            continue
        u = utts[idx]
        old_text = u.text
        new_text = sanitize_bilingual_text(raw_txt, forced_lang=forced_lang)
        if not new_text or len(new_text) < max(2, int(len(old_text) * 0.35)):
            continue
        if new_text == old_text:
            u.language = detect_script_lang(old_text, forced=forced_lang)
            continue
        dwords = proportional_words(new_text, max(0.2, u.end - u.start))
        u.words = [Word(w=dw.w, s=u.start + dw.s, e=u.start + dw.e, speaker=u.speaker, p=1.0) for dw in dwords]
        u.language = detect_script_lang(new_text, forced=forced_lang)
        updated += 1

    if updated:
        log.info("Imlo tuzatish: %d/%d jumla aniqlashtirildi (%d oyna)", updated, len(utts), len(batches))
    progress(95, "Jumlalar yakunlanmoqda")
