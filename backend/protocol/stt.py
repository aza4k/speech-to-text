"""Nutqni matnga aylantirish yadrosi: modellar, tilni aniqlash va til bo'yicha marshrutlash.

Fayl yuklangandagi pipeline ham, jonli rejim ham shu moduldan foydalanadi.

Til qanday aniqlanadi (o'zbek / rus), bir nechta mustaqil signal birlashtiriladi:

1. **Til aniqlovchi model** (`AIP_LID_MODEL`, odatda asl ko'p tilli Whisper). O'zbekchaga
   fine-tune qilingan model til aniqlashda o'zbekchaga og'adi, shuning uchun asosiy signal
   neytral modeldan olinadi. Ehtimollar faqat uz va ru orasida qayta normallanadi.
2. **Kontekst:** shu gapiruvchining oldingi tili va yaqindagi bo'lak tili (yumshoq prior).
3. **Yozuv tekshiruvi:** dekodlangan matnning alifbosi. O'zbek modeli lotincha yozadi;
   agar u "o'zbekcha" deb kirillcha ruscha matn chiqarsa yoki rus modeli lotincha o'zbek
   so'zlarini chiqarsa, til noto'g'ri tanlangan.
4. **Shubhali joyda ikki tilda dekodlash:** ishonch past bo'lsa, bo'lak ikkala tilda (har biri
   o'z modelida) dekodlanadi va so'z ishonchi, alifbo mosligi va til ehtimoli bo'yicha eng
   yaxshisi tanlanadi.

Model marshruti: o'zbekcha bo'laklar `AIP_STT_MODEL` (o'zbekchaga moslangan), ruscha
bo'laklar `AIP_STT_MODEL_RU` (asl ko'p tilli Whisper, masalan large-v3-turbo). O'zbekchaga
fine-tune qilingan kichik model ruschani yomonlashtirgan ("зовут" → "зовод"), shuning uchun
ruscha nutq kuchli ko'p tilli modelga yuboriladi.
"""
from __future__ import annotations

import logging
import math
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)
SR = 16000
LANGS = ("uz", "ru")

# ---------------------------------------------------------------- modellar

_lock = threading.Lock()
_models: dict = {}


def model_exists(path: str | None) -> bool:
    return bool(path) and (Path(path) / "model.bin").exists()


def get_model(path: str, compute: str, threads: int):
    """Bir xil yo'ldagi model jarayon ichida bir marta yuklanadi."""
    with _lock:
        if path not in _models:
            from faster_whisper import WhisperModel

            log.info("STT model yuklanmoqda: %s", path)
            _models[path] = WhisperModel(path, device="cpu", compute_type=compute, cpu_threads=threads)
        return _models[path]


@dataclass
class Engine:
    """Tilga qarab model tanlaydigan va tilni aniqlaydigan dvigatel."""

    uz_model: object
    ru_model: object
    lid_model: object | None = None      # neytral til aniqlovchi (None → uz_model)
    beam: int = 1
    hotwords: dict = field(default_factory=dict)   # til -> "ism1 ism2 ..."
    prompts: dict = field(default_factory=dict)    # til -> initial_prompt

    @classmethod
    def from_cfg(cls, cfg: dict) -> "Engine":
        compute, threads = cfg["compute"], cfg["threads"]
        uz = get_model(cfg["stt_model"], compute, threads)
        ru_path = cfg.get("stt_model_ru")
        ru = get_model(ru_path, compute, threads) if model_exists(ru_path) else uz
        lid_path = cfg.get("lid_model")
        if model_exists(lid_path):
            lid = get_model(lid_path, compute, threads)
        else:  # alohida LID modeli bo'lmasa, ko'p tilli rus modeli yaxshiroq hakam
            lid = ru if ru is not uz else None
        return cls(uz_model=uz, ru_model=ru, lid_model=lid, beam=cfg.get("beam", 1),
                   hotwords=cfg.get("hotwords") or {}, prompts=cfg.get("prompts") or {})

    def model_for(self, lang: str):
        return self.ru_model if lang == "ru" else self.uz_model


