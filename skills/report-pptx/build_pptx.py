"""report-pptx 렌더러 — 종목 리서치 내용(JSON)을 디자인된 PPTX로 굽는다.

설계 원칙
- 디자인은 전적으로 이 스크립트가 결정한다(KB 옐로우 #FFBC00 포인트 + 차콜/그레이/
  화이트, 맑은 고딕 단일 폰트). 호출자는 '내용'만 JSON으로 넘긴다.
- 증권사 리서치 덱 톤: 표지 차콜 밴드, 섹션 eyebrow, 러닝 푸터(페이지·면책),
  다크 헤더 무격자 표, 테두리 없는 정돈된 차트(데이터라벨·헤어라인 그리드),
  KPI 카드·주요지표 패널·모니터링 패널로 정보 밀도를 높인다.
- 슬라이드 순서 고정: 표지 → 종목 개요 → 재무 요약(표+추세차트) → 가격/추세(주가
  라인+수익률 막대+지표패널) → 뉴스·심리 → 리스크(+모니터링) → 한 줄 종합(+takeaway).
- 표·차트가 슬라이드 밖으로 잘리지 않게 영역을 제한한다.
- 한글 폰트는 맑은 고딕으로 고정(라틴/EA/기호)해 글자 깨짐을 막는다.

사용법:  python build_pptx.py <content.json> [out.pptx]
"""

from __future__ import annotations

import datetime as _dt
import json
import sys
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import (
    XL_CHART_TYPE,
    XL_LABEL_POSITION,
    XL_LEGEND_POSITION,
    XL_TICK_MARK,
)
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

# --- 디자인 토큰 --------------------------------------------------------------
KB_YELLOW = RGBColor(0xFF, 0xBC, 0x00)
INK = RGBColor(0x1C, 0x1C, 0x1E)
TEXT = RGBColor(0x26, 0x26, 0x28)
MUTED = RGBColor(0x6B, 0x6B, 0x70)
FAINT = RGBColor(0x9A, 0x9A, 0x9E)
HAIR = RGBColor(0xE3, 0xE0, 0xD9)
PANEL = RGBColor(0xF6, 0xF4, 0xEF)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
RISK_RED = RGBColor(0xB0, 0x3A, 0x2E)
GOLD_TXT = RGBColor(0xB8, 0x86, 0x00)
SERIES_PALETTE = [KB_YELLOW, INK, RGBColor(0xBD, 0xBD, 0xBD)]

FONT = "맑은 고딕"
NOGRID_STYLE = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)
MARGIN = Inches(0.7)
CONTENT_W = SLIDE_W - MARGIN * 2
BODY_TOP = Inches(1.66)
FOOTER_Y = Inches(7.06)

DEFAULT_DISCLAIMER = "투자 참고용 — 본 자료의 투자 판단과 책임은 본인에게 있습니다."
FULL_DISCLAIMER = (
    "※ 본 자료는 투자 참고용이며, 투자 판단과 책임은 본인에게 있습니다. "
    "수치는 표기된 출처·기준일에 따른 것으로 확정 예측이 아닙니다."
)


