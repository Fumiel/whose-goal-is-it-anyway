# /// script
# requires-python = ">=3.11"
# dependencies = ["python-docx>=1.1"]
# ///
"""Build the formatted A4 Word version of a progress report from its Markdown source.

    uv run docs/reports/build_docx.py docs/reports/進捗報告_大場_YYYYMMDD.md

The Markdown file stays the single source of the text (progress_report_rules.md);
this script only adds the layout: cover, table of contents, header and footer,
column widths, figure and table captions, and boxes. Column widths follow the
dash counts of the Markdown table separator. Needs pandoc. LibreOffice and
pdftotext are used to fill in the page numbers of the table of contents; without
them the numbers stay blank until the field is updated in Word.
"""

# ruff: noqa: E501

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Mm, Pt, RGBColor

REPOSITORY = "https://github.com/Fumiel/whose-goal-is-it-anyway/blob/main/"
MINCHO, GOTHIC, MONO = "Yu Mincho", "Yu Gothic", "Consolas"
NAVY, GRAY = RGBColor(0x1F, 0x3A, 0x5F), RGBColor(0x59, 0x59, 0x59)
INK2 = RGBColor(0x40, 0x40, 0x40)
LINK = RGBColor(0x1F, 0x5F, 0xA8)
TEXT_WIDTH = Mm(210 - 24 - 24)
# A block quote that starts with one of these bold labels becomes a colored callout,
# and a table cell that starts with one of these marks is tinted: (edge or none, fill).
CALLOUTS = {"要点": ("1BAF7A", "E6F6EF"), "注意": ("EB6834", "FDEEE6")}
STATUS = {"✓": "E6F6EF", "▲": "FDF4DC", "✕": "FDEEE6"}


def element(tag: str, **attributes: str):
    node = OxmlElement(tag)
    for key, value in attributes.items():
        node.set(qn("w:" + key), value)
    return node


def set_fonts(rpr, font: str, ascii_font: str | None = None) -> None:
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = element("w:rFonts")
        rpr.insert(0, fonts)
    for key in list(fonts.attrib):
        del fonts.attrib[key]
    for key in ("ascii", "hAnsi", "cs"):
        fonts.set(qn("w:" + key), ascii_font or font)
    fonts.set(qn("w:eastAsia"), font)
    fonts.set(qn("w:hint"), "eastAsia")