# ---------------------------------------------------------------- til ehtimollari

def lang_probs(model, clip: np.ndarray) -> dict[str, float]:
    """Model bo'yicha P(uz), P(ru), faqat shu ikki til orasida normallangan."""
    try:
        _, _, probs = model.detect_language(audio=clip)
    except Exception:  # noqa: BLE001 — juda qisqa bo'lak va h.k.
        return {"uz": 0.5, "ru": 0.5}
    p = {k: float(v) for k, v in probs if k in LANGS}
    # Kichik ko'p tilli modellar o'zbekchani ba'zan qozoq/turk/tojik deb biladi: ularni uz ga qo'shamiz
    p["uz"] = p.get("uz", 0.0) + sum(float(v) for k, v in probs if k in ("kk", "tr", "tg", "tk", "ky", "az")) * 0.5
    total = p.get("uz", 0.0) + p.get("ru", 0.0)
    if total <= 1e-6:
        return {"uz": 0.5, "ru": 0.5}
    return {k: p.get(k, 0.0) / total for k in LANGS}


# ---------------------------------------------------------------- alifbo tekshiruvi

_CYR = re.compile(r"[Ѐ-ӿ]")
_LAT = re.compile(r"[A-Za-z]")
_RU_ONLY = set("ыщЫЩ")                 # o'zbek kirill yozuvida deyarli uchramaydi
_UZ_CYR_ONLY = set("ўқғҳЎҚҒҲ")          # rus tilida yo'q
_UZ_LAT_MARK = re.compile(r"(o['ʻ‘’`]|g['ʻ‘’`]|\bsh|\bch|ng\b)", re.I)


def script_fit(text: str, lang: str) -> float:
    """Matn alifbosi tanlangan tilga qanchalik mos: 1 — to'liq mos, 0 — umuman mos emas."""
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 4:
        return 0.75  # juda qisqa — xulosa qilmaymiz
    cyr = sum(1 for c in letters if _CYR.match(c))
    lat = sum(1 for c in letters if _LAT.match(c))
    cyr_share = cyr / len(letters)
    if lang == "ru":
        fit = cyr_share
        if any(c in _UZ_CYR_ONLY for c in text):
            fit -= 0.35
        if lat and _UZ_LAT_MARK.search(text):
            fit -= 0.25
        return max(0.0, min(1.0, fit))
    # uz: o'zbek modeli lotincha yozadi; kirillcha bo'lsa — faqat o'zbek harflari bo'lsagina mos
    if cyr_share < 0.3:
        return 1.0 if lat else 0.75
    uz_cyr = any(c in _UZ_CYR_ONLY for c in text)
    ru_cyr = any(c in _RU_ONLY for c in text)
    if uz_cyr and not ru_cyr:
        return 0.8
    return max(0.0, 1.0 - cyr_share)


# ---------------------------------------------------------------- dekodlash

@dataclass
class DWord:
    w: str
    s: float   # bo'lak ichidagi vaqt (soniya)
    e: float
    p: float


@dataclass
class Decoded:
    lang: str
    words: list[DWord]
    lid: float = 0.5           # tanlangan til ehtimoli
    score: float = 0.0          # yakuniy ball (taqqoslash uchun)
    tried: tuple = ()           # qaysi tillar sinab ko'rildi

    @property
    def text(self) -> str:
        return "".join(w.w for w in self.words).strip()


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


def _run(model, clip, lang, fast, beam, hotwords, prompt):
    segments, _ = model.transcribe(
        clip,
        language=lang,
        beam_size=1 if fast else beam,
        word_timestamps=True,
        vad_filter=False,  # bo'lak allaqachon nutq
        condition_on_previous_text=False,
        temperature=[0.0] if fast else [0.0, 0.4],
        hallucination_silence_threshold=None if fast else 1.5,
        no_speech_threshold=0.6,
        hotwords=hotwords,
        initial_prompt=prompt,
    )
    return list(segments)


