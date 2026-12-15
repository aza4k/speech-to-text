"""Rasmiy sud majlisi bayonnomasini DOCX va TXT ko'rinishida tayyorlash."""
from __future__ import annotations

import io
import re

from django.utils import timezone

from .models import Recording

_UZ_MONTHS = (
    "yanvar", "fevral", "mart", "aprel", "may", "iyun",
    "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr",
)
_RU_MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)
_SENT_SPLIT = re.compile(r"(?<=[.?!…])\s+")


def _is_russian(rec: Recording) -> bool:
    if rec.language == Recording.Language.RU:
        return True
    if rec.language == Recording.Language.UZ:
        return False
    if rec.detected_language == "ru":
        return True
    utts = list(rec.utterances.all())
    if not utts:
        return False
    ru_count = sum(1 for u in utts if u.language == "ru")
    return ru_count > len(utts) / 2


def _format_date(rec: Recording, *, russian: bool) -> str:
    d = rec.hearing_date or timezone.localtime(rec.created_at).date()
    if russian:
        return f"{d.day} {_RU_MONTHS[d.month - 1]} {d.year} года"
    return f"{d.year}-yil {d.day}-{_UZ_MONTHS[d.month - 1]} kuni"


def _turns(rec: Recording) -> list[dict]:
    """Ketma-ket kelgan bir gapiruvchining jumlalarini bitta yaxlit nutqqa birlashtiradi."""
    speakers = {s.pk: s.display_name for s in rec.speakers.all()}
    turns: list[dict] = []
    for u in rec.utterances.all():
        txt = (u.text or "").strip()
        if not txt:
            continue
        name = speakers.get(u.speaker_id) or "Ishtirokchi"
        if turns and turns[-1]["name"] == name:
            turns[-1]["texts"].append(txt)
        else:
            turns.append({"name": name, "texts": [txt]})
    return turns


