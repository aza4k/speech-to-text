"""Audio → gapiruvchilar → matn → vaqtga bog'langan jumlalar.

Bu modul Django'ga bog'liq emas (faqat `run_pipeline` progress callback oladi),
shuning uchun alohida sinash oson.
"""
from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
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
    """Brauzerda istalgan joyga (0%..99.9%) aniq o'tish (seek) uchun fast-start M4A (yoki CBR MP3) yaratadi."""
    if dst.suffix.lower() == ".mp3":
        cmd = [
            "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-vn", "-map_metadata", "-1",
            "-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "64k", "-write_xing", "1", str(dst),
        ]
    else:
        cmd = [
            "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-vn", "-map_metadata", "-1",
            "-ac", "1", "-ar", "24000", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(dst),
        ]
    proc = subprocess.run(cmd, capture_output=True)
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
    timings: dict = field(default_factory=dict)  # bosqich -> soniyalar


# ---------------------------------------------------------------- bosqichlar

def merge_similar_speakers(
    turns: list[tuple[float, float, int]],
    audio: np.ndarray,
    cfg: dict,
    sim_threshold: float = 0.68,
    ghost_seconds: float = 1.8,
    ghost_sim: float = 0.40,
) -> list[tuple[float, float, int]]:
    """Diarizatsiya bir kishini ikkiga bo'lib yuborgan bo'lsa, ERes2Net ovoz izi bo'yicha birlashtiradi."""
    if cfg.get("num_speakers") or not cfg.get("emb_model") or len({t[2] for t in turns}) < 2:
        return turns

    from . import voice

    embed_fn = cfg.get("embed_fn") or (
        lambda spans: voice.embed(cfg["emb_model"], voice.collect(audio, spans, min_seg=0.35), min_seconds=1.2)
    )
    by_spk: dict[int, list[tuple[float, float]]] = {}
    for s, e, spk in turns:
        by_spk.setdefault(spk, []).append((s, e))

    secs = {spk: sum(e - s for s, e in spans) for spk, spans in by_spk.items()}
    embs: dict[int, list[float] | None] = {}
    for spk, spans in by_spk.items():
        try:
            embs[spk] = embed_fn(spans)
        except Exception:  # noqa: BLE001
            embs[spk] = None

    parent = {spk: spk for spk in by_spk}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    merged_count = 0
    while True:
        roots = [spk for spk in by_spk if find(spk) == spk and embs.get(spk) is not None]
        if len(roots) < 2:
            break
        best_pair, best_sim = None, -1.0
        for i, a in enumerate(roots):
            for b in roots[i + 1 :]:
                sim = voice.similarity(embs[a], embs[b])
                if sim > best_sim:
                    best_sim = sim
                    best_pair = (a, b)
        if not best_pair or best_sim < sim_threshold:
            break
        a, b = best_pair
        keep, drop = (a, b) if secs[a] >= secs[b] else (b, a)
        parent[drop] = keep
        by_spk[keep].extend(by_spk[drop])
        secs[keep] += secs[drop]
        merged_count += 1
        try:
            embs[keep] = embed_fn(by_spk[keep])
        except Exception:  # noqa: BLE001
            pass

    # 30 s dan uzun audiolarda juda qisqa (ghost) klasterlarni yaqin asosiy gapiruvchiga qo'shamiz
    duration = len(audio) / SR
    if duration >= 30.0:
        mains = [spk for spk in by_spk if find(spk) == spk and secs[spk] >= 4.0 and embs.get(spk) is not None]
        if mains:
            for spk in list(by_spk):
                if find(spk) != spk or secs[spk] >= ghost_seconds or embs.get(spk) is None:
                    continue
                best_main = max(mains, key=lambda m: voice.similarity(embs[spk], embs[m]))
                if voice.similarity(embs[spk], embs[best_main]) >= ghost_sim:
                    parent[spk] = best_main
                    merged_count += 1

    if merged_count:
        log.info("Ovoz izi bo'yicha %d ta o'xshash gapiruvchi klasteri birlashtirildi", merged_count)
    return [(s, e, find(spk)) for s, e, spk in turns]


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
    """Har bir bo'lakni tilini aniqlab (uz/ru), mos modelda matnga aylantiradi. Batafsil: stt.py / gemini_stt.py."""
    if cfg.get("stt_engine") == "gemini":
        from . import gemini_stt

        return gemini_stt.transcribe_chunks(audio, chunks, cfg, progress)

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


