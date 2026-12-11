#!/usr/bin/env python3
"""report_src/REPORT.md -> report/ProjectA4_Report.pdf (pandoc to HTML, headless Google Chrome to PDF).
Run scripts/build_report.py first. Needs pandoc and Google Chrome; uses Calibri from Microsoft
Office when present (matching the Project 1 to 3 reports), otherwise Carlito or Helvetica."""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
FONTS = "/Applications/Microsoft Word.app/Contents/Resources/DFonts"
OUT = os.path.join(ROOT, "report", "ProjectA4_Report.pdf")
FOOT = "ECSE 4320/6320 Project A4: Concurrent Hash Table and Cache Coherence on an Apple M5 Max"


def font_faces():
    css = ""
    for name, weight, style in (("Calibri.ttf", 400, "normal"), ("Calibrib.ttf", 700, "normal"),
                                ("Calibrii.ttf", 400, "italic"), ("Calibriz.ttf", 700, "italic")):
        p = os.path.join(FONTS, name)
        if os.path.exists(p):
            css += (f'@font-face {{ font-family: "ReportFont"; font-weight: {weight}; font-style: {style}; '
                    f'src: url("file://{p.replace(" ", "%20")}"); }}\n')
    return css


CSS = """
@page { size: Letter; margin: 0.75in 0.8in 0.8in 0.8in;
  @bottom-left { content: "%s"; font: 8pt ReportFont, Carlito, Helvetica; color: #666; }
  @bottom-right { content: "Page " counter(page); font: 8pt ReportFont, Carlito, Helvetica; color: #666; } }
body { font-family: ReportFont, Calibri, Carlito, Helvetica, sans-serif; font-size: 10.2pt; line-height: 1.27; color: #111; margin: 0; }
.title { text-align: center; color: #1f3864; font-size: 20pt; font-weight: 700; line-height: 1.2; margin: 0 24pt 6pt 24pt; }
.subtitle { text-align: center; color: #555; font-size: 11.5pt; margin: 0 0 2pt 0; }
.date { text-align: center; color: #555; font-size: 10pt; margin: 0 0 10pt 0; }
h1 { color: #1f3864; font-size: 13.5pt; border-bottom: 1.2pt solid #1f3864; padding-bottom: 2pt; margin: 13pt 0 7pt 0; break-after: avoid; }
h2 { color: #1f3864; font-size: 11.2pt; margin: 9pt 0 4pt 0; break-after: avoid; }
p { margin: 0 0 6pt 0; orphans: 3; widows: 3; text-align: left; }
p:has(+ ul) { break-after: avoid; } p + ul { break-before: avoid; }
ul, ol { margin: 0 0 6pt 0; padding-left: 18pt; } li { margin: 0 0 2pt 0; }
code { font-family: "Courier New", Menlo, monospace; font-size: 8.8pt; }
.cap { color: #333; font-size: 8.6pt; margin: 4pt 0 3pt 0; }
.tcap { break-after: avoid; }
table { border-collapse: collapse; width: 100%%; margin: 0 0 8pt 0; font-size: 8.4pt; line-height: 1.18; }
th { background: #1f3864; color: #fff; text-align: left; padding: 3pt 5pt; vertical-align: bottom; }
td { padding: 2.5pt 5pt; border-bottom: 0.5pt solid #c9ced8; vertical-align: top; }
tr { break-inside: avoid; } thead { display: table-header-group; }
table.keep { break-inside: avoid; }
table.dense { font-size: 7.8pt; line-height: 1.08; } table.dense td { padding: 0.8pt 5pt; }
figure { margin: 4pt 0 8pt 0; break-inside: avoid; text-align: center; }
figure img { max-width: 100%%; height: auto; }
figcaption { color: #333; font-size: 8.6pt; text-align: left; margin-top: 2pt; }
.todo { background: #ffef5e; font-weight: 700; }
""" % FOOT


def main():
    src = open(os.path.join(ROOT, "report_src", "REPORT.md"), encoding="utf-8").read()
    body = subprocess.run(["pandoc", "-f", "markdown+pipe_tables+implicit_figures-smart", "-t", "html5"],
                          input=src, capture_output=True, text=True, check=True).stdout
    body = re.sub(r'src="\.\./([^"]+)"', lambda m: f'src="file://{ROOT}/{m.group(1)}"', body)
    body = re.sub(r"\[TODO[^\]]*\]", lambda m: f'<span class="todo">{m.group(0)}</span>', body)
    # column widths come from CSS auto layout; drop pandoc's fixed percentages
    body = re.sub(r"<colgroup>.*?</colgroup>", "", body, flags=re.S)
    body = re.sub(r'<table style="[^"]*">', "<table>", body)
    # short tables are not split across pages
    body = re.sub(r"<table>(.*?)</table>",
                  lambda m: ('<table class="keep dense">' if 6 < m.group(1).count("<tr") <= 14 else
                             '<table class="keep">' if m.group(1).count("<tr") <= 6 else
                             '<table class="dense">') + m.group(1) + "</table>",
                  body, flags=re.S)
    html = (f'<!doctype html><html><head><meta charset="utf-8"><title>Project A4 report</title>'
            f"<style>{font_faces()}{CSS}</style></head><body>{body}</body></html>")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        h = os.path.join(d, "report.html")
        open(h, "w", encoding="utf-8").write(html)
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                            "--allow-file-access-from-files", f"--print-to-pdf={OUT}", "file://" + h],
                           capture_output=True, text=True, timeout=240)
        if r.returncode != 0 or not os.path.exists(OUT):
            sys.exit("PDF build failed: " + r.stderr[-800:])
    print("wrote", OUT)


if __name__ == "__main__":
    main()