class Report:
    def __init__(self, source: Path, pages: dict[str, int] | None = None) -> None:
        self.source = source
        self.root = next(p for p in source.resolve().parents if (p / "pyproject.toml").exists())
        self.pages = pages or {}
        self.headings: list[tuple[int, str, str]] = []
        self.links = 0
        self.doc = Document()
        self.styles()
        self.page()

    # ------------------------------------------------------------ layout
    def styles(self) -> None:
        def style(name, font, size, before, after, line, bold=False, color=None, base=None):
            s = (
                self.doc.styles[name]
                if name in [x.name for x in self.doc.styles]
                else self.doc.styles.add_style(name, 1)
            )
            if base:
                s.base_style = self.doc.styles[base]
            set_fonts(s.element.get_or_add_rPr(), font)
            s.font.size, s.font.bold, s.font.italic = Pt(size), bold, False
            if color is not None:
                s.font.color.rgb = color
            f = s.paragraph_format
            # A fixed pitch keeps Word and LibreOffice on the same page breaks: the natural
            # line height of the Yu fonts is large and is treated differently by each.
            f.space_before, f.space_after, f.line_spacing = Pt(before), Pt(after), Pt(line)
            return s

        normal = style("Normal", MINCHO, 10.5, 0, 7, 18)
        normal.paragraph_format.widow_control = True
        h1 = style("Heading 1", GOTHIC, 16, 24, 10, 22, bold=True, color=NAVY)
        borders = element("w:pBdr")
        borders.append(element("w:bottom", val="single", sz="8", space="4", color="1F3A5F"))
        h1.element.get_or_add_pPr().append(borders)
        style("Heading 2", GOTHIC, 12.5, 16, 6, 19, bold=True, color=NAVY)
        style("Report Label", GOTHIC, 10.5, 8, 2, 18, bold=True, color=NAVY, base="Normal")
        style("Caption", GOTHIC, 9, 2, 12, 14, color=INK2)
        style("Table Caption", GOTHIC, 9.5, 10, 4, 15, bold=True, base="Normal")
        style("Table Text", GOTHIC, 9, 0, 0, 14, base="Normal")
        style("Box Text", GOTHIC, 10, 0, 4, 17, base="Normal")
        style("Cover Title", GOTHIC, 26, 70, 10, 36, bold=True, color=NAVY, base="Normal")
        style("Cover Theme", GOTHIC, 13, 0, 26, 21, base="Normal")
        style("Contents Title", GOTHIC, 16, 0, 12, 22, bold=True, color=NAVY, base="Normal")
        for level, size, before in ((1, 10.5, 7), (2, 9.5, 0)):
            s = style(f"toc {level}", GOTHIC, size, before, 2, 16, bold=level == 1, base="Normal")
            s.paragraph_format.left_indent = Mm(0 if level == 1 else 6)
            s.paragraph_format.tab_stops.add_tab_stop(
                TEXT_WIDTH, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS
            )
        for name in ("Heading 1", "Heading 2", "Report Label", "Table Caption"):
            self.doc.styles[name].paragraph_format.keep_with_next = True
        style("Report Spacer", GOTHIC, 4, 0, 0, 8, base="Normal")
        self.doc.styles["Caption"].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT

    def page(self) -> None:
        section = self.doc.sections[0]
        section.page_width, section.page_height = Mm(210), Mm(297)
        section.left_margin = section.right_margin = Mm(24)
        section.top_margin, section.bottom_margin = Mm(25), Mm(22)
        section.header_distance, section.footer_distance = Mm(12), Mm(11)
        section.different_first_page_header_footer = True
        grid = section._sectPr.find(qn("w:docGrid"))
        if grid is not None:
            section._sectPr.remove(grid)

    def header_footer(self, left: str, right: str) -> None:
        section = self.doc.sections[0]
        p = section.header.paragraphs[0]
        p.style = "Normal"  # the built-in header style brings its own tab stops
        p.paragraph_format.tab_stops.add_tab_stop(TEXT_WIDTH, WD_TAB_ALIGNMENT.RIGHT)
        self.plain(p, f"{left}\t{right}", GOTHIC, 8.5, GRAY)
        borders = element("w:pBdr")
        borders.append(element("w:bottom", val="single", sz="4", space="4", color="BFBFBF"))
        p._p.get_or_add_pPr().append(borders)
        f = section.footer.paragraphs[0]
        f.alignment = WD_ALIGN_PARAGRAPH.CENTER
        self.field(f, "PAGE", "1")
        self.plain(f, " / ", GOTHIC, 9, GRAY)
        self.field(f, "NUMPAGES", "1")

    def plain(self, p, value: str, font=GOTHIC, size=9.0, color=None, bold=None):
        run = p.add_run(value)
        set_fonts(run._r.get_or_add_rPr(), font)
        run.font.size, run.bold = Pt(size), bold
        if color is not None:
            run.font.color.rgb = color
        return run

    def field(self, p, code: str, cached: str) -> None:
        for kind, value in (
            ("begin", None),
            (None, code),
            ("separate", None),
            ("text", cached),
            ("end", None),
        ):
            run = self.plain(p, "", GOTHIC, 9, GRAY)
            if kind in ("begin", "separate", "end"):
                run._r.append(element("w:fldChar", fldCharType=kind))
            elif kind == "text":
                run.text = value
            else:
                code_node = element("w:instrText")
                code_node.set(qn("xml:space"), "preserve")
                code_node.text = f" {value} "
                run._r.append(code_node)

    # ------------------------------------------------------------ inline content
    def target(self, url: str) -> str:
        if re.match(r"[a-z]+:", url):
            return url
        path = (self.source.parent / url).resolve().relative_to(self.root)
        return REPOSITORY + path.as_posix()

    def inline(self, p, nodes, bold=False, link=None) -> None:
        for node in nodes:
            kind, content = node["t"], node.get("c")
            if kind == "Strong":
                self.inline(p, content, True, link)
            elif kind == "Emph":
                self.inline(p, content, bold, link)
            elif kind == "Link":
                rel = p.part.relate_to(
                    self.target(content[2][0]), RELATIONSHIP_TYPE.HYPERLINK, is_external=True
                )
                holder = element("w:hyperlink")
                holder.set(qn("r:id"), rel)
                before = len(p._p)
                self.inline(p, content[1], bold, True)
                for child in list(p._p)[before:]:
                    holder.append(child)
                p._p.append(holder)
                self.links += 1
            elif kind == "LineBreak":
                p.add_run().add_break()
            elif kind in ("Space", "SoftBreak"):
                self.run(p, " ", bold, link)
            elif kind == "Code":
                run = self.run(p, content[1], bold, link)
                set_fonts(run._r.get_or_add_rPr(), GOTHIC, MONO)
            elif kind == "Str":
                self.run(p, content, bold, link)
            elif kind == "Quoted":
                self.run(p, "“", bold, link)
                self.inline(p, content[1], bold, link)
                self.run(p, "”", bold, link)
            else:
                raise ValueError(f"unsupported inline element: {kind}")

    def run(self, p, value, bold, link):
        run = p.add_run(value)
        if bold:  # Japanese typesetting convention: emphasis inside Mincho text uses Gothic
            run.bold = True
            set_fonts(run._r.get_or_add_rPr(), GOTHIC)
        if link:
            run.font.color.rgb = LINK
        return run

    # ------------------------------------------------------------ blocks
    def blocks(self, blocks) -> None:
        for i, block in enumerate(blocks):
            kind, content = block["t"], block.get("c")
            if kind == "Header":
                self.heading(content[0] - 1, stringify(content[2]))
            elif kind in ("Para", "Plain"):
                self.paragraph(content)
            elif kind == "Figure":
                self.image(content[2][0]["c"][0])
            elif kind in ("BulletList", "OrderedList"):
                self.list(block)
            elif kind == "Table":
                self.table(content)
                following = blocks[i + 1]["t"] if i + 1 < len(blocks) else None
                if following and following != "Header":
                    self.doc.add_paragraph(style="Report Spacer")
            elif kind == "BlockQuote":
                self.quote(content)
            else:
                raise ValueError(f"unsupported block element: {kind}")

    def heading(self, level: int, title: str) -> None:
        p = self.doc.add_heading(title, level)
        if (
            level == 1 and sum(entry[0] == 1 for entry in self.headings) < 2
        ):  # summary on its own page
            p.paragraph_format.page_break_before = True
        name = f"_Toc{len(self.headings) + 1:06d}"
        start = element("w:bookmarkStart", id=str(len(self.headings) + 1), name=name)
        p._p.insert(1, start)
        p._p.append(element("w:bookmarkEnd", id=str(len(self.headings) + 1)))
        self.headings.append((level, title, name))

    def paragraph(self, nodes) -> None:
        if nodes[0]["t"] == "Image":
            self.image(nodes[0])
        elif nodes[0]["t"] == "Emph" and len(nodes) == 1:
            table = stringify(nodes).startswith("表")
            p = self.doc.add_paragraph(style="Table Caption" if table else "Caption")
            self.inline(p, nodes)
        elif nodes[0]["t"] == "Strong" and len(nodes) > 1 and nodes[1]["t"] == "LineBreak":
            p = self.doc.add_paragraph(style="Report Label")
            self.plain(p, stringify(nodes[0]["c"]), GOTHIC, 10.5, NAVY, True)
            rest = nodes[2:]
            if rest:
                self.inline(self.doc.add_paragraph(), rest)
        elif nodes[0]["t"] == "Strong" and len(nodes) == 1:
            p = self.doc.add_paragraph(style="Report Label")
            self.plain(p, stringify(nodes), GOTHIC, 10.5, NAVY, True)
        else:
            self.inline(self.doc.add_paragraph(), nodes)

    def image(self, node) -> None:
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(8), Pt(2)
        p.paragraph_format.line_spacing = 1.0
        shape = p.add_run().add_picture(str(self.source.parent / node["c"][2][0]))
        width = min(TEXT_WIDTH - Mm(3), shape.width)
        shape.height = Emu(int(shape.height * width / shape.width))
        shape.width = Emu(int(width))
        shape._inline.docPr.set("descr", stringify(node["c"][1]))

    def list(self, block, depth: int = 0) -> None:
        ordered = block["t"] == "OrderedList"
        items = block["c"][1] if ordered else block["c"]
        number = self.new_number(0 if ordered else None)
        for item in items:
            for i, child in enumerate(item):
                if child["t"] in ("BulletList", "OrderedList"):
                    self.list(child, depth + 1)
                    continue
                p = self.doc.add_paragraph(style="Normal")
                f = p.paragraph_format
                f.left_indent, f.first_line_indent = Mm(6 + 6 * depth), Mm(-6 if i == 0 else 0)
                f.space_after = Pt(4)
                if i == 0:
                    ppr = p._p.get_or_add_pPr()
                    num = element("w:numPr")
                    num.append(element("w:ilvl", val="0"))
                    num.append(element("w:numId", val=str(number)))
                    ppr.append(num)
                self.inline(p, child["c"])

    def new_number(self, ordered: int | None) -> int:
        """A fresh list definition, so that every numbered list starts at 1."""
        numbering = self.doc.part.numbering_part.element
        abstract_id = 900 + len(numbering)
        abstract = element("w:abstractNum", abstractNumId=str(abstract_id))
        abstract.append(element("w:multiLevelType", val="singleLevel"))
        level = element("w:lvl", ilvl="0")
        level.append(element("w:start", val="1"))
        level.append(element("w:numFmt", val="bullet" if ordered is None else "decimal"))
        level.append(element("w:lvlText", val="•" if ordered is None else "%1."))
        level.append(element("w:lvlJc", val="left"))
        rpr = element("w:rPr")
        set_fonts(rpr, GOTHIC)
        if ordered is not None:
            rpr.append(element("w:b"))
        rpr.append(element("w:color", val="1F3A5F"))
        level.append(rpr)
        abstract.append(level)
        first = numbering.find(qn("w:num"))
        if first is None:
            numbering.append(abstract)
        else:
            first.addprevious(abstract)
        num = element("w:num", numId=str(abstract_id))
        num.append(element("w:abstractNumId", val=str(abstract_id)))
        numbering.append(num)
        return abstract_id

    def grid(self, rows: int, widths: list[int]):
        table = self.doc.add_table(rows=rows, cols=len(widths))
        table.alignment, table.autofit = WD_TABLE_ALIGNMENT.CENTER, False
        properties = table._tbl.tblPr
        margins = element("w:tblCellMar")
        for side, width in (("top", 50), ("left", 90), ("bottom", 50), ("right", 90)):
            margins.append(element("w:" + side, w=str(width), type="dxa"))
        properties.append(margins)
        for column, width in zip(table.columns, widths, strict=True):
            column.width = Emu(width)
        for row in table.rows:
            row._tr.get_or_add_trPr().append(element("w:cantSplit"))
            for cell, width in zip(row.cells, widths, strict=True):
                cell.width = Emu(width)
        return table

    def borders(self, table, **sides: tuple[int, str]) -> None:
        node = element("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            if side in sides:
                size, color = sides[side]
                node.append(
                    element("w:" + side, val="single", sz=str(size), space="0", color=color)
                )
            else:
                node.append(element("w:" + side, val="nil"))
        table._tbl.tblPr.append(node)

    def shade(self, cell, color: str) -> None:
        cell._tc.get_or_add_tcPr().append(element("w:shd", val="clear", color="auto", fill=color))

    def table(self, content) -> None:
        specs, head, bodies = content[2], content[3], content[4]
        rows = head[1] + [row for body in bodies for row in body[3]]
        shares = [s[1].get("c", 1.0) for s in specs]
        widths = [int(TEXT_WIDTH * s / sum(shares)) for s in shares]
        table = self.grid(len(rows), widths)
        self.borders(table, top=(10, "1F3A5F"), bottom=(10, "1F3A5F"), insideH=(4, "C9CED6"))
        for r, row in enumerate(rows):
            for cell, source in zip(table.rows[r].cells, row[1], strict=True):
                cell.vertical_alignment = 1 if r == 0 else 0
                p = cell.paragraphs[0]
                p.style = "Table Text"
                for block in source[4]:
                    self.inline(p, block["c"], bold=r == 0)
                if r < len(rows) - 1 and (r == 0 or len(rows) <= 6):
                    p.paragraph_format.keep_with_next = True
                if r == 0:
                    self.shade(cell, "E4EAF2")
                elif p.text[:1] in STATUS:
                    self.shade(cell, STATUS[p.text[0]])
        table.rows[0]._tr.get_or_add_trPr().append(element("w:tblHeader"))

    def quote(self, blocks) -> None:
        table = self.grid(1, [int(TEXT_WIDTH)])
        lead = blocks[0]["c"][0] if blocks[0]["t"] in ("Para", "Plain") else {"t": ""}
        label = stringify(lead).rstrip("：") if lead["t"] == "Strong" else ""
        edge, fill = CALLOUTS.get(label.split("：")[0], ("1F3A5F", "F1F4F8"))
        self.borders(table, left=(36, edge))
        cell = table.rows[0].cells[0]
        self.shade(cell, fill)
        first = True
        for block in blocks:
            entries = (
                [(None, block["c"])]
                if block["t"] in ("Para", "Plain")
                else [("•", i[0]["c"]) for i in block["c"]]
            )
            for mark, nodes in entries:
                p = cell.paragraphs[0] if first else cell.add_paragraph()
                first = False
                p.style = "Box Text"
                if mark:
                    p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = (
                        Mm(5),
                        Mm(-5),
                    )
                    self.plain(p, mark + "\t", GOTHIC, 10, NAVY)
                    p.paragraph_format.tab_stops.add_tab_stop(Mm(5))
                self.inline(p, nodes)
        self.doc.add_paragraph(style="Report Spacer")

    # ------------------------------------------------------------ front matter
    def cover(self, title: str, nodes, note) -> dict[str, str]:
        entries, current = [], []
        for node in [*nodes, {"t": "LineBreak"}]:
            if node["t"] in ("LineBreak",):
                if current:
                    entries.append((stringify(current[0]["c"]).rstrip("："), current[1:]))
                current = []
            elif node["t"] != "SoftBreak":
                current.append(node)
        meta = {name: stringify(value).strip() for name, value in entries}
        self.doc.add_paragraph(title, style="Cover Title")
        self.plain(self.doc.add_paragraph(style="Cover Theme"), meta[entries[0][0]], GOTHIC, 13)
        table = self.grid(len(entries) - 1, [int(TEXT_WIDTH * 0.27), int(TEXT_WIDTH * 0.73)])
        self.borders(table, top=(10, "1F3A5F"), bottom=(10, "1F3A5F"), insideH=(4, "C9CED6"))
        for row, (name, value) in zip(table.rows, entries[1:], strict=True):
            for cell in row.cells:
                cell.paragraphs[0].style = "Table Text"
                cell.paragraphs[0].paragraph_format.space_before = Pt(2)
                cell.paragraphs[0].paragraph_format.space_after = Pt(2)
            self.plain(row.cells[0].paragraphs[0], name, GOTHIC, 9, NAVY, True)
            while value and value[0]["t"] == "Space":
                value = value[1:]
            self.inline(row.cells[1].paragraphs[0], value)
        self.doc.add_paragraph(style="Report Spacer").paragraph_format.space_after = Pt(14)
        self.quote(note)
        return meta

    def contents(self) -> None:
        """Insert the table of contents after the cover, as an updatable Word field."""
        anchor = next(p for p in self.doc.paragraphs if p.style.name == "Heading 1")
        title = anchor.insert_paragraph_before("目次", style="Contents Title")
        title.paragraph_format.page_break_before = True
        begin = [
            element("w:fldChar", fldCharType="begin"),
            element("w:instrText"),
            element("w:fldChar", fldCharType="separate"),
        ]
        begin[1].set(qn("xml:space"), "preserve")
        begin[1].text = ' TOC \\o "1-2" \\h \\z \\u '
        for i, (level, name, bookmark) in enumerate(self.headings):
            p = anchor.insert_paragraph_before("", style=f"toc {level}")
            if i == 0:
                for node in begin:
                    p.add_run()._r.append(node)
            holder = element("w:hyperlink", anchor=bookmark)
            run = p.add_run(f"{name}\t{self.pages.get(name, '')}")
            holder.append(run._r)
            p._p.append(holder)
            if i == len(self.headings) - 1:
                p.add_run()._r.append(element("w:fldChar", fldCharType="end"))

    def build(self, output: Path) -> None:
        ast = json.loads(
            subprocess.run(
                [
                    "pandoc",
                    "-f",
                    "markdown-smart-implicit_figures",
                    "-t",
                    "json",
                    "--columns=10",
                    str(self.source),
                ],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
        )["blocks"]
        title = stringify(ast[0]["c"][2])
        meta = self.cover(title, ast[1]["c"], ast[2]["c"])
        self.header_footer(title, f"{meta['報告者']}　{meta['報告日']}")
        self.blocks(ast[3:])
        self.contents()
        properties = self.doc.core_properties
        properties.title, properties.author = f"{title} {meta['報告日']}", meta["報告者"]
        properties.language = "ja-JP"
        language = self.doc.styles.element.find(".//" + qn("w:lang"))
        if language is not None:
            language.set(qn("w:eastAsia"), "ja-JP")
        zoom = self.doc.settings.element.find(qn("w:zoom"))
        if zoom is not None:
            zoom.set(qn("w:percent"), "100")
        self.order_properties()
        self.doc.save(str(output))

    def order_properties(self) -> None:
        """Put paragraph and table properties into the order that the Word schema requires."""
        orders = {
            "w:pPr": "pStyle keepNext keepLines pageBreakBefore widowControl numPr pBdr shd tabs spacing ind jc outlineLvl rPr",
            "w:tblPr": "tblStyle tblW jc tblInd tblBorders tblLayout tblCellMar tblLook",
            "w:tcPr": "tcW shd vAlign",
        }
        section = self.doc.sections[0]
        for root in (
            self.doc.element,
            self.doc.styles.element,
            section.header._element,
            section.footer._element,
        ):
            for tag, order in orders.items():
                if root is self.doc.styles.element and tag != "w:pPr":
                    continue  # the built-in table styles are already in order
                rank = {qn("w:" + name): i for i, name in enumerate(order.split())}
                for node in root.iter(qn(tag)):
                    children = sorted(node, key=lambda c: rank.get(c.tag, len(rank) - 1.5))
                    for child in children:
                        node.append(child)


def stringify(nodes) -> str:
    if isinstance(nodes, dict):
        nodes = [nodes]
    out = []
    for node in nodes:
        kind, content = node["t"], node.get("c")
        if kind == "Str":
            out.append(content)
        elif kind in ("Space", "SoftBreak"):
            out.append(" ")
        elif kind == "Code":
            out.append(content[1])
        elif kind in ("Link", "Quoted"):
            out.append(stringify(content[1]))
        elif kind in ("Strong", "Emph"):
            out.append(stringify(content))
    return "".join(out)


def to_pdf(docx: Path, folder: Path) -> Path:
    subprocess.run(
        ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(folder), str(docx)],
        check=True,
        capture_output=True,
    )
    return folder / (docx.stem + ".pdf")


def heading_pages(pdf: Path, headings) -> dict[str, int]:
    pages = subprocess.run(
        ["pdftotext", "-layout", str(pdf), "-"], check=True, capture_output=True, text=True
    ).stdout.split("\f")
    squeezed = [[re.sub(r"\s", "", line) for line in page.splitlines()] for page in pages]
    found, start = {}, 2  # skip the cover and the contents page
    for _, title, _ in headings:
        key = re.sub(r"\s", "", title)
        for number in range(start, len(squeezed)):
            if key in squeezed[number]:
                found[title], start = number + 1, number
                break
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--pdf", type=Path, help="also copy the LibreOffice rendering here, for checking"
    )
    args = parser.parse_args()
    output = args.output or args.source.with_suffix(".docx")
    report = Report(args.source)
    report.build(output)
    if shutil.which("soffice") and shutil.which("pdftotext"):
        with tempfile.TemporaryDirectory() as folder:
            pages = heading_pages(to_pdf(output, Path(folder)), report.headings)
            missing = [title for _, title, _ in report.headings if title not in pages]
            report = Report(args.source, pages)
            report.build(output)
            pdf = to_pdf(output, Path(folder))
            if heading_pages(pdf, report.headings) != pages:
                missing.append("(page numbers moved between the two passes)")
            if args.pdf:
                shutil.copy(pdf, args.pdf)
            print(
                f"table of contents: {len(pages)}/{len(report.headings)} page numbers; problems: {missing or 'none'}"
            )
    print(f"wrote {output}")


if __name__ == "__main__":
    main()