def decode(engine: Engine, clip: np.ndarray, lang: str, fast: bool = False) -> list[DWord]:
    model = engine.model_for(lang)
    # O'zbekchaga fine-tune qilingan model hotwords bilan butunlay bo'sh natija qaytaradi
    # (sinovda: 14 so'z → 0 so'z). Shuning uchun hotwords faqat asl ko'p tilli modelga beriladi.
    hot = None if model is engine.uz_model else (engine.hotwords.get(lang) or None)
    prompt = engine.prompts.get(lang) or None
    segments = _run(model, clip, lang, fast, engine.beam, hot, prompt)
    if hot and not any((s.words or []) for s in segments):
        log.warning("Hotwords bilan bo'sh natija (%s) — hotwordsiz qayta dekodlanmoqda", lang)
        segments = _run(model, clip, lang, fast, engine.beam, None, prompt)
    out: list[DWord] = []
    for seg in segments:
        if seg.no_speech_prob > 0.8 and seg.avg_logprob < -0.8:
            continue  # sukunatdagi "gallyutsinatsiya"
        for w in collapse_repeats(seg.words or []):
            if w.word.strip():
                out.append(DWord(w=w.word, s=float(w.start), e=float(w.end), p=float(w.probability)))
    return out


def quality(words: list[DWord], lang: str, lid: float) -> float:
    """Ikki tildagi dekodlashni solishtirish uchun ball (0..1 atrofida)."""
    if not words:
        return 0.0
    # uzun so'zlarga ko'proq og'irlik: qisqa yuklama so'zlar ikkala tilda ham ishonchli chiqadi
    wts = [max(1, len(w.w.strip())) for w in words]
    conf = sum(w.p * k for w, k in zip(words, wts)) / sum(wts)
    text = "".join(w.w for w in words)
    return 0.45 * conf + 0.30 * script_fit(text, lang) + 0.25 * lid


# ---------------------------------------------------------------- til qarori

@dataclass
class LangContext:
    """Bitta yozuv (yoki jonli sessiya) davomidagi til xotirasi."""

    forced: str | None = None
    speaker_lang: dict = field(default_factory=dict)   # spk -> (til, ishonch)
    last: tuple | None = None                          # (oxirgi bo'lak oxiri, til)
    totals: dict = field(default_factory=dict)          # til -> soniya

    def prior(self, spk, start: float) -> dict[str, float]:
        """Kontekstdan keladigan yumshoq ehtimol (0.5 — neytral)."""
        p_ru = 0.5
        if spk in self.speaker_lang:
            lang, conf = self.speaker_lang[spk]
            shift = 0.12 * conf
            p_ru += shift if lang == "ru" else -shift
        if self.last and start - self.last[0] < 1.5:
            p_ru += 0.06 if self.last[1] == "ru" else -0.06
        p_ru = min(0.8, max(0.2, p_ru))
        return {"ru": p_ru, "uz": 1 - p_ru}

    def remember(self, spk, start: float, end: float, lang: str, conf: float):
        self.speaker_lang[spk] = (lang, conf)
        self.last = (end, lang)
        self.totals[lang] = self.totals.get(lang, 0.0) + (end - start)

    @property
    def main_lang(self) -> str:
        return max(self.totals, key=self.totals.get) if self.totals else (self.forced or "uz")


def _fuse(*dists: tuple[dict, float]) -> dict[str, float]:
    """Ehtimollarni log-chiziqli birlashtirish (og'irliklar bilan)."""
    logit = 0.0
    for d, w in dists:
        p = min(0.995, max(0.005, d["ru"]))
        logit += w * math.log(p / (1 - p))
    p_ru = 1 / (1 + math.exp(-logit))
    return {"ru": p_ru, "uz": 1 - p_ru}