def group_utterances(
    words: list[Word], seg_langs: list[tuple], max_len: float = 25.0, pause: float = 1.2, default_lang: str = "",
) -> list[Utt]:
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
    # har bir jumlaning tili — u tushgan segment (yoki eng yaqin segment) tili
    for u in utts:
        mid = (u.start + u.end) / 2
        for s, e, lang in seg_langs:
            if s - 0.5 <= mid <= e + 0.5 and lang:
                u.language = lang
                break
        if not u.language and seg_langs:
            nearest = min(seg_langs, key=lambda seg: abs(mid - (seg[0] + seg[1]) / 2))
            u.language = nearest[2] or default_lang
        if not u.language:
            u.language = default_lang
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


def _split_utt_sentences(u: Utt) -> list[list[Word]]:
    """Jumlani tinish belgisi (.?!…) bo'yicha gaplarga ajratadi."""
    sents: list[list[Word]] = []
    cur: list[Word] = []
    for w in u.words:
        cur.append(w)
        core = w.w.strip().rstrip("\"»)")
        if core.endswith(SENT_END):
            sents.append(cur)
            cur = []
    if cur:
        sents.append(cur)
    return sents


def verify_speaker_boundaries(audio: np.ndarray, utts: list[Utt], cfg: dict) -> list[Utt]:
    """ERes2Net ovoz izi bo'yicha savol-javob chegaralarini va bir odam klasterlarini tekshiradi."""
    embed_fn = cfg.get("embed_fn")
    emb_model = cfg.get("emb_model")
    if (not embed_fn and not emb_model) or len(utts) < 2:
        return utts

    from . import voice

    def _embed(spans: list[tuple[float, float]], min_seconds: float = 1.5) -> list[float] | None:
        if embed_fn:
            return embed_fn(spans)
        return voice.embed(emb_model, voice.collect(audio, spans, min_seg=0.3), min_seconds=min_seconds)

    # 1. Har bir gapiruvchi uchun ovoz etaloni (>= 3.0 s)
    spans_by_spk: dict[int, list[tuple[float, float]]] = {}
    for u in utts:
        spans_by_spk.setdefault(u.speaker, []).append((u.start, u.end))

    secs_by_spk = {spk: sum(max(0.0, e - s) for s, e in spans) for spk, spans in spans_by_spk.items()}
    protos: dict[int, list[float]] = {}
    for spk, spans in spans_by_spk.items():
        if secs_by_spk[spk] < 3.0:
            continue
        try:
            emb = _embed(spans, min_seconds=1.5)
            if emb:
                protos[spk] = emb
        except Exception:  # noqa: BLE001
            pass

    if not protos:
        return utts

    # 2. Konservativ klaster birlashtirish (bir odam ikkiga ajralgan bo'lsa: sim >= 0.74)
    if not cfg.get("num_speakers") and len(protos) >= 2:
        merged_clusters = 0
        while len(protos) >= 2:
            spks = sorted(protos)
            best_pair, best_sim = None, -1.0
            for i, a in enumerate(spks):
                for b in spks[i + 1 :]:
                    sim = voice.similarity(protos[a], protos[b])
                    if sim > best_sim:
                        best_sim = sim
                        best_pair = (a, b)
            if not best_pair or best_sim < 0.74:
                break
            a, b = best_pair
            keep, drop = (a, b) if secs_by_spk[a] >= secs_by_spk[b] else (b, a)
            for u in utts:
                if u.speaker == drop:
                    u.speaker = keep
                    for w in u.words:
                        w.speaker = keep
            spans_by_spk[keep].extend(spans_by_spk.pop(drop, []))
            secs_by_spk[keep] += secs_by_spk.pop(drop, 0.0)
            protos.pop(drop, None)
            merged_clusters += 1
            try:
                new_emb = _embed(spans_by_spk[keep], min_seconds=1.5)
                if new_emb:
                    protos[keep] = new_emb
            except Exception:  # noqa: BLE001
                pass
        if merged_clusters:
            log.info("Ovoz izi bo'yicha %d ta bir xil gapiruvchi klasteri birlashtirildi", merged_clusters)

    # 3. Gap darajasida qo'shni chegaralarni akustik tekshirish
    reassigned_utts: list[Utt] = []
    splits_or_fixes = 0
    for i, u in enumerate(utts):
        sents = _split_utt_sentences(u)
        candidates = {u.speaker}
        if i > 0:
            candidates.add(utts[i - 1].speaker)
        if i + 1 < len(utts):
            candidates.add(utts[i + 1].speaker)
        cand_protos = {spk: protos[spk] for spk in candidates if spk in protos}

        if len(cand_protos) < 1:
            reassigned_utts.append(u)
            continue

        seg_groups: list[tuple[int, list[Word]]] = []
        for sw in sents:
            s_start, s_end = sw[0].s, sw[-1].e
            target_spk = u.speaker
            if s_end - s_start >= 1.6 and len(protos) >= 2:
                try:
                    emb = _embed([(s_start, s_end)], min_seconds=0.8)
                except Exception:  # noqa: BLE001
                    emb = None
                if emb:
                    cur_sim = voice.similarity(emb, protos[u.speaker]) if u.speaker in protos else -1.0
                    pool = protos if cur_sim < 0.45 else cand_protos
                    best_spk = max(pool, key=lambda spk: voice.similarity(emb, pool[spk]))
                    best_sim = voice.similarity(emb, pool[best_spk])
                    if best_spk != u.speaker and best_sim >= 0.55 and (cur_sim < 0 or best_sim - cur_sim >= 0.18):
                        target_spk = best_spk
                        splits_or_fixes += 1
            if seg_groups and seg_groups[-1][0] == target_spk:
                seg_groups[-1][1].extend(sw)
            else:
                seg_groups.append((target_spk, list(sw)))

        for spk, grp_words in seg_groups:
            for w in grp_words:
                w.speaker = spk
            reassigned_utts.append(
                Utt(speaker=spk, start=grp_words[0].s, end=grp_words[-1].e, words=grp_words, language=u.language),
            )

    if splits_or_fixes:
        log.info("Ovoz izi bo'yicha %d ta savol-javob chegarasi tuzatildi", splits_or_fixes)

    # 4. Bir xil gapiruvchining yaqin ketma-ket jumlalarini qayta birlashtirish
    final_utts: list[Utt] = []
    for u in reassigned_utts:
        if (
            final_utts
            and final_utts[-1].speaker == u.speaker
            and u.start - final_utts[-1].end <= 1.2
            and u.end - final_utts[-1].start <= 25.0
        ):
            final_utts[-1].words.extend(u.words)
            final_utts[-1].end = max(final_utts[-1].end, u.end)
        else:
            final_utts.append(u)
    return final_utts


