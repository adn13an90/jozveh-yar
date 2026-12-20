from pathlib import Path
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor


def _set_paragraph_rtl(paragraph):
    """تنظیم جهت پاراگراف به راست‌به‌چپ (RTL) در ساختار XML ورد"""
    pPr = paragraph._p.get_or_add_pPr()
    bidi = OxmlElement("w:bidi")
    pPr.append(bidi)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def _style_persian_run(run, font_name="B Nazanin", size_pt=13, bold=False, color=None):
    """تنظیم فونت فارسی (Complex Script) و جهت متن برای هر بخش"""
    run.bold = bold
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    if color:
        run.font.color.rgb = RGBColor(*color)

    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.append(rFonts)
    rFonts.set(qn("w:ascii"), "Arial")
    rFonts.set(qn("w:hAnsi"), "Arial")
    rFonts.set(qn("w:cs"), font_name)

    rtl = OxmlElement("w:rtl")
    rPr.append(rtl)


def create_word_document(title: str, sections: list[dict], output_path: Path) -> Path:
    """
    sections: لیستی از دیکشنری‌ها شامل:
    {"part": 1, "time_range": "00:00 تا 15:00", "text": "..."}
    """
    doc = Document()

    # تیتر اصلی جزوه
    heading_p = doc.add_paragraph()
    _set_paragraph_rtl(heading_p)
    heading_p.paragraph_format.space_after = Pt(14)
    heading_run = heading_p.add_run(f"جزوه پیاده‌سازی‌شده: {title}")
    _style_persian_run(heading_run, size_pt=18, bold=True, color=(20, 60, 120))

    for sec in sections:
        # زیرتیتر هر بخش ۱۵ دقیقه‌ای برای پیدا کردن راحت‌تر مطالب در فایل صوتی
        if len(sections) > 1:
            sub_p = doc.add_paragraph()
            _set_paragraph_rtl(sub_p)
            sub_p.paragraph_format.space_before = Pt(12)
            sub_p.paragraph_format.space_after = Pt(6)
            sub_run = sub_p.add_run(f"بخش {sec['part']} ({sec['time_range']})")
            _style_persian_run(sub_run, size_pt=14, bold=True, color=(45, 100, 160))

        # تقسیم متن به پاراگراف‌ها بدون تغییر در کلمات
        raw_text = (sec.get("text") or "").strip()
        paragraphs = [line.strip() for line in raw_text.splitlines() if line.strip()]
        if not paragraphs:
            paragraphs = ["(در این بخش گفتاری تشخیص داده نشد)"]

        for line in paragraphs:
            p = doc.add_paragraph()
            _set_paragraph_rtl(p)
            p.paragraph_format.line_spacing = 1.6
            p.paragraph_format.space_after = Pt(8)
            run = p.add_run(line)
            _style_persian_run(run, size_pt=13)

    doc.save(str(output_path))
    return output_path