CONFIDENT = 0.82      # bundan yuqori bo'lsa bitta tilda dekodlanadi
SCRIPT_OK = 0.55      # alifbo mosligi bundan past bo'lsa, ikkinchi til ham sinab ko'riladi


def transcribe_clip(engine: Engine, clip: np.ndarray, ctx: LangContext, spk=None, start: float = 0.0,
                    end: float | None = None, fast: bool = False) -> Decoded:
    """Bitta bo'lakni tilini aniqlab, mos modelda matnga aylantiradi."""
    end = start + len(clip) / SR if end is None else end
    if ctx.forced in LANGS:
        words = decode(engine, clip, ctx.forced, fast)
        ctx.remember(spk, start, end, ctx.forced, 1.0)
        return Decoded(ctx.forced, words, 1.0, quality(words, ctx.forced, 1.0), (ctx.forced,))

    dur = len(clip) / SR
    signals = []
    lid_model = engine.lid_model or engine.uz_model
    signals.append((lang_probs(lid_model, clip), 1.0))
    # Neytral model ikkilansa, o'zbek modelining fikri ham so'raladi (u o'zbekchani yaxshi taniydi)
    if engine.lid_model is not None and not fast and 0.25 < signals[0][0]["ru"] < 0.75:
        signals.append((lang_probs(engine.uz_model, clip), 0.6))
    # Qisqa bo'lakda akustik signal kuchsiz — kontekstga ko'proq ishonamiz
    signals.append((ctx.prior(spk, start), 1.0 if dur < 2.5 else 0.6))
    p = _fuse(*signals)
    first = "ru" if p["ru"] >= 0.5 else "uz"
    conf = p[first]

    words = decode(engine, clip, first, fast)
    best = Decoded(first, words, conf, quality(words, first, conf), (first,))
    need_second = conf < CONFIDENT or script_fit(best.text, first) < SCRIPT_OK
    if need_second and not fast:
        other = "uz" if first == "ru" else "ru"
        w2 = decode(engine, clip, other, fast)
        alt = Decoded(other, w2, p[other], quality(w2, other, p[other]), (first, other))
        best.tried = (first, other)
        if alt.score > best.score:
            log.debug("Til almashtirildi %s→%s (%.2f > %.2f): %s", first, other, alt.score, best.score, alt.text[:60])
            best = alt
    elif need_second and fast and script_fit(best.text, first) < 0.3:
        # Jonli rejimda faqat alifbo aniq mos kelmasa qayta dekodlaymiz
        other = "uz" if first == "ru" else "ru"
        best = Decoded(other, decode(engine, clip, other, fast), p[other], 0.0, (first, other))
    ctx.remember(spk, start, end, best.lang, best.lid)
    return best


# ---------------------------------------------------------------- ismlar va atamalar lug'ati

UZ_TERMS = ("sudlanuvchi jabrlanuvchi guvoh prokuror advokat himoyachi iltimosnoma ajrim hukm "
            "da'vogar javobgar moddasi")
RU_TERMS = "подсудимый потерпевший свидетель прокурор адвокат защитник ходатайство определение приговор статья"


def build_vocab(names: list[str], extra: str = "") -> tuple[dict, dict]:
    """Ish rekvizitlaridagi ismlardan va yuridik atamalardan hotwords tuzadi.

    Whisper prompti cheklangan (~224 token), shuning uchun ro'yxat qisqa ushlanadi.
    """
    seen, toks = set(), []
    for n in names + [extra]:
        for t in re.split(r"[\s,;]+", n or ""):
            t = t.strip(" .\"'«»()")
            if len(t) >= 3 and t.lower() not in seen:
                seen.add(t.lower())
                toks.append(t)
    names_str = " ".join(toks[:30])
    hot = {"uz": f"{names_str} {UZ_TERMS}".strip(), "ru": f"{names_str} {RU_TERMS}".strip()}
    # initial_prompt ataylab berilmaydi: sukunatda Whisper prompt matnini "takrorlab" yuborishi mumkin
    return hot, {}
