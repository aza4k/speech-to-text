from __future__ import annotations

import re

APOS = str.maketrans({"ʻ": "'", "‘": "'", "’": "'", "`": "'", "ʼ": "'", "ё": "е"})

CYR_UZ = {
    "ў": "o'", "қ": "q", "ғ": "g'", "ҳ": "h", "ш": "sh", "ч": "ch",
}

UZ_UNITS = {
    "nol": 0, "bir": 1, "ikki": 2, "uch": 3, "to'rt": 4, "tort": 4, "besh": 5, "olti": 6,
    "yetti": 7, "sakkiz": 8, "to'qqiz": 9, "toqqiz": 9,
}
UZ_TENS = {
    "o'n": 10, "on": 10, "yigirma": 20, "o'ttiz": 30, "ottiz": 30, "qirq": 40, "ellik": 50,
    "oltmish": 60, "yetmish": 70, "sakson": 80, "to'qson": 90, "toqson": 90,
}
UZ_MULT = {"yuz": 100, "ming": 1000, "million": 1_000_000}
UZ_SUFFIXES = sorted(
    ["inchi", "nchi", "ta", "tasi", "da", "dan", "ga", "ni", "ning", "lab", "ga", "gacha", "dagi", "yil", "nchisi"],
    key=len, reverse=True,
)

RU_NUM = {
    "ноль": 0, "нуль": 0, "один": 1, "одна": 1, "одно": 1, "два": 2, "две": 2, "три": 3, "четыре": 4,
    "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "одиннадцать": 11,
    "двенадцать": 12, "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16,
    "семнадцать": 17, "восемнадцать": 18, "девятнадцать": 19,
}
RU_TENS = {
    "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60,
    "семьдесят": 70, "восемьдесят": 80, "девяносто": 90,
}
RU_HUNDREDS = {
    "сто": 100, "двести": 200, "триста": 300, "четыреста": 400, "пятьсот": 500,
    "шестьсот": 600, "семьсот": 700, "восемьсот": 800, "девятьсот": 900,
}
RU_THOUSAND = ("тысяч",)


RU_SPECIAL = {
    "двух": 2, "трех": 3, "трем": 3, "трём": 3, "четырех": 4, "одного": 1, "одной": 1, "одному": 1,
    "восьми": 8, "сорока": 40, "ста": 100, "девяноста": 90, "пятидесяти": 50, "шестидесяти": 60,
    "семидесяти": 70, "восьмидесяти": 80, "двухсот": 200, "трехсот": 300, "пятисот": 500,
}
RU_CASE_SUFFIXES = ("и", "ью", "ьми")


def _ru_lookup(word: str):
    if word in RU_SPECIAL:
        return ("num", RU_SPECIAL[word])
    for table in (RU_NUM, RU_TENS, RU_HUNDREDS):
        if word in table:
            return ("num", table[word])
    for base, val in list(RU_NUM.items()) + list(RU_TENS.items()):
        if base.endswith("ь"):
            stem = base[:-1]
            if any(word == stem + suf for suf in RU_CASE_SUFFIXES):
                return ("num", val)
    if word.startswith(RU_THOUSAND):
        return ("mult", 1000)
    return None


def _uz_base(w: str):
    if w in UZ_UNITS:
        return ("num", UZ_UNITS[w])
    if w in UZ_TENS:
        return ("num", UZ_TENS[w])
    if w in UZ_MULT:
        return ("mult", UZ_MULT[w])
    return None


def _uz_lookup(word: str):
    hit = _uz_base(word)
    if hit:
        return hit
    for suf in UZ_SUFFIXES:
        if word.endswith(suf) and len(word) > len(suf) + 1:
            hit = _uz_base(word[: -len(suf)])
            if hit:
                return hit
    return None


def _lookup(word: str):
    if re.search(r"[а-я]", word):
        return _ru_lookup(word)
    return _uz_lookup(word)


def _place(v: int) -> int:
    return 1 if v < 10 else 10 if v < 100 else 100


WORD_RE = re.compile(r"[\w']+", re.UNICODE)


def basic_norm(text: str) -> str:
    t = text.lower().translate(APOS)
    return t


def tokenize(text: str) -> list[tuple[str, int]]:
    out = []
    for idx, raw in enumerate(text.split()):
        for tok in WORD_RE.findall(basic_norm(raw)):
            tok = tok.strip("'")
            if tok:
                out.append((tok, idx))
    return out


def normalize_tokens(text: str) -> list[tuple[str, int]]:
    toks = tokenize(text)
    out: list[tuple[str, int]] = []
    i = 0
    while i < len(toks):
        tok, idx = toks[i]
        hit = _lookup(tok)
        if not hit:
            out.append((tok, idx))
            i += 1
            continue
        total, current, last, j = 0, 0, 10**9, i
        while j < len(toks):
            h = _lookup(toks[j][0])
            if not h:
                break
            kind, val = h
            if kind == "num":
                if (current or total) and _place(val) >= last:
                    break
                current += val
                last = 1 if (val < 10 or 11 <= val <= 19) else _place(val)
            else:
                current = (current or 1) * val
                if val >= 1000:
                    total += current
                    current = 0
                last = val
            j += 1
        out.append((str(total + current), idx))
        i = j
    return out


def search_tokens(text: str) -> list[str]:
    return [t for t, _ in normalize_tokens(text)]


def query_tokens(query: str) -> list[str]:
    return search_tokens(query)


_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "i", "ь": "",
    "э": "e", "ю": "yu", "я": "ya", "ў": "o", "қ": "q", "ғ": "g", "ҳ": "h",
}


def fold(tok: str) -> str:
    t = "".join(_TRANSLIT.get(ch, ch) for ch in tok)
    t = t.replace("'", "").replace("zh", "j").replace("x", "h")
    t = t.replace("yo", "e")
    return t


def _edit_distance_le(a: str, b: str, k: int) -> bool:
    if abs(len(a) - len(b)) > k:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            best = min(best, cur[j])
        if best > k:
            return False
        prev = cur
    return prev[-1] <= k


def _word_match(a: str, b: str) -> bool:
    if a == b:
        return True
    if b.isdigit() or a.isdigit():
        return False
    if len(b) >= 3 and a.startswith(b):
        return True
    if len(b) >= 5:
        k = 1 if len(b) < 8 else 2
        if _edit_distance_le(a, b, k) or (len(a) > len(b) and _edit_distance_le(a[: len(b)], b, k)):
            return True
    return False


def _split_numeric(text: str) -> str:
    return re.sub(r"(\d)[:.,\-](\d)", r"\1 \2", text)


def find_matches(text: str, query: str) -> list[tuple[int, int]]:
    q = [fold(t) for t in query_tokens(query)]
    if not q:
        return []
    norm = normalize_tokens(text)
    toks = [fold(t) for t, _ in norm]
    res: list[tuple[int, int]] = []

    if all(t.isdigit() for t in q):
        target = "".join(q)
        for i in range(len(toks)):
            acc = ""
            for j in range(i, min(i + 3, len(toks))):
                if not toks[j].isdigit():
                    break
                acc += toks[j]
                if acc == target:
                    res.append((norm[i][1], norm[j][1]))
                    break
                if not target.startswith(acc):
                    break
        return res

    n = len(q)
    for i in range(len(toks) - n + 1):
        if all(_word_match(toks[i + k], q[k]) for k in range(n)):
            res.append((norm[i][1], norm[i + n - 1][1]))
    return res
