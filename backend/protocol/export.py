"""Bayonnoma loyihasini DOCX / TXT ko'rinishida tayyorlash."""
from __future__ import annotations

import io

from django.utils import timezone

from . import facts as facts_mod
from .models import AuditEvent, Recording

FACT_LABELS = {"time": "Vaqt", "date": "Sana", "money": "Summa", "article": "Modda"}


def _facts(rec: Recording):
    speakers = {s.pk: s.display_name for s in rec.speakers.all()}
    rows = []
    for u in rec.utterances.all():
        for f in facts_mod.extract(u.text):
            rows.append((fmt_time(u.start), FACT_LABELS[f["type"]], f["value"], speakers.get(u.speaker_id, "")))
    return rows


def _edits(rec: Recording) -> int:
    return rec.events.filter(action=AuditEvent.Action.EDIT_TEXT).count()

DISCLAIMER = (
    "Ushbu hujjat AI Protokol tizimi yordamida sud majlisi audio yozuvidan avtomatik tayyorlangan LOYIHA. "
    "U rasmiy bayonnoma emas: kotib tomonidan asl audio bilan solishtirib tekshirilishi va "
    "raislik qiluvchi tomonidan imzolanishi shart."
)


def fmt_time(sec: float) -> str:
    sec = int(round(sec or 0))
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _blocks(rec: Recording):
    """Ketma-ket kelgan bir gapiruvchi jumlalarini bitta xatboshiga birlashtiradi."""
    speakers = {s.pk: s.display_name for s in rec.speakers.all()}
    blocks = []
    for u in rec.utterances.all():
        name = speakers.get(u.speaker_id, "Noma'lum")
        if blocks and blocks[-1]["name"] == name and u.start - blocks[-1]["end"] < 3:
            blocks[-1]["texts"].append(u.text)
            blocks[-1]["end"] = u.end
            blocks[-1]["verified"] &= u.verified
        else:
            blocks.append({"name": name, "start": u.start, "end": u.end, "texts": [u.text], "verified": u.verified})
    return blocks


def _header_rows(rec: Recording):
    rows = [
        ("Sud", rec.court_name),
        ("Ish raqami", rec.case_number),
        ("Majlis sanasi", rec.hearing_date.strftime("%d.%m.%Y") if rec.hearing_date else ""),
        ("Raislik qiluvchi", rec.presiding_judge),
        ("Sud majlisi kotibi", rec.secretary),
        ("Audio yozuv", f"{rec.original_name} ({fmt_time(rec.duration)})"),
        ("Majlis ishtirokchilari", ", ".join(s.display_name for s in rec.speakers.all())),
        ("Audio raqamli izi (SHA-256)", rec.sha256),
    ]
    return [(k, v) for k, v in rows if v]


def _stats(rec: Recording):
    utts = list(rec.utterances.all())
    return len(utts), sum(u.verified for u in utts)


def export_txt(rec: Recording) -> bytes:
    out = io.StringIO()
    out.write("SUD MAJLISI BAYONNOMASI (LOYIHA)\n")
    out.write(f"{rec.title}\n\n")
    for k, v in _header_rows(rec):
        out.write(f"{k}: {v}\n")
    out.write("\nMAJLIS BAYONI\n" + "-" * 60 + "\n")
    for b in _blocks(rec):
        mark = "" if b["verified"] else " [tekshirilmagan]"
        out.write(f"[{fmt_time(b['start'])}] {b['name']}{mark}:\n{' '.join(b['texts'])}\n\n")
    fact_rows = _facts(rec)
    if fact_rows:
        out.write("-" * 60 + "\nMAJLISDA TILGA OLINGAN MUHIM MA'LUMOTLAR\n")
        for t, kind, value, who in fact_rows:
            out.write(f"[{t}] {kind}: {value} — {who}\n")
    total, verified = _stats(rec)
    out.write("-" * 60 + "\n")
    out.write(f"Audio bilan tekshirilgan jumlalar: {verified} / {total}\n")
    out.write(f"Kotib tomonidan kiritilgan tahrirlar: {_edits(rec)}\n")
    out.write(f"Tayyorlangan vaqt: {timezone.localtime().strftime('%d.%m.%Y %H:%M')}\n\n")
    out.write(DISCLAIMER + "\n\n")
    out.write("Raislik qiluvchi: ____________________        Kotib: ____________________\n")
    return out.getvalue().encode("utf-8")


def export_docx(rec: Recording) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(12)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("SUD MAJLISI BAYONNOMASI")
    r.bold = True
    r.font.size = Pt(14)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("(loyiha)")
    r.italic = True

    if rec.title:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run(rec.title).bold = True

    rows = _header_rows(rec)
    if rows:
        t = doc.add_table(rows=0, cols=2)
        t.style = "Table Grid"
        for k, v in rows:
            cells = t.add_row().cells
            cells[0].text = k
            cells[1].text = v
            cells[0].paragraphs[0].runs[0].bold = True

    doc.add_paragraph()
    h = doc.add_paragraph()
    h.add_run("MAJLIS BAYONI").bold = True

    for b in _blocks(rec):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(6)
        rt = p.add_run(f"[{fmt_time(b['start'])}] ")
        rt.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
        rt.font.size = Pt(10)
        p.add_run(f"{b['name']}: ").bold = True
        p.add_run(" ".join(b["texts"]))
        if not b["verified"]:
            rm = p.add_run("  [tekshirilmagan]")
            rm.italic = True
            rm.font.size = Pt(9)
            rm.font.color.rgb = RGBColor(0xB0, 0x40, 0x00)

    fact_rows = _facts(rec)
    if fact_rows:
        doc.add_paragraph()
        h = doc.add_paragraph()
        h.add_run("MAJLISDA TILGA OLINGAN MUHIM MA'LUMOTLAR").bold = True
        t = doc.add_table(rows=1, cols=4)
        t.style = "Table Grid"
        for cell, title in zip(t.rows[0].cells, ("Audio vaqti", "Turi", "Qiymati", "Kim aytdi")):
            cell.text = title
            cell.paragraphs[0].runs[0].bold = True
        for row in fact_rows:
            cells = t.add_row().cells
            for cell, value in zip(cells, row):
                cell.text = value

    total, verified = _stats(rec)
    doc.add_paragraph()
    doc.add_paragraph(f"Audio bilan tekshirilgan jumlalar: {verified} / {total}")
    doc.add_paragraph(f"Kotib tomonidan kiritilgan tahrirlar: {_edits(rec)} (to'liq tarix tizimda saqlanadi)")
    doc.add_paragraph(f"Tayyorlangan vaqt: {timezone.localtime().strftime('%d.%m.%Y %H:%M')}")
    p = doc.add_paragraph()
    r = p.add_run(DISCLAIMER)
    r.italic = True
    r.font.size = Pt(9)
    doc.add_paragraph()
    doc.add_paragraph("Raislik qiluvchi: ____________________")
    doc.add_paragraph("Sud majlisi kotibi: ____________________")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
