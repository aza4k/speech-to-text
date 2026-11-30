"""Majlisda tilga olingan muhim faktlarni ajratish: vaqt, sana, summa, qonun moddasi.

Qidiruvdagi normallashtirish ishlatiladi, shuning uchun so'z bilan aytilgan sonlar ham
("beshinchi dekabr", "восемнадцать тридцать") raqam sifatida taniladi.
"""
from __future__ import annotations

import re

from .textnorm import normalize_tokens

UZ_MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
RU_MONTHS = ["январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр"]
MONTH_LABEL = UZ_MONTHS

TIME_PREFIX = {"soat", "soatda", "в", "к", "с", "до", "около", "примерно"}
CURRENCY = [
    (re.compile(r"^so'?m|^сум|^soum"), "so'm"),
    (re.compile(r"^dollar|^доллар|^\$"), "AQSh dollari"),
    (re.compile(r"^rubl|^рубл"), "rubl"),
    (re.compile(r"^yevro|^евро"), "yevro"),
]
MULT_WORD = re.compile(r"^(ming|million|milliard|тысяч|миллион|миллиард)")
ARTICLE_WORDS = re.compile(r"^(modda|moddasi|moddasiga|moddasida|moddaga|moddada|статья|статьи|статьей|статье|статью|ст|моддаси)$")


def _month(tok: str) -> int | None:
    t = tok.replace("'", "")
    for i, m in enumerate(UZ_MONTHS):
        if t.startswith(m) and len(t) - len(m) <= 4:
            return i + 1
    for i, m in enumerate(RU_MONTHS):
        if t.startswith(m) and (i != 4 or t in ("мая", "май", "мае")) and len(t) - len(m) <= 3:
            return i + 1
    return None


def _fmt_num(n: str) -> str:
    try:
        return f"{int(n):,}".replace(",", " ")
    except ValueError:
        return n


def _hhmm(h: int, m: int) -> str | None:
    if 0 <= h <= 23 and 0 <= m <= 59:
        return f"{h:02d}:{m:02d}"
    return None


def extract(text: str) -> list[dict]:
    """[{type, value, start_word, end_word}] — so'z indekslari matnning bo'sh joy bo'yicha bo'linishiga mos."""
    facts: list[dict] = []
    # "18:30" ko'rinishidagi vaqt va "20.10.2026" sanalarini normallashtirishdan oldin topamiz
    for i, word in enumerate(text.split()):
        m = re.search(r"\b(\d{1,2})[:.](\d{2})\b", word)
        d = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", word)
        if d:
            day, mon, year = int(d.group(1)), int(d.group(2)), int(d.group(3))
            if 1 <= day <= 31 and 1 <= mon <= 12:
                facts.append({"type": "date", "value": f"{day}-{MONTH_LABEL[mon - 1]} {year}", "start_word": i, "end_word": i})
        elif m and ":" in word:
            v = _hhmm(int(m.group(1)), int(m.group(2)))
            if v:
                facts.append({"type": "time", "value": v, "start_word": i, "end_word": i})

    words = text.split()
    raw = normalize_tokens(text)
    # "5 million" → 5000000 (raqam + so'z bilan aytilgan ko'paytuvchi)
    toks: list[tuple[str, int]] = []
    for tok, wi in raw:
        if (toks and tok in ("1000", "1000000", "1000000000") and toks[-1][0].isdigit()
                and MULT_WORD.match(words[wi].lower()) and toks[-1][1] != wi):
            toks[-1] = (str(int(toks[-1][0]) * int(tok)), toks[-1][1])
            continue
        toks.append((tok, wi))
    n = len(toks)
    used: set[int] = {f["start_word"] for f in facts}
    i = 0
    while i < n:
        tok, wi = toks[i]
        nxt = toks[i + 1][0] if i + 1 < n else ""
        nxt2 = toks[i + 2][0] if i + 2 < n else ""

        # Qonun moddasi: "177-modda", "177 moddasi", "статья 158"
        if tok.isdigit() and ARTICLE_WORDS.match(nxt):
            facts.append({"type": "article", "value": f"{tok}-modda", "start_word": wi, "end_word": toks[i + 1][1]})
            i += 2
            continue
        if ARTICLE_WORDS.match(tok) and nxt.isdigit():
            facts.append({"type": "article", "value": f"{nxt}-modda", "start_word": wi, "end_word": toks[i + 1][1]})
            i += 2
            continue

        # Sana: "20 октября [2026]", "5 dekabr"
        if tok.isdigit() and 1 <= int(tok) <= 31 and _month(nxt):
            mon = _month(nxt)
            end = i + 1
            label = f"{int(tok)}-{MONTH_LABEL[mon - 1]}"
            if nxt2.isdigit() and len(nxt2) == 4:
                label += f" {nxt2}"
                end = i + 2
            facts.append({"type": "date", "value": label, "start_word": wi, "end_word": toks[end][1]})
            i = end + 1
            continue

        # Summa: "5 million so'm", "300 долларов"
        if tok.isdigit():
            cur = next((name for rx, name in CURRENCY if rx.match(nxt)), None)
            if cur:
                facts.append({"type": "money", "value": f"{_fmt_num(tok)} {cur}", "start_word": wi, "end_word": toks[i + 1][1]})
                i += 2
                continue

        # Vaqt: "soat 18 30", "в 1830", "soat 11 da"
        if tok in TIME_PREFIX and nxt.isdigit() and wi not in used:
            v, end = None, i + 1
            if len(nxt) in (3, 4):
                v = _hhmm(int(nxt[:-2]), int(nxt[-2:]))
            elif nxt2.isdigit() and len(nxt2) <= 2:
                v = _hhmm(int(nxt), int(nxt2))
                end = i + 2
            elif tok.startswith("soat") or tok in ("в", "к", "до"):
                h = int(nxt)
                v = _hhmm(h, 0) if 1 <= h <= 23 and (tok.startswith("soat") or nxt2 in ("часов", "часа", "час", "da")) else None
            if v and toks[i + 1][1] not in used:
                facts.append({"type": "time", "value": v, "start_word": toks[i + 1][1], "end_word": toks[end][1]})
                i = end + 1
                continue
        i += 1
    facts.sort(key=lambda f: f["start_word"])
    return facts