def run_pipeline(audio_path: Path, cfg: dict, progress: ProgressFn) -> PipelineResult:
    timings: dict[str, float] = {}
    progress(2, "Audio tayyorlanmoqda")
    t_load = time.monotonic()
    audio = load_audio(audio_path)
    timings["load_audio"] = round(time.monotonic() - t_load, 1)
    duration = len(audio) / SR
    cfg_run = dict(cfg, audio_path=Path(audio_path))

    if cfg_run.get("stt_engine") == "gemini":
        from . import gemini_stt

        if gemini_stt.effective_lang_codes(cfg_run)[1] is None:
            t_ld = time.monotonic()
            detected_lang = gemini_stt.detect_audio_language(audio, cfg_run)
            if detected_lang in ("uz", "ru"):
                cfg_run["gemini_lang"] = detected_lang
            timings["lang_detect"] = round(time.monotonic() - t_ld, 1)

    words = chunk_langs = lang = None
    if cfg_run.get("stt_engine") == "gemini" and cfg_run.get("gemini_mode", "verbatim") != "smart":
        from . import gemini_stt

        progress(10, "Nutq va gapiruvchilar aniqlanmoqda")
        t_td = time.monotonic()
        res = gemini_stt.transcribe_with_diarization(audio, cfg_run, progress)
        if res is not None:
            words, chunk_langs, lang = res
            timings["transcribe_diarize"] = round(time.monotonic() - t_td, 1)

    if words is None:
        if cfg_run.get("stt_engine") == "gemini" and duration <= 24 * 60.0:
            from . import gemini_stt

            t_td = time.monotonic()
            with ThreadPoolExecutor(max_workers=2) as pool:
                f_diar = pool.submit(diarize, audio, cfg_run, progress)
                f_stt = pool.submit(gemini_stt.transcribe_full_audio, audio, cfg_run)
                turns = f_diar.result()
                dwords, _ = f_stt.result()

            log.info("Diarizatsiya: %d bo'lak, %d gapiruvchi", len(turns), len({t[2] for t in turns}))
            turns = merge_similar_speakers(turns, audio, cfg_run) if turns else [(0.0, duration, 0)]
            chunks = make_chunks(turns, duration)
            words, chunk_langs, lang = gemini_stt.align_words_to_chunks(dwords, chunks, cfg_run)
            timings["transcribe_diarize"] = round(time.monotonic() - t_td, 1)
        else:
            t_d = time.monotonic()
            turns = diarize(audio, cfg_run, progress)
            log.info("Diarizatsiya: %d bo'lak, %d gapiruvchi", len(turns), len({t[2] for t in turns}))
            turns = merge_similar_speakers(turns, audio, cfg_run) if turns else [(0.0, duration, 0)]
            timings["diarize"] = round(time.monotonic() - t_d, 1)

            progress(30, "Nutq matnga aylantirilmoqda")
            chunks = make_chunks(turns, duration)
            t_tr = time.monotonic()
            words, chunk_langs, lang = transcribe_chunks(audio, chunks, cfg_run, progress)
            timings["transcribe"] = round(time.monotonic() - t_tr, 1)

    progress(97, "Jumlalar tuzilmoqda")
    utts = group_utterances(words, chunk_langs, default_lang=lang)
    clean_punctuation(utts)
    utts = [u for u in utts if u.words]
    if (cfg_run.get("emb_model") or cfg_run.get("embed_fn")) and len(utts) >= 2:
        t_vb = time.monotonic()
        utts = verify_speaker_boundaries(audio, utts, cfg_run)
        timings["verify_speakers"] = round(time.monotonic() - t_vb, 1)
    if cfg_run.get("stt_engine") == "gemini" and cfg_run.get("gemini_refine") and utts:
        from . import gemini_stt

        progress(85, "Matn imlosi tekshirilmoqda")
        t_ref = time.monotonic()
        gemini_stt.refine_utterances(audio, utts, cfg_run, progress)
        timings["refine"] = round(time.monotonic() - t_ref, 1)
        _, forced_lang = gemini_stt.effective_lang_codes(cfg_run)
        if not forced_lang:
            totals: dict[str, float] = {}
            for u in utts:
                if u.language in ALLOWED_LANGS:
                    totals[u.language] = totals.get(u.language, 0.0) + max(0.0, u.end - u.start)
            if totals:
                lang = max(totals, key=totals.get)
    capitalize_sentences(utts)
    speakers = relabel(utts)

    # Har bir gapiruvchining ovoz izi — tanish ovozlar bilan solishtirish uchun
    voices = {}
    if cfg.get("emb_model"):
        from . import voice
        t_v = time.monotonic()
        for spk in speakers:
            spans = [(u.start, u.end) for u in utts if u.speaker == spk]
            secs = sum(e - s for s, e in spans)
            try:
                emb = voice.embed(cfg["emb_model"], voice.collect(audio, spans))
            except Exception:  # noqa: BLE001 — ovoz izi ixtiyoriy
                log.warning("Ovoz izi hisoblanmadi (gapiruvchi %s)", spk)
                emb = None
            voices[spk] = (emb, round(secs, 1))
        timings["voices"] = round(time.monotonic() - t_v, 1)
    return PipelineResult(
        duration=duration, language=lang, speakers=speakers, utterances=utts, voices=voices, timings=timings
    )