# --- 저수준 헬퍼 --------------------------------------------------------------
def _set_font(run, *, size, bold=False, color=TEXT, name=FONT, italic=False, spacing=None):
    f = run.font
    f.size = Pt(size); f.bold = bold; f.italic = italic; f.name = name
    f.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    if spacing is not None:
        rPr.set("spc", str(int(spacing * 100)))
    for tag in ("a:latin", "a:ea", "a:cs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = rPr.makeelement(qn(tag), {}); rPr.append(el)
        el.set("typeface", name)


def _textbox(slide, left, top, width, height, *, anchor=MSO_ANCHOR.TOP):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Inches(0.04)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    return tf


def _line(tf, text, *, size, bold=False, color=TEXT, first=False, space_after=4,
          bullet=False, align=None, italic=False, spacing=None):
    p = tf.paragraphs[0] if first and not tf.paragraphs[0].runs else tf.add_paragraph()
    p.space_after = Pt(space_after)
    p.line_spacing = 1.16
    if align is not None:
        p.alignment = align
    if bullet:
        r = p.add_run(); r.text = "—  "
        _set_font(r, size=size, bold=True, color=KB_YELLOW)
    r = p.add_run(); r.text = text
    _set_font(r, size=size, bold=bold, color=color, italic=italic, spacing=spacing)
    return p


def _rect(slide, left, top, width, height, color, *, shape=MSO_SHAPE.RECTANGLE,
          line_color=None, line_w=None):
    sp = slide.shapes.add_shape(shape, left, top, width, height)
    if color is None:
        sp.fill.background()
    else:
        sp.fill.solid(); sp.fill.fore_color.rgb = color
    if line_color is None:
        sp.line.fill.background()
    else:
        sp.line.color.rgb = line_color; sp.line.width = line_w or Pt(0.75)
    sp.shadow.inherit = False
    return sp


def _blank(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def _subtitle(slide, text, left, top, width):
    """패널/차트 위 작은 소제목."""
    tf = _textbox(slide, left, top, width, Inches(0.32))
    _line(tf, text, size=12, bold=True, color=INK, first=True, space_after=0)


# --- 헤더 / 푸터 / 캡션 -------------------------------------------------------
def _header(slide, title, eyebrow, idx, total):
    _rect(slide, MARGIN, Inches(0.58), Inches(0.13), Inches(0.62), KB_YELLOW)
    # eyebrow (작은 카테고리)
    etf = _textbox(slide, MARGIN + Inches(0.3), Inches(0.5), Inches(9.0), Inches(0.28))
    _line(etf, eyebrow, size=10, bold=True, color=GOLD_TXT, first=True, space_after=0,
          spacing=2)
    # 제목
    ttf = _textbox(slide, MARGIN + Inches(0.3), Inches(0.74), Inches(9.2), Inches(0.5),
                   anchor=MSO_ANCHOR.TOP)
    _line(ttf, title, size=23, bold=True, color=INK, first=True, space_after=0)
    # 우측 인덱스
    itf = _textbox(slide, SLIDE_W - Inches(2.4) - MARGIN, Inches(0.5), Inches(2.4),
                   Inches(0.74), anchor=MSO_ANCHOR.MIDDLE)
    p = itf.paragraphs[0]; p.alignment = PP_ALIGN.RIGHT
    r = p.add_run(); r.text = f"{idx:02d}"; _set_font(r, size=27, bold=True, color=KB_YELLOW)
    r = p.add_run(); r.text = f" / {total:02d}"; _set_font(r, size=13, color=FAINT)
    _rect(slide, MARGIN, Inches(1.36), CONTENT_W, Pt(1.0), HAIR)
    _rect(slide, MARGIN, Inches(1.355), Inches(1.15), Pt(2.4), KB_YELLOW)


def _footer(slide, data, idx, total):
    _rect(slide, MARGIN, FOOTER_Y, CONTENT_W, Pt(0.9), HAIR)
    ltf = _textbox(slide, MARGIN, FOOTER_Y + Inches(0.04), Inches(4.5), Inches(0.32))
    _line(ltf, f"{data['company']} ({data.get('ticker','')})", size=8.5, color=FAINT,
          first=True, space_after=0)
    ctf = _textbox(slide, MARGIN + Inches(3.5), FOOTER_Y + Inches(0.04),
                   CONTENT_W - Inches(7.0), Inches(0.32))
    _line(ctf, DEFAULT_DISCLAIMER, size=8, color=FAINT, first=True, space_after=0,
          align=PP_ALIGN.CENTER)
    rtf = _textbox(slide, SLIDE_W - MARGIN - Inches(2.0), FOOTER_Y + Inches(0.04),
                   Inches(2.0), Inches(0.32))
    _line(rtf, f"{idx} / {total}", size=8.5, color=FAINT, first=True, space_after=0,
          align=PP_ALIGN.RIGHT)


def _caption(slide, text, top, *, left=MARGIN, width=None):
    tf = _textbox(slide, left, top, width or CONTENT_W, Inches(0.3))
    _line(tf, text, size=9, color=FAINT, first=True, space_after=0, italic=True)


# --- 차트 ---------------------------------------------------------------------
_CHART_TYPES = {
    "line": XL_CHART_TYPE.LINE,
    "line_markers": XL_CHART_TYPE.LINE_MARKERS,
    "bar": XL_CHART_TYPE.COLUMN_CLUSTERED,
}


def _clean_chart_frame(ch):
    """차트 영역의 테두리·배경을 제거해 슬라이드에 자연스럽게 얹는다."""
    try:
        cs = ch._chartSpace
        sp = cs.makeelement(qn("c:spPr"), {})
        sp.append(sp.makeelement(qn("a:noFill"), {}))          # 배경 없음
        ln = sp.makeelement(qn("a:ln"), {})
        ln.append(sp.makeelement(qn("a:noFill"), {}))          # 테두리 없음
        sp.append(ln)
        chart_el = cs.find(qn("c:chart"))
        chart_el.addnext(sp)
    except Exception:
        pass


def _style_chart(ch, kind, *, labels=True):
    ch.font.name = FONT; ch.font.size = Pt(9); ch.font.color.rgb = MUTED
    ch.has_title = False
    nser = len(ch.series)
    if nser > 1:
        ch.has_legend = True
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
        ch.legend.font.size = Pt(9); ch.legend.font.color.rgb = MUTED
    else:
        ch.has_legend = False
    try:
        va = ch.value_axis
        va.has_major_gridlines = True
        va.major_gridlines.format.line.color.rgb = HAIR
        va.major_gridlines.format.line.width = Pt(0.5)
        va.format.line.fill.background()
        va.tick_labels.font.size = Pt(9); va.tick_labels.font.color.rgb = FAINT
        va.major_tick_mark = XL_TICK_MARK.NONE
    except Exception:
        pass
    try:
        ca = ch.category_axis
        ca.format.line.color.rgb = RGBColor(0xC9, 0xC6, 0xBF)
        ca.tick_labels.font.size = Pt(9.5); ca.tick_labels.font.color.rgb = TEXT
        ca.major_tick_mark = XL_TICK_MARK.NONE
    except Exception:
        pass
    try:
        plot = ch.plots[0]
        if kind == "bar":
            plot.gap_width = 60
        # 시리즈 색
        for si, ser in enumerate(plot.series):
            col = SERIES_PALETTE[si % len(SERIES_PALETTE)]
            if kind == "bar":
                if nser == 1:
                    vals = list(ser.values)
                    for i, ptn in enumerate(ser.points):
                        ptn.format.fill.solid()
                        ptn.format.fill.fore_color.rgb = (
                            KB_YELLOW if (vals[i] or 0) >= 0 else RGBColor(0xC4, 0xC4, 0xC4))
                else:
                    ser.format.fill.solid(); ser.format.fill.fore_color.rgb = col
            else:
                ser.format.line.color.rgb = col
                ser.format.line.width = Pt(2.4 if si == 0 else 1.6)
        # 데이터라벨(점이 적을 때만)
        npts = len(ch.plots[0].categories)
        if labels and nser * npts <= 8:
            plot.has_data_labels = True
            dl = plot.data_labels
            dl.number_format = "0.0"; dl.number_format_is_linked = False
            dl.font.size = Pt(9); dl.font.bold = True; dl.font.color.rgb = INK
            dl.font.name = FONT
            dl.position = (XL_LABEL_POSITION.OUTSIDE_END if kind == "bar"
                           else XL_LABEL_POSITION.ABOVE)
    except Exception:
        pass


def _add_chart(slide, spec, x, y, w, h, *, default_kind="bar", labels=True):
    cd = CategoryChartData()
    cd.categories = spec.get("categories", [])
    for s in spec.get("series", []):
        cd.add_series(s.get("name", ""), s.get("values", []))
    kind = spec.get("kind", default_kind)
    ctype = _CHART_TYPES.get(kind, XL_CHART_TYPE.COLUMN_CLUSTERED)
    gf = slide.shapes.add_chart(ctype, x, y, w, h, cd)
    _style_chart(gf.chart, "line" if kind.startswith("line") else "bar", labels=labels)
    _clean_chart_frame(gf.chart)
    return gf.chart


# --- 주요지표 패널 ------------------------------------------------------------
def _stats_panel(slide, title, items, x, y, w, h):
    _rect(slide, x, y, w, h, PANEL, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    _rect(slide, x, y, Inches(0.08), h, KB_YELLOW)
    ttf = _textbox(slide, x + Inches(0.25), y + Inches(0.1), w - Inches(0.4), Inches(0.32))
    _line(ttf, title, size=11.5, bold=True, color=INK, first=True, space_after=0, spacing=0.5)
    items = items[:6]
    n = max(1, len(items))
    rows_top = y + Inches(0.52)
    row_h = Emu(int((h - Inches(0.62)) / n))
    for i, it in enumerate(items):
        ry = Emu(int(rows_top + i * row_h))
        if i:
            _rect(slide, x + Inches(0.2), ry, w - Inches(0.4), Pt(0.7), HAIR)
        ltf = _textbox(slide, x + Inches(0.25), ry, w - Inches(0.4), row_h,
                       anchor=MSO_ANCHOR.MIDDLE)
        _line(ltf, it.get("label", ""), size=10.5, color=MUTED, first=True, space_after=0)
        rtf = _textbox(slide, x + Inches(0.25), ry, w - Inches(0.5), row_h,
                       anchor=MSO_ANCHOR.MIDDLE)
        _line(rtf, it.get("value", ""), size=11.5, bold=True, color=INK, first=True,
              space_after=0, align=PP_ALIGN.RIGHT)


# --- 1) 표지 ------------------------------------------------------------------
def _cover(prs, data):
    slide = _blank(prs)
    # 학습용 라벨 (§6 가드레일 — 리포트 첫머리)
    label = data.get("study_label", "무료 공개 데이터 기반 학습용")
    pill = _rect(slide, MARGIN, Inches(0.62), Inches(3.0), Inches(0.4), None,
                 shape=MSO_SHAPE.ROUNDED_RECTANGLE, line_color=KB_YELLOW, line_w=Pt(1.2))
    p = pill.text_frame.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
    r = p.add_run(); r.text = label; _set_font(r, size=10, bold=True, color=GOLD_TXT, spacing=0.5)
    _rect(slide, MARGIN, Inches(1.55), Inches(0.34), Inches(0.11), KB_YELLOW)
    ktf = _textbox(slide, MARGIN + Inches(0.5), Inches(1.42), Inches(10), Inches(0.4),
                   anchor=MSO_ANCHOR.MIDDLE)
    _line(ktf, "EQUITY RESEARCH   |   종목 리서치 리포트", size=13, bold=True,
          color=MUTED, first=True, space_after=0, spacing=1.5)
    ntf = _textbox(slide, MARGIN, Inches(2.2), CONTENT_W, Inches(1.3))
    _line(ntf, data["company"], size=50, bold=True, color=INK, first=True, space_after=2)
    if data.get("ticker"):
        stf = _textbox(slide, MARGIN, Inches(3.45), CONTENT_W, Inches(0.5))
        _line(stf, f"{data['ticker']}  ·  KOSPI", size=18, color=MUTED, first=True,
              space_after=0)
    _rect(slide, MARGIN, Inches(4.2), Inches(2.2), Inches(0.06), KB_YELLOW)
    date = data.get("date") or _dt.date.today().isoformat()
    meta = data.get("cover_meta", "성장주 관점  ·  연결 기준")
    mtf = _textbox(slide, MARGIN, Inches(4.45), CONTENT_W, Inches(0.5))
    _line(mtf, f"작성일 {date}      {meta}", size=14, color=MUTED, first=True, space_after=0)
    # 표지 KPI 미리보기(있으면)
    metrics = (data.get("metrics") or {}).get("items", [])[:4]
    if metrics:
        _cover_metrics(slide, metrics, Inches(5.25))
    _rect(slide, Emu(0), Inches(6.62), SLIDE_W, Inches(0.88), INK)
    dtf = _textbox(slide, MARGIN, Inches(6.62), Inches(9.5), Inches(0.88),
                   anchor=MSO_ANCHOR.MIDDLE)
    _line(dtf, data.get("disclaimer", FULL_DISCLAIMER), size=9,
          color=RGBColor(0xCF, 0xCF, 0xD2), first=True, space_after=0)
    btf = _textbox(slide, SLIDE_W - MARGIN - Inches(3.0), Inches(6.62), Inches(3.0),
                   Inches(0.88), anchor=MSO_ANCHOR.MIDDLE)
    p = btf.paragraphs[0]; p.alignment = PP_ALIGN.RIGHT
    r = p.add_run(); r.text = "STOCK RESEARCH"; _set_font(r, size=11, bold=True,
                                                          color=KB_YELLOW, spacing=2)


def _cover_metrics(slide, items, top):
    n = len(items); gap = Inches(0.2)
    cw = Emu(int((CONTENT_W - gap * (n - 1)) / n))
    for i, m in enumerate(items):
        x = Emu(int(MARGIN + i * (cw + gap)))
        tf = _textbox(slide, x, top, cw, Inches(1.0))
        _line(tf, m.get("label", ""), size=10.5, color=MUTED, first=True, space_after=3)
        _line(tf, m.get("value", ""), size=22, bold=True, color=INK, space_after=2)
        if m.get("note"):
            _line(tf, m["note"], size=10.5, bold=True, color=GOLD_TXT, space_after=0)
        if i:
            _rect(slide, Emu(int(x - gap / 2)), top + Inches(0.05), Pt(0.8), Inches(0.9), HAIR)


# --- KPI 카드 (개요 슬라이드) -------------------------------------------------
def _metric_cards(slide, metrics, top):
    items = metrics.get("items", [])[:4]
    if not items:
        return top
    n = len(items); gap = Inches(0.22)
    cw = Emu(int((CONTENT_W - gap * (n - 1)) / n)); ch = Inches(1.16)
    for i, m in enumerate(items):
        x = Emu(int(MARGIN + i * (cw + gap)))
        _rect(slide, x, top, cw, ch, PANEL, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
        _rect(slide, x, top, Inches(0.08), ch, KB_YELLOW)
        tf = _textbox(slide, Emu(int(x + Inches(0.22))), top + Inches(0.12),
                      Emu(int(cw - Inches(0.3))), ch - Inches(0.2))
        _line(tf, m.get("label", ""), size=10.5, color=MUTED, first=True, space_after=3)
        _line(tf, m.get("value", ""), size=23, bold=True, color=INK, space_after=2)
        if m.get("note"):
            _line(tf, m["note"], size=10.5, bold=True, color=GOLD_TXT, space_after=0)
    btm = top + ch
    if metrics.get("source"):
        _caption(slide, metrics["source"], btm + Inches(0.06)); btm += Inches(0.36)
    return btm + Inches(0.16)


# --- 불릿형 슬라이드 ----------------------------------------------------------
def _bullets_slide(prs, title, eyebrow, idx, total, data, items, *, source=None,
                   size=14.5, metrics=None):
    slide = _blank(prs)
    _header(slide, title, eyebrow, idx, total)
    top = BODY_TOP
    if metrics:
        top = _metric_cards(slide, metrics, top)
    tf = _textbox(slide, MARGIN, top, CONTENT_W, FOOTER_Y - top - Inches(0.5))
    for i, it in enumerate(items):
        _line(tf, it, size=size, color=TEXT, first=(i == 0), space_after=10, bullet=True)
    if source:
        _caption(slide, source, FOOTER_Y - Inches(0.42))
    _footer(slide, data, idx, total)


# --- 3) 재무 요약 (표 + 추세 차트) --------------------------------------------
def _strip_table_style(table):
    tblPr = table._tbl.find(qn("a:tblPr"))
    if tblPr is None:
        return
    tblPr.set("firstRow", "0"); tblPr.set("bandRow", "0")
    sid = tblPr.find(qn("a:tableStyleId"))
    if sid is None:
        sid = tblPr.makeelement(qn("a:tableStyleId"), {}); tblPr.append(sid)
    sid.text = NOGRID_STYLE


def _financials_slide(prs, data, idx, total):
    slide = _blank(prs)
    _header(slide, "재무 요약 (최근 3개년)", "FUNDAMENTALS", idx, total)
    fin = data.get("financials", {})
    cols = fin.get("columns", []); rows = list(fin.get("rows", []))
    caption = fin.get("caption", ""); chart = fin.get("chart"); note = fin.get("note")

    has_chart = bool(chart and chart.get("series"))
    table_w = Inches(6.7) if has_chart else CONTENT_W

    n = len(rows)
    if n <= 6:
        fs, rh = 12.5, Inches(0.48)
    elif n <= 9:
        fs, rh = 11.5, Inches(0.4)
    else:
        fs, rh = 11, Inches(0.35)
        if n > 13:
            rows = rows[:13] + [["…", f"외 {n-13}개 생략"] + [""] * (len(cols) - 2)]

    if cols and rows:
        nrows = len(rows) + 1
        gf = slide.shapes.add_table(nrows, len(cols), MARGIN, BODY_TOP, table_w, rh * nrows)
        table = gf.table
        _strip_table_style(table)
        first_w = int(table_w * 0.30)
        rest = int((table_w - first_w) / max(1, len(cols) - 1))
        table.columns[0].width = Emu(first_w)
        for c in range(1, len(cols)):
            table.columns[c].width = Emu(rest)
        for c, name in enumerate(cols):
            cell = table.cell(0, c)
            cell.fill.solid(); cell.fill.fore_color.rgb = INK
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = cell.margin_right = Inches(0.09)
            para = cell.text_frame.paragraphs[0]
            para.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.RIGHT
            r = para.add_run(); r.text = str(name); _set_font(r, size=fs, bold=True, color=WHITE)
        for ri, row in enumerate(rows, start=1):
            for c in range(len(cols)):
                cell = table.cell(ri, c)
                cell.fill.solid(); cell.fill.fore_color.rgb = WHITE if ri % 2 else PANEL
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.margin_left = cell.margin_right = Inches(0.09)
                para = cell.text_frame.paragraphs[0]
                para.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.RIGHT
                val = str(row[c]) if c < len(row) else ""
                r = para.add_run(); r.text = val
                _set_font(r, size=fs, bold=(c == 0), color=INK if c == 0 else TEXT)
        for ri in range(nrows):
            table.rows[ri].height = rh
        _rect(slide, MARGIN, BODY_TOP + rh, table_w, Pt(2.2), KB_YELLOW)
        cap_top = min(BODY_TOP + rh * nrows + Inches(0.08), FOOTER_Y - Inches(0.42))
    else:
        cap_top = BODY_TOP
    if caption:
        _caption(slide, caption, cap_top, left=MARGIN, width=table_w)

    if has_chart:
        cx = MARGIN + table_w + Inches(0.4)
        cw = CONTENT_W - table_w - Inches(0.4)
        _subtitle(slide, chart.get("title", "매출·이익 추세"), cx, BODY_TOP, cw)
        _add_chart(slide, chart, cx, BODY_TOP + Inches(0.38), cw, Inches(3.5),
                   default_kind="bar")
        if note:
            ntf = _textbox(slide, cx, BODY_TOP + Inches(4.05), cw, Inches(0.9))
            _line(ntf, note, size=11, color=TEXT, first=True, space_after=0, bullet=True)
    _footer(slide, data, idx, total)


# --- 4) 가격 / 추세 (주가 라인 + 수익률 막대 + 지표 패널) ---------------------
def _price_slide(prs, data, idx, total):
    slide = _blank(prs)
    _header(slide, "가격 · 추세", "PRICE & TREND", idx, total)
    pt = data.get("price_trend", {})
    price_chart = pt.get("price_chart")
    returns_chart = pt.get("returns_chart") or pt.get("chart")
    comments = pt.get("comment", []); caption = pt.get("caption", "")
    stats = pt.get("stats", [])

    left_w = Inches(7.4)
    right_x = MARGIN + left_w + Inches(0.35)
    right_w = CONTENT_W - left_w - Inches(0.35)

    # 좌: 주가 라인차트 + 코멘트
    if price_chart and price_chart.get("values"):
        _subtitle(slide, price_chart.get("title", "주가 추이"), MARGIN, BODY_TOP, left_w)
        spec = {
            "kind": "line",
            "categories": price_chart.get("categories", []),
            "series": [{"name": price_chart.get("name", "종가"),
                        "values": price_chart.get("values", [])}],
        }
        _add_chart(slide, spec, MARGIN, BODY_TOP + Inches(0.38), left_w, Inches(2.7),
                   default_kind="line", labels=False)
        cmt_top = BODY_TOP + Inches(3.3)
    elif returns_chart and returns_chart.get("series"):
        _subtitle(slide, returns_chart.get("title", "기간별 수익률"), MARGIN, BODY_TOP, left_w)
        _add_chart(slide, returns_chart, MARGIN, BODY_TOP + Inches(0.38), left_w,
                   Inches(2.7), default_kind="bar")
        returns_chart = None
        cmt_top = BODY_TOP + Inches(3.3)
    else:
        cmt_top = BODY_TOP

    ctf = _textbox(slide, MARGIN, cmt_top, left_w, FOOTER_Y - cmt_top - Inches(0.5))
    for i, c in enumerate(comments):
        _line(ctf, c, size=12, color=TEXT, first=(i == 0), space_after=9, bullet=True)

    # 우: 지표 패널 + 수익률 막대
    ry = BODY_TOP
    if stats:
        sp_h = Inches(2.5)
        _stats_panel(slide, "주요 지표", stats, right_x, ry, right_w, sp_h)
        ry = ry + sp_h + Inches(0.25)
    if returns_chart and returns_chart.get("series"):
        _subtitle(slide, returns_chart.get("title", "기간별 수익률 (%)"), right_x, ry, right_w)
        _add_chart(slide, returns_chart, right_x, ry + Inches(0.36), right_w, Inches(1.9),
                   default_kind="bar")

    if caption:
        _caption(slide, caption, FOOTER_Y - Inches(0.42))
    _footer(slide, data, idx, total)


# --- 5) 뉴스 · 심리 -----------------------------------------------------------
def _sentiment_slide(prs, data, idx, total):
    slide = _blank(prs)
    _header(slide, "뉴스 · 심리", "NEWS & SENTIMENT", idx, total)
    ns = data.get("news_sentiment", {})
    label = (ns.get("sentiment") or "중립").strip()
    color = {"긍정": KB_YELLOW, "부정": RISK_RED}.get(label, RGBColor(0x88, 0x88, 0x8C))
    txt = INK if label == "긍정" else WHITE
    chip = _rect(slide, MARGIN, BODY_TOP, Inches(2.5), Inches(0.52), color,
                 shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    p = chip.text_frame.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
    r = p.add_run(); r.text = f"시장 심리   {label}"; _set_font(r, size=13, bold=True, color=txt)
    note = ns.get("note")
    if note:
        ntf = _textbox(slide, MARGIN + Inches(2.7), BODY_TOP, CONTENT_W - Inches(2.7),
                       Inches(0.52), anchor=MSO_ANCHOR.MIDDLE)
        _line(ntf, note, size=11, color=MUTED, first=True, space_after=0, italic=True)
    tf = _textbox(slide, MARGIN, BODY_TOP + Inches(0.78), CONTENT_W,
                  FOOTER_Y - BODY_TOP - Inches(1.2))
    for i, it in enumerate(ns.get("bullets", [])):
        _line(tf, it, size=12.5, color=TEXT, first=(i == 0), space_after=9, bullet=True)
    _footer(slide, data, idx, total)


# --- 6) 리스크 (+ 모니터링 패널) ----------------------------------------------
def _risk_slide(prs, data, idx, total):
    slide = _blank(prs)
    _header(slide, "리스크", "RISK", idx, total)
    risks = data.get("risks", {})
    items = risks.get("bullets", []); monitoring = risks.get("monitoring", [])
    left_w = Inches(7.6) if monitoring else CONTENT_W
    tf = _textbox(slide, MARGIN, BODY_TOP, left_w, FOOTER_Y - BODY_TOP - Inches(0.4))
    for i, it in enumerate(items):
        p = tf.paragraphs[0] if i == 0 and not tf.paragraphs[0].runs else tf.add_paragraph()
        p.space_after = Pt(12); p.line_spacing = 1.18
        r = p.add_run(); r.text = f"{i+1:02d}  "; _set_font(r, size=14.5, bold=True, color=KB_YELLOW)
        r = p.add_run(); r.text = it; _set_font(r, size=14.5, color=TEXT)
    if monitoring:
        mx = MARGIN + left_w + Inches(0.35); mw = CONTENT_W - left_w - Inches(0.35)
        _rect(slide, mx, BODY_TOP, mw, FOOTER_Y - BODY_TOP - Inches(0.3), PANEL,
              shape=MSO_SHAPE.ROUNDED_RECTANGLE)
        _rect(slide, mx, BODY_TOP, Inches(0.08), FOOTER_Y - BODY_TOP - Inches(0.3), KB_YELLOW)
        ttf = _textbox(slide, mx + Inches(0.25), BODY_TOP + Inches(0.14), mw - Inches(0.4),
                       Inches(0.32))
        _line(ttf, "모니터링 포인트", size=12, bold=True, color=INK, first=True,
              space_after=0, spacing=0.5)
        btf = _textbox(slide, mx + Inches(0.25), BODY_TOP + Inches(0.6), mw - Inches(0.45),
                       FOOTER_Y - BODY_TOP - Inches(1.0))
        for i, it in enumerate(monitoring):
            _line(btf, it, size=11, color=TEXT, first=(i == 0), space_after=8, bullet=True)
    _footer(slide, data, idx, total)


# --- 7) 한 줄 종합 (+ takeaway) ----------------------------------------------
def _conclusion_slide(prs, data, idx, total):
    slide = _blank(prs)
    _header(slide, "한 줄 종합", "CONCLUSION", idx, total)
    conc = data.get("conclusion", {})
    lines = conc.get("lines", []); takeaways = conc.get("takeaways", [])
    sources = data.get("sources", [])

    panel_top = BODY_TOP + Inches(0.1); panel_h = Inches(1.7)
    _rect(slide, MARGIN, panel_top, CONTENT_W, panel_h, PANEL, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    _rect(slide, MARGIN, panel_top, Inches(0.12), panel_h, KB_YELLOW)
    qtf = _textbox(slide, MARGIN + Inches(0.35), panel_top, Inches(1.2), Inches(0.85))
    r = qtf.paragraphs[0].add_run(); r.text = "“"; _set_font(r, size=52, bold=True, color=KB_YELLOW)
    tf = _textbox(slide, MARGIN + Inches(0.55), panel_top + Inches(0.25),
                  CONTENT_W - Inches(1.1), panel_h - Inches(0.45), anchor=MSO_ANCHOR.MIDDLE)
    for i, ln in enumerate(lines):
        _line(tf, ln, size=16.5, color=INK, first=(i == 0), space_after=8)

    y = panel_top + panel_h + Inches(0.22)
    if takeaways:
        _subtitle(slide, "핵심 포인트", MARGIN, y, CONTENT_W)
        btf = _textbox(slide, MARGIN, y + Inches(0.34), CONTENT_W, Inches(1.3))
        for i, t in enumerate(takeaways):
            _line(btf, t, size=12.5, color=TEXT, first=(i == 0), space_after=6, bullet=True)
        y += Inches(0.34) + Inches(0.34) * max(1, len(takeaways)) + Inches(0.1)

    # 데이터 출처 · 기준일 (§6 가드레일 — 리포트 끝)
    if sources:
        src_h = Inches(1.0)
        src_top = min(y, FOOTER_Y - src_h - Inches(0.45))
        _rect(slide, MARGIN, src_top, CONTENT_W, Pt(0.9), HAIR)
        stf = _textbox(slide, MARGIN, src_top + Inches(0.06), CONTENT_W, Inches(0.3))
        _line(stf, "데이터 출처 · 기준일", size=10, bold=True, color=MUTED, first=True,
              space_after=0, spacing=0.5)
        joined = "   ·   ".join(sources)
        btf = _textbox(slide, MARGIN, src_top + Inches(0.34), CONTENT_W, src_h - Inches(0.34))
        _line(btf, joined, size=9, color=FAINT, first=True, space_after=0)

    _caption(slide, FULL_DISCLAIMER, FOOTER_Y - Inches(0.42))
    _footer(slide, data, idx, total)


# --- 빌드 진입점 --------------------------------------------------------------
def build(data: dict, out_path: Path) -> Path:
    prs = Presentation()
    prs.slide_width = SLIDE_W; prs.slide_height = SLIDE_H
    total = 7
    _cover(prs, data)
    ov = data.get("overview", {})
    _bullets_slide(prs, "종목 개요", "OVERVIEW", 2, total, data, ov.get("bullets", []),
                   source=ov.get("source"), metrics=data.get("metrics"))
    _financials_slide(prs, data, 3, total)
    _price_slide(prs, data, 4, total)
    _sentiment_slide(prs, data, 5, total)
    _risk_slide(prs, data, 6, total)
    _conclusion_slide(prs, data, 7, total)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    return out_path


def main(argv):
    if len(argv) < 2:
        print("usage: python build_pptx.py <content.json> [out.pptx]", file=sys.stderr)
        return 2
    data = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    out = Path(argv[2]) if len(argv) >= 3 else Path("reports") / f"{data.get('company','report')}.pptx"
    print(f"saved: {build(data, out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