def _split_paragraphs(text: str, max_chars: int = 550) -> list[str]:
    """Uzun monologlarni gap chegarasi bo'ylab ravon xatboshilarga ajratadi."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    sentences = _SENT_SPLIT.split(text)
    paras: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for s in sentences:
        if cur and cur_len + len(s) + 1 > max_chars:
            paras.append(" ".join(cur))
            cur = [s]
            cur_len = len(s)
        else:
            cur.append(s)
            cur_len += len(s) + (1 if cur_len else 0)
    if cur:
        paras.append(" ".join(cur))
    return paras


def _opening_paragraphs(rec: Recording, *, russian: bool) -> list[str]:
    date_str = _format_date(rec, russian=russian)
    court = (rec.court_name or "").strip()
    judge = (rec.presiding_judge or "").strip()
    secretary = (rec.secretary or "").strip()
    title = (rec.title or "").strip()
    named_participants = [s.name.strip() for s in rec.speakers.all() if (s.name or "").strip()]

    paras: list[str] = []
    if russian:
        lead = [date_str]
        if court:
            lead.append(f"в открытом судебном заседании суда ({court})")
        else:
            lead.append("в открытом судебном заседании")
        if judge:
            lead.append(f"под председательством судьи {judge}")
        if secretary:
            lead.append(f"при секретаре {secretary}")
        if title:
            lead.append(f"рассмотрено дело «{title}»")
        paras.append(", ".join(lead) + ".")
        if named_participants:
            paras.append("В судебном заседании участвовали: " + ", ".join(named_participants) + ".")
        paras.append("Председательствующий объявил судебное заседание открытым и перешёл к рассмотрению дела.")
    else:
        lead = [date_str]
        if court:
            lead.append(f"{court}ning ochiq sud majlisida")
        else:
            lead.append("ochiq sud majlisida")
        if judge:
            lead.append(f"raislik etuvchi sudya {judge} raisligida")
        if secretary:
            lead.append(f"{secretary}ning kotibligida")
        if title:
            lead.append(f"«{title}» bo'yicha sud ishi ko'rib chiqildi")
        else:
            lead.append("sud ishi ko'rib chiqildi")
        paras.append(", ".join(lead) + ".")
        if named_participants:
            paras.append("Sud majlisida ishtirok etdilar: " + ", ".join(named_participants) + ".")
        paras.append("Raislik etuvchi sud majlisini ochiq deb e'lon qilib, ishni mazmunan ko'rib chiqishga o'tdi.")
    return paras


def export_txt(rec: Recording) -> bytes:
    russian = _is_russian(rec)
    out = io.StringIO()
    out.write(("ПРОТОКОЛ СУДЕБНОГО ЗАСЕДАНИЯ\n" if russian else "SUD MAJLISI BAYONNOMASI\n"))
    if (rec.case_number or "").strip():
        prefix = "Дело №" if russian else "Ish №"
        out.write(f"{prefix} {rec.case_number.strip()}\n")
    out.write("\n")

    for p in _opening_paragraphs(rec, russian=russian):
        out.write(f"    {p}\n")
    out.write("\n")

    for turn in _turns(rec):
        out.write(f"    {turn['name']}:\n")
        paras = _split_paragraphs(" ".join(turn["texts"]))
        for idx, para in enumerate(paras):
            prefix = "— " if idx == 0 else ""
            out.write(f"    {prefix}{para}\n")
        out.write("\n")

    if russian:
        out.write("\nПредседательствующий судья: ________________________\n")
        out.write("Секретарь судебного заседания: _____________________\n")
    else:
        out.write("\nRaislik etuvchi sudya: ________________________\n")
        out.write("Sud majlisi kotibi: _________________________\n")
    return out.getvalue().encode("utf-8")


def _set_run_font(style_or_run, name: str = "Times New Roman", size_pt: int | None = None) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    font = style_or_run.font
    font.name = name
    if size_pt is not None:
        font.size = Pt(size_pt)
    rpr = style_or_run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), name)


def _add_page_number_footer(section) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    section.different_first_page_header_footer = True
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    run = p.add_run()
    _set_run_font(run, "Times New Roman", 12)
    for tag, attrs, text in (
        ("w:fldChar", {"w:fldCharType": "begin"}, None),
        ("w:instrText", {"xml:space": "preserve"}, " PAGE "),
        ("w:fldChar", {"w:fldCharType": "separate"}, None),
        ("w:fldChar", {"w:fldCharType": "end"}, None),
    ):
        el = OxmlElement(tag)
        for k, v in attrs.items():
            el.set(qn(k), v)
        if text is not None:
            el.text = text
        run._r.append(el)


def _clear_table_borders(table) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tbl_pr = table._tbl.tblPr
    borders = tbl_pr.find(qn("w:tblBorders"))
    if borders is not None:
        tbl_pr.remove(borders)
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "none")
        borders.append(el)
    tbl_pr.append(borders)


def export_docx(rec: Recording) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    russian = _is_russian(rec)
    doc = Document()

    # Texnik izlardan toza rasmiy hujjat xususiyatlari
    props = doc.core_properties
    props.author = (rec.secretary or "").strip()
    props.last_modified_by = (rec.secretary or "").strip()
    props.comments = ""
    props.title = "ПРОТОКОЛ СУДЕБНОГО ЗАСЕДАНИЯ" if russian else "SUD MAJLISI BAYONNOMASI"

    # A4 sahifa va rasmiy sud hoshiyalari (chapdan tikish uchun 3.0 sm)
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(3.0)
    section.right_margin = Cm(1.5)
    _add_page_number_footer(section)

    normal = doc.styles["Normal"]
    _set_run_font(normal, "Times New Roman", 14)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.space_before = Pt(0)

    # Sarlavha
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(6 if (rec.case_number or "").strip() else 14)
    p.paragraph_format.line_spacing = 1.15
    r = p.add_run("ПРОТОКОЛ СУДЕБНОГО ЗАСЕДАНИЯ" if russian else "SUD MAJLISI BAYONNOMASI")
    r.bold = True
    _set_run_font(r, "Times New Roman", 14)

    if (rec.case_number or "").strip():
        sub = doc.add_paragraph()
        sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
        sub.paragraph_format.space_after = Pt(14)
        sub.paragraph_format.line_spacing = 1.15
        prefix = "Дело №" if russian else "Ish №"
        sr = sub.add_run(f"{prefix} {rec.case_number.strip()}")
        sr.bold = True
        _set_run_font(sr, "Times New Roman", 14)

    # Kirish qismi (tabiiy proza shaklida)
    for text in _opening_paragraphs(rec, russian=russian):
        op = doc.add_paragraph()
        op.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        op.paragraph_format.first_line_indent = Cm(1.25)
        op.paragraph_format.line_spacing = 1.5
        op.paragraph_format.space_after = Pt(6)
        run = op.add_run(text)
        _set_run_font(run, "Times New Roman", 14)

    # Majlis bayoni — gapiruvchilar bo'yicha ravon xatboshilar
    for turn in _turns(rec):
        sp = doc.add_paragraph()
        sp.alignment = WD_ALIGN_PARAGRAPH.LEFT
        sp.paragraph_format.first_line_indent = Cm(1.25)
        sp.paragraph_format.space_before = Pt(8)
        sp.paragraph_format.space_after = Pt(2)
        sp.paragraph_format.line_spacing = 1.5
        sp.paragraph_format.keep_with_next = True
        srun = sp.add_run(f"{turn['name']}:")
        srun.bold = True
        srun.underline = True
        _set_run_font(srun, "Times New Roman", 14)

        paras = _split_paragraphs(" ".join(turn["texts"]))
        for idx, para in enumerate(paras):
            tp = doc.add_paragraph()
            tp.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            tp.paragraph_format.first_line_indent = Cm(1.25)
            tp.paragraph_format.line_spacing = 1.5
            tp.paragraph_format.space_after = Pt(6)
            prefix = "— " if idx == 0 else ""
            trun = tp.add_run(f"{prefix}{para}")
            _set_run_font(trun, "Times New Roman", 14)

    # Rasmiy imzolar bloki
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(18)
    spacer.paragraph_format.space_after = Pt(0)

    sig = doc.add_table(rows=2, cols=2)
    sig.autofit = False
    _clear_table_borders(sig)

    judge_label = "Председательствующий судья" if russian else "Raislik etuvchi sudya"
    sec_label = "Секретарь судебного заседания" if russian else "Sud majlisi kotibi"
    judge_name = (rec.presiding_judge or "").strip()
    sec_name = (rec.secretary or "").strip()

    rows_data = [
        (judge_label, f"__________________   {judge_name}".rstrip()),
        (sec_label, f"__________________   {sec_name}".rstrip()),
    ]
    for r_idx, (left, right) in enumerate(rows_data):
        row = sig.rows[r_idx]
        c0, c1 = row.cells[0], row.cells[1]
        c0.width = Cm(8.5)
        c1.width = Cm(8.0)

        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_before = Pt(10)
        p0.paragraph_format.space_after = Pt(6)
        p0.paragraph_format.line_spacing = 1.15
        r0 = p0.add_run(left)
        r0.bold = True
        r0.italic = True
        _set_run_font(r0, "Times New Roman", 14)

        p1 = c1.paragraphs[0]
        p1.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p1.paragraph_format.space_before = Pt(10)
        p1.paragraph_format.space_after = Pt(6)
        p1.paragraph_format.line_spacing = 1.15
        r1 = p1.add_run(right)
        _set_run_font(r1, "Times New Roman", 14)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
