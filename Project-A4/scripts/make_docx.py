#!/usr/bin/env python3
"""report_src/REPORT.md -> report/ProjectA4_Report.docx, styled like the PDF.

Same source as make_pdf.py. Run scripts/build_report.py first.
Needs pandoc and python-docx (pip install python-docx)."""
import os
import re
import subprocess

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "report_src")
OUT = os.path.join(ROOT, "report", "ProjectA4_Report.docx")
FOOT = "ECSE 4320/6320 Project A4: Concurrent Hash Table and Cache Coherence on an Apple M5 Max"
NAVY = RGBColor(0x1F, 0x38, 0x64)
WIDTH_IN = 6.9
DIV_STYLES = {"title": "ReportTitle", "subtitle": "ReportSubtitle", "date": "ReportDate",
              "cap": "TableCaption2"}


def to_markdown():
    """HTML divs used by the PDF build become pandoc fenced divs with Word styles."""
    text = open(os.path.join(SRC, "REPORT.md"), encoding="utf-8").read()

    def div(m):
        body = re.sub(r"</?code>", "`", m.group(2))
        return f'::: {{custom-style="{DIV_STYLES[m.group(1).split()[0]]}"}}\n{body}\n:::\n'

    return re.sub(r'<div class="([^"]+)">(.*?)</div>', div, text)


def element(tag, **attrs):
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn("w:" + k), str(v))
    return e


def style(doc, name, size=None, color=None, bold=None, italic=False, before=0, after=6, align=None, keep=None):
    try:
        s = doc.styles[name]
    except KeyError:
        s = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    f = s.font
    f.name = "Courier New" if name == "Source Code" else "Calibri"
    rfonts = s.element.get_or_add_rPr().get_or_add_rFonts()
    for a in ("asciiTheme", "hAnsiTheme", "cstheme", "eastAsiaTheme"):
        rfonts.attrib.pop(qn("w:" + a), None)
    rfonts.set(qn("w:cs"), f.name)
    if size:
        f.size = Pt(size)
    f.color.rgb = color or RGBColor(0x11, 0x11, 0x11)
    f.italic = italic
    if bold is not None:
        f.bold = bold
    p = s.paragraph_format
    p.space_before, p.space_after, p.line_spacing = Pt(before), Pt(after), 1.05
    p.first_line_indent = 0
    if align is not None:
        p.alignment = align
    if keep is not None:
        p.keep_with_next = keep
    return s


def set_styles(doc):
    for name in ("Normal", "Body Text", "First Paragraph"):
        style(doc, name, 10.5)
    style(doc, "Compact", 10.5, after=1)
    style(doc, "ReportTitle", 20, NAVY, True, align=WD_ALIGN_PARAGRAPH.CENTER)
    style(doc, "ReportSubtitle", 11.5, RGBColor(0x55, 0x55, 0x55), align=WD_ALIGN_PARAGRAPH.CENTER, after=2)
    style(doc, "ReportDate", 10, RGBColor(0x55, 0x55, 0x55), align=WD_ALIGN_PARAGRAPH.CENTER, after=6)
    style(doc, "TableCaption2", 8.5, RGBColor(0x33, 0x33, 0x33), after=3, before=4, keep=True)
    style(doc, "Image Caption", 8.5, RGBColor(0x33, 0x33, 0x33), after=8)
    style(doc, "Captioned Figure", 10.5, after=2, align=WD_ALIGN_PARAGRAPH.CENTER, keep=True)
    h1 = style(doc, "Heading 1", 13.5, NAVY, True, before=12, after=6, keep=True)
    ppr = h1.element.get_or_add_pPr()
    border = element("w:pBdr")
    border.append(element("w:bottom", val="single", sz=10, space=2, color="1F3864"))
    ppr.insert(0, border)
    style(doc, "Heading 2", 11.5, NAVY, True, before=8, after=4, keep=True)


def set_page(doc):
    for sec in doc.sections:
        sec.page_width, sec.page_height = Inches(8.5), Inches(11)
        sec.left_margin = sec.right_margin = Inches(0.8)
        sec.top_margin, sec.bottom_margin = Inches(0.75), Inches(0.8)
        p = sec.footer.paragraphs[0] if sec.footer.paragraphs else sec.footer.add_paragraph()
        p.paragraph_format.tab_stops.add_tab_stop(Inches(WIDTH_IN), alignment=2)  # right tab
        run = p.add_run(FOOT + "\tPage ")
        field = element("w:fldSimple", instr="PAGE")
        number = element("w:r")
        t = element("w:t")
        t.text = "1"
        number.append(t)
        field.append(number)
        p._p.append(field)
        for r in [run]:
            r.font.size, r.font.color.rgb = Pt(8), RGBColor(0x66, 0x66, 0x66)
        rpr = element("w:rPr")
        rpr.append(element("w:color", val="666666"))
        rpr.append(element("w:sz", val=16))
        number.insert(0, rpr)


