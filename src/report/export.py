# -*- coding: utf-8 -*-
"""
报告导出：Markdown -> docx（python-docx）与 pdf（reportlab）。

只解析本平台自产报告用到的 Markdown 子集：标题、段落、无序列表、表格、图片，
不做通用 Markdown 引擎；遇到不认识的块按纯文本段落落地，不静默丢弃。
图片路径由网页与导出共用，Word/PDF 直接嵌入同一张 PNG。
PDF 中文字体取自 settings.yaml::report.pdf_font，缺字体直接报错，不做替代。
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote
from xml.sax.saxutils import escape

from src.paths import CHART_DIR, ROOT
from src.report import builder

_TABLE_SEP = re.compile(r"^\|[\s:|-]+\|$")
_IMAGE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")


def _image_path(src: str) -> Path:
    """只取 /charts/ 下的报告图片，缺文件直接报错。"""
    path = CHART_DIR / Path(unquote(src)).name
    if not path.is_file():
        raise RuntimeError(f"报告图片不存在: {src}")
    return path


def parse_md(md: str) -> list[tuple[str, object]]:
    """切成块：('h1'|'h2'|'h3', text) / ('p', text) / ('ul', [items]) / ('table', rows) / ('img', (alt, src))。"""
    blocks: list[tuple[str, object]] = []
    para: list[str] = []
    bullets: list[str] = []
    table: list[list[str]] = []

    def flush_para() -> None:
        if para:
            blocks.append(("p", " ".join(para).strip()))
            para.clear()

    def flush_bullets() -> None:
        if bullets:
            blocks.append(("ul", list(bullets)))
            bullets.clear()

    def flush_table() -> None:
        if table:
            blocks.append(("table", [list(r) for r in table]))
            table.clear()

    for raw in md.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush_para()
            flush_bullets()
            flush_table()
            continue
        if line.startswith("|"):
            flush_para()
            flush_bullets()
            if _TABLE_SEP.match(line.replace(" ", "")):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            table.append(cells)
            continue
        flush_table()
        image = _IMAGE.match(line)
        if image:
            flush_para()
            flush_bullets()
            blocks.append(("img", (image.group(1), image.group(2))))
            continue
        if line.startswith("- "):
            flush_para()
            bullets.append(line[2:].strip())
            continue
        flush_bullets()
        if line.startswith("### "):
            flush_para()
            blocks.append(("h3", line[4:].strip()))
        elif line.startswith("## "):
            flush_para()
            blocks.append(("h2", line[3:].strip()))
        elif line.startswith("# "):
            flush_para()
            blocks.append(("h1", line[2:].strip()))
        else:
            para.append(line.strip())
    flush_para()
    flush_bullets()
    flush_table()
    return blocks


def markdown_to_docx(md: str, out_path: Path) -> Path:
    """写 docx；表格用 Table Grid，标题层级映射到 Word 标题样式。"""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "微软雅黑"
    style.font.size = Pt(10.5)

    for kind, payload in parse_md(md):
        if kind == "h1":
            doc.add_heading(str(payload), level=1)
        elif kind == "h2":
            doc.add_heading(str(payload), level=2)
        elif kind == "h3":
            doc.add_heading(str(payload), level=3)
        elif kind == "p":
            doc.add_paragraph(str(payload))
        elif kind == "ul":
            for item in payload:  # type: ignore[union-attr]
                doc.add_paragraph(str(item), style="List Bullet")
        elif kind == "img":
            _, src = payload  # type: ignore[misc]
            paragraph = doc.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.add_run().add_picture(str(_image_path(str(src))), width=Inches(6.2))
        elif kind == "table":
            rows = payload  # type: ignore[assignment]
            if not rows:
                continue
            width = max(len(r) for r in rows)
            table = doc.add_table(rows=0, cols=width)
            table.style = "Table Grid"
            for r in rows:
                cells = table.add_row().cells
                for i in range(width):
                    cells[i].text = r[i] if i < len(r) else ""
            doc.add_paragraph("")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return out_path


def _pdf_font(font_path: str):
    """注册中文字体；TTC 取第 0 个子字体（微软雅黑）。"""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    path = Path(font_path)
    if not path.is_file():
        raise RuntimeError(f"PDF 中文字体不存在: {font_path}，请修改 report.pdf_font")
    name = path.stem or "CJK"
    if name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(name, str(path), subfontIndex=0))
    return name


def markdown_to_pdf(md: str, out_path: Path, font_path: str) -> Path:
    """写 pdf；表格按等宽列铺满正文宽度，超宽自动换行。"""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import (
        Image,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    font = _pdf_font(font_path)
    base = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=base["Heading1"], fontName=font, fontSize=17, leading=24, spaceAfter=8)
    h2 = ParagraphStyle("h2", parent=base["Heading2"], fontName=font, fontSize=13, leading=19, spaceBefore=8, spaceAfter=6)
    h3 = ParagraphStyle("h3", parent=base["Heading3"], fontName=font, fontSize=11.5, leading=17, spaceBefore=6, spaceAfter=4)
    body = ParagraphStyle("body", parent=base["BodyText"], fontName=font, fontSize=9.5, leading=16, spaceAfter=4)
    cell = ParagraphStyle("cell", parent=body, fontSize=8.5, leading=12, spaceAfter=0)

    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="研究报告",
    )
    avail = A4[0] - 36 * mm
    story = []

    for kind, payload in parse_md(md):
        if kind == "h1":
            story.append(Paragraph(escape(str(payload)), h1))
        elif kind == "h2":
            story.append(Paragraph(escape(str(payload)), h2))
        elif kind == "h3":
            story.append(Paragraph(escape(str(payload)), h3))
        elif kind == "p":
            story.append(Paragraph(escape(str(payload)), body))
        elif kind == "ul":
            for item in payload:  # type: ignore[union-attr]
                story.append(Paragraph("· " + escape(str(item)), body))
        elif kind == "img":
            _, src = payload  # type: ignore[misc]
            path = _image_path(str(src))
            image_w, image_h = ImageReader(str(path)).getSize()
            width = min(avail, 170 * mm)
            height = width * image_h / image_w
            if height > 95 * mm:
                height = 95 * mm
                width = height * image_w / image_h
            story.append(Image(str(path), width=width, height=height))
            story.append(Spacer(1, 6))
        elif kind == "table":
            rows = payload  # type: ignore[assignment]
            if not rows:
                continue
            width = max(len(r) for r in rows)
            data = [
                [Paragraph(escape(r[i]) if i < len(r) else "", cell) for i in range(width)]
                for r in rows
            ]
            col_width = avail / width
            table = Table(data, colWidths=[col_width] * width, repeatRows=1)
            table.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#BBBBBB")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F4F7")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(table)
            story.append(Spacer(1, 6))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.build(story)
    return out_path


def _safe_stem(report: dict) -> str:
    """导出文件名用报告标题，去掉 Windows 不允许的字符并附编号防重名。"""
    title = str(report.get("title") or "").strip()
    stem = re.sub(r'[\\/:*?"<>|\s：]+', "_", title).strip("._-")
    if not stem:
        stem = f"{report['ts_code']}_{report['report_type']}_{report['report_id']}"
    return f"{stem}_{report['report_id']}"[:100]


def export_report(settings: dict, report_id: int) -> dict:
    """按 report_id 导出 docx 与 pdf，并把路径回写 co_report。"""
    report = builder.get_report(settings, report_id)
    if not report:
        raise ValueError(f"报告 {report_id} 不存在")
    rcfg = settings.get("report") or {}
    out_dir = Path(rcfg.get("output_dir") or "outputs/reports")
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    stem = _safe_stem(report)
    docx_path = markdown_to_docx(report["content_md"], out_dir / f"{stem}.docx")
    pdf_path = markdown_to_pdf(
        report["content_md"], out_dir / f"{stem}.pdf", str(rcfg.get("pdf_font") or "")
    )
    builder.set_export_paths(
        settings, report_id,
        docx_path=str(docx_path.relative_to(ROOT)),
        pdf_path=str(pdf_path.relative_to(ROOT)),
    )
    return {
        "docx_path": str(docx_path),
        "pdf_path": str(pdf_path),
        "docx_rel": str(docx_path.relative_to(ROOT)),
        "pdf_rel": str(pdf_path.relative_to(ROOT)),
    }