def column_widths(table):
    """Share the text width by content length, never narrower than the longest word."""
    cols = list(zip(*[[c.text for c in row.cells] for row in table.rows]))
    need = [max(max((len(w) for t in col for w in t.split()), default=1), 4) * 0.068 + 0.18 for col in cols]
    want = [min(max(len(t) for t in col), 90) for col in cols]
    spare = max(WIDTH_IN - sum(need), 0)
    extra = [max(w * 0.068 + 0.12 - n, 0) for w, n in zip(want, need)]
    total = sum(extra)
    widths = [n + (spare * e / total if total else spare / len(cols)) for n, e in zip(need, extra)]
    scale = WIDTH_IN / sum(widths)
    return [w * scale for w in widths]


def style_tables(doc):
    for table in doc.tables:
        widths = column_widths(table)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        tblpr = table._tbl.tblPr
        for old in tblpr.findall(qn("w:tblBorders")) + tblpr.findall(qn("w:tblW")):
            tblpr.remove(old)
        tblpr.append(element("w:tblW", w=int(WIDTH_IN * 1440), type="dxa"))
        borders = element("w:tblBorders")
        for edge in ("top", "left", "right", "insideV"):
            borders.append(element("w:" + edge, val="nil"))
        for edge in ("bottom", "insideH"):
            borders.append(element("w:" + edge, val="single", sz=4, space=0, color="C9CED8"))
        tblpr.append(borders)
        for grid, w in zip(table._tbl.tblGrid.findall(qn("w:gridCol")), widths):
            grid.set(qn("w:w"), str(int(w * 1440)))
        short = len(table.rows) <= 14
        for i, row in enumerate(table.rows):
            trpr = row._tr.get_or_add_trPr()
            trpr.append(element("w:cantSplit"))
            header = trpr.find(qn("w:tblHeader")) is not None
            for cell, w in zip(row.cells, widths):
                cell.width = Inches(w)
                tcpr = cell._tc.get_or_add_tcPr()
                if header:
                    tcpr.append(element("w:shd", val="clear", color="auto", fill="1F3864"))
                for p in cell.paragraphs:
                    f = p.paragraph_format
                    f.space_before = f.space_after = Pt(1)
                    f.keep_with_next = short and i < len(table.rows) - 1
                    for r in p.runs:
                        r.font.size = Pt(8.5)
                        if header:
                            r.font.bold = True
                            r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)


def finish_text(doc):
    """Monospace inline code, and some air between a table and the text below it."""
    try:
        code = doc.styles["Verbatim Char"]
        code.font.name, code.font.size = "Courier New", Pt(9)
    except KeyError:
        pass
    for table in doc.tables:
        nxt = table._tbl.getnext()
        if nxt is not None and nxt.tag == qn("w:p"):
            for p in doc.paragraphs:
                if p._p is nxt and p.style.name != "TableCaption2" and not p.style.name.startswith("Heading"):
                    p.paragraph_format.space_before = Pt(7)


def highlight_todos(doc):
    """Highlight every [TODO ...] marker, even when it spans several runs."""
    paragraphs = list(doc.paragraphs)
    for p in paragraphs:
        spans = [m.span() for m in re.finditer(r"\[TODO[^\]]*\]", p.text)]
        if not spans:
            continue
        pos = 0
        for r in p.runs:
            end = pos + len(r.text)
            if any(pos < b and end > a for a, b in spans):
                r.font.highlight_color = WD_COLOR_INDEX.YELLOW
                r.font.bold = True
            pos = end


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    subprocess.run(["pandoc", "-f", "markdown+pipe_tables+implicit_figures-smart", "-t", "docx", "-o", OUT],
                   input=to_markdown(), text=True, check=True, cwd=SRC)
    doc = Document(OUT)
    set_styles(doc)
    set_page(doc)
    style_tables(doc)
    finish_text(doc)
    highlight_todos(doc)
    doc.core_properties.title = "Project A4 report"
    doc.save(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
