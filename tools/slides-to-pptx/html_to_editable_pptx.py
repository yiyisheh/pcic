#!/usr/bin/env python3
"""将 deck/src/deck.html 转换为 100% 可编辑的标准 16:9 .pptx。

原理：
1. 使用 Playwright 无头浏览器加载 deck.html（执行完所有页面脚本），
   逐页（?s=1..N）精确采集每个元素的像素几何坐标、计算样式、富文本 runs、
   原生表格结构、图片路径、箭头及伪元素。
2. 使用 python-pptx 按 1px = 6350 EMU、1px = 0.5pt 的精确比例，
   在 16:9 宽屏画布（13.333in × 7.5in）上原生重建：
   - 幻灯片背景与所有卡片/边框/分隔线/进度条/斜纹填充/时间轴节点
   - 原生可编辑文本框（保留字体、字号、加粗、颜色、字间距、行距、代码高亮）
   - 原生 PowerPoint 表格（保留列宽、行高、边框、内边距与富文本）
   - 原生带箭头连接线
   - 独立可移动/替换的高清局部原单图片
   - 演讲者备注（从讲稿 Markdown 写入）
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from lxml import etree
from playwright.sync_api import sync_playwright
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

# 16:9 宽屏，1920x1080 -> 12192000 x 6858000 EMU => 1px = 6350 EMU, 1px = 0.5pt
SLIDE_W_PX = 1920
SLIDE_H_PX = 1080
EMU_PER_PX = 6350
SLIDE_W = Emu(SLIDE_W_PX * EMU_PER_PX)
SLIDE_H = Emu(SLIDE_H_PX * EMU_PER_PX)

FONT_SANS = "Microsoft YaHei"
FONT_MONO = "Consolas"


def px_emu(px: float) -> int:
    return int(round(px * EMU_PER_PX))


def px_pt(px: float) -> float:
    return round(px * 0.5, 2)


def parse_rgb(color_str: str | None) -> tuple[int, int, int, float] | None:
    if not color_str or color_str == "transparent":
        return None
    m = re.match(
        r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([0-9.]+))?\s*\)",
        color_str.strip(),
    )
    if not m:
        return None
    r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
    a = float(m.group(4)) if m.group(4) is not None else 1.0
    if a == 0:
        return None
    return (r, g, b, a)


def to_rgb_color(color_str: str | None, default: tuple[int, int, int] = (0, 0, 0)) -> RGBColor:
    parsed = parse_rgb(color_str)
    if not parsed:
        return RGBColor(*default)
    return RGBColor(parsed[0], parsed[1], parsed[2])


def hex_rgb(color_str: str | None, default: str = "000000") -> str:
    parsed = parse_rgb(color_str)
    if not parsed:
        return default
    return f"{parsed[0]:02X}{parsed[1]:02X}{parsed[2]:02X}"


def map_font_family(font_family: str | None) -> str:
    if not font_family:
        return FONT_SANS
    low = font_family.lower()
    if "consolas" in low or "mono" in low or "menlo" in low or "courier" in low:
        return FONT_MONO
    return FONT_SANS


def parse_notes(md_path: Path) -> dict[int, tuple[str, str]]:
    """按 `## NN 标题（时长）` 切分讲稿，返回 {页码: (标题, 正文)}。"""
    notes: dict[int, tuple[str, str]] = {}
    cur: tuple[int, str] | None = None
    buf: list[str] = []
    for line in md_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^##\s+(\d+)\s+(.*)$", line)
        if m:
            if cur is not None:
                notes[cur[0]] = (cur[1], "\n".join(buf).strip())
            cur, buf = (int(m.group(1)), m.group(2).strip()), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        notes[cur[0]] = (cur[1], "\n".join(buf).strip())
    return notes


def write_notes(slide, heading: str, body: str) -> None:
    tf = slide.notes_slide.notes_text_frame
    paras = [heading] + [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    for i, text in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        if i > 0:
            p.space_before = Pt(6)
        for j, seg in enumerate(re.split(r"\*\*", " ".join(text.split("\n")))):
            if not seg:
                continue
            run = p.add_run()
            run.text = seg
            run.font.bold = (j % 2 == 1) or i == 0


# 浏览器端采集脚本：逐页提取精确几何结构
EXTRACT_JS = r"""
() => {
  const slide = document.querySelector('.slide.on') || document.querySelector('.slide');
  if (!slide) return null;
  const sRect = slide.getBoundingClientRect();
  const sCs = getComputedStyle(slide);

  const rel = (r) => ({
    x: r.left - sRect.left,
    y: r.top - sRect.top,
    w: r.width,
    h: r.height,
  });

  const isVisible = (el) => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 || r.height > 0;
  };

  const hasColor = (c) => c && c !== 'transparent' && c !== 'rgba(0, 0, 0, 0)';

  const borderInfo = (cs) => ({
    top:    { w: parseFloat(cs.borderTopWidth) || 0,    s: cs.borderTopStyle,    c: cs.borderTopColor },
    right:  { w: parseFloat(cs.borderRightWidth) || 0,  s: cs.borderRightStyle,  c: cs.borderRightColor },
    bottom: { w: parseFloat(cs.borderBottomWidth) || 0, s: cs.borderBottomStyle, c: cs.borderBottomColor },
    left:   { w: parseFloat(cs.borderLeftWidth) || 0,   s: cs.borderLeftStyle,   c: cs.borderLeftColor },
  });

  const isStandaloneBox = (el) => {
    // 拥有独立边框或背景的内联小徽章（如 .tag, .blank）
    if (el.classList.contains('tag') || el.classList.contains('blank')) return true;
    return false;
  };

  const isArrow = (el) => el.classList.contains('ar') || el.classList.contains('ard');

  // 提取元素内的富文本段落（排除子块级元素与独立徽章/箭头）
  const extractRunsFromNode = (node, runs, inPre, skipElSet, isRoot = false) => {
    if (node.nodeType === Node.TEXT_NODE) {
      let txt = node.nodeValue || '';
      if (!inPre) {
        txt = txt.replace(/\s+/g, ' ');
      }
      if (!txt) return;
      const pEl = node.parentElement;
      const cs = getComputedStyle(pEl);
      const hlEl = pEl.closest('.hl');
      runs.push({
        text: txt,
        fontFamily: cs.fontFamily,
        fontSize: parseFloat(cs.fontSize) || 24,
        fontWeight: parseInt(cs.fontWeight, 10) || 400,
        color: cs.color,
        letterSpacing: cs.letterSpacing === 'normal' ? 0 : (parseFloat(cs.letterSpacing) || 0),
        highlight: hlEl ? getComputedStyle(hlEl).backgroundColor : null,
      });
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    if (!isRoot && skipElSet && skipElSet.has(node)) return;
    if (node.tagName === 'BR') {
      runs.push({ br: true });
      return;
    }
    if (!isRoot && isArrow(node)) {
      // 内联箭头用适当空格占位，实际箭头由原生连接线绘制在精确坐标上
      runs.push({ text: '     ', fontFamily: 'Microsoft YaHei', fontSize: 22, fontWeight: 400, color: 'rgb(0,0,0)', letterSpacing: 0, highlight: null });
      return;
    }
    if (!isRoot && isStandaloneBox(node)) {
      return;
    }
    const cs = getComputedStyle(node);
    const childIsPre = inPre || node.tagName === 'PRE' || cs.whiteSpace === 'pre';
    for (const ch of node.childNodes) {
      extractRunsFromNode(ch, runs, childIsPre, skipElSet, false);
    }
  };

  // 判断某元素是否是“叶子文本容器”：不包含其他非内联子元素（除 br / 内联 span/b/em/small 等）
  const isInlineTag = (el) => {
    const cs = getComputedStyle(el);
    if (isStandaloneBox(el) || isArrow(el)) return false;
    if (el.tagName === 'BR') return true;
    return cs.display === 'inline';
  };

  const hasDirectText = (el) => {
    for (const ch of el.childNodes) {
      if (ch.nodeType === Node.TEXT_NODE && (ch.nodeValue || '').trim() !== '') return true;
    }
    return false;
  };

  const shapes = [];
  const lines = [];
  const arrows = [];
  const images = [];
  const tables = [];
  const textboxes = [];

  // 记录已经被 table 内部消费的元素，避免重复提取
  const insideTable = new Set();

  // 1. 先提取所有 <table>
  for (const tbl of slide.querySelectorAll('table')) {
    if (!isVisible(tbl)) continue;
    tbl.querySelectorAll('*').forEach((n) => insideTable.add(n));
    insideTable.add(tbl);

    const tRect = rel(tbl.getBoundingClientRect());
    const rows = [];
    const trs = [...tbl.querySelectorAll('tr')];
    for (const tr of trs) {
      const trRect = rel(tr.getBoundingClientRect());
      const cells = [];
      for (const cell of tr.children) {
        if (cell.tagName !== 'TD' && cell.tagName !== 'TH') continue;
        const cRect = rel(cell.getBoundingClientRect());
        const cs = getComputedStyle(cell);
        // 检查单元格里是否有 .tag（如果有，单独作为浮动徽章绘制，单元格内不重复输出文字）
        const tagEls = [...cell.querySelectorAll('.tag')];
        const skipSet = new Set(tagEls);
        for (const tg of tagEls) {
          const tgRect = rel(tg.getBoundingClientRect());
          const tgCs = getComputedStyle(tg);
          const tgRuns = [];
          extractRunsFromNode(tg, tgRuns, false, new Set(), true);
          // 徽章框 + 文字
          textboxes.push({
            rect: tgRect,
            bg: hasColor(tgCs.backgroundColor) ? tgCs.backgroundColor : null,
            borders: borderInfo(tgCs),
            radius: parseFloat(tgCs.borderTopLeftRadius) || 0,
            padding: {
              t: parseFloat(tgCs.paddingTop) || 0,
              r: parseFloat(tgCs.paddingRight) || 0,
              b: parseFloat(tgCs.paddingBottom) || 0,
              l: parseFloat(tgCs.paddingLeft) || 0,
            },
            textAlign: 'center',
            vAlign: 'middle',
            lineHeight: parseFloat(tgCs.lineHeight) || (parseFloat(tgCs.fontSize) * 1.35),
            fontSize: parseFloat(tgCs.fontSize) || 22,
            nowrap: true,
            isTag: true,
            runs: tgRuns,
          });
        }
        const runs = [];
        extractRunsFromNode(cell, runs, false, skipSet);
        cells.push({
          tag: cell.tagName,
          rect: cRect,
          borders: borderInfo(cs),
          padding: {
            t: parseFloat(cs.paddingTop) || 0,
            r: parseFloat(cs.paddingRight) || 0,
            b: parseFloat(cs.paddingBottom) || 0,
            l: parseFloat(cs.paddingLeft) || 0,
          },
          textAlign: cs.textAlign,
          vAlign: cs.verticalAlign,
          lineHeight: parseFloat(cs.lineHeight) || (parseFloat(cs.fontSize) * 1.4),
          fontSize: parseFloat(cs.fontSize) || 24,
          runs,
        });
      }
      rows.push({ height: trRect.h, cells });
    }
    tables.push({ rect: tRect, rows });
  }

  // 2. 遍历其余 DOM 元素（按文档顺序）
  const walk = (el) => {
    if (!isVisible(el)) return;
    if (insideTable.has(el)) return;

    const r = rel(el.getBoundingClientRect());
    const cs = getComputedStyle(el);
    const b = borderInfo(cs);

    // 图片
    if (el.tagName === 'IMG') {
      images.push({
        rect: r,
        src: el.src,
        borders: b,
      });
      return;
    }

    // 箭头 .ar / .ard
    if (el.classList.contains('ar')) {
      arrows.push({
        dir: 'right',
        x1: r.x,
        y1: r.y + r.h / 2,
        x2: r.x + r.w + 10,
        y2: r.y + r.h / 2,
        color: cs.backgroundColor,
        width: Math.max(2, r.h),
      });
      return;
    }
    if (el.classList.contains('ard')) {
      arrows.push({
        dir: 'down',
        x1: r.x + r.w / 2,
        y1: r.y,
        x2: r.x + r.w / 2,
        y2: r.y + r.h + 10,
        color: cs.backgroundColor,
        width: Math.max(2, r.w),
      });
      return;
    }

    // 独立徽章 .tag 或 .blank
    if (isStandaloneBox(el)) {
      const runs = [];
      extractRunsFromNode(el, runs, false, new Set(), true);
      if (el.classList.contains('blank')) {
        // 下划线填空
        lines.push({
          x1: r.x, y1: r.y + r.h, x2: r.x + r.w, y2: r.y + r.h,
          w: b.bottom.w || 2, c: b.bottom.c, dashed: false,
        });
        textboxes.push({
          rect: r,
          bg: null,
          borders: null,
          radius: 0,
          padding: { t: 0, r: 0, b: 0, l: 0 },
          textAlign: cs.textAlign,
          vAlign: 'bottom',
          lineHeight: parseFloat(cs.lineHeight) || (parseFloat(cs.fontSize) * 1.4),
          fontSize: parseFloat(cs.fontSize) || 24,
          nowrap: true,
          isTag: false,
          runs,
        });
      } else {
        textboxes.push({
          rect: r,
          bg: hasColor(cs.backgroundColor) ? cs.backgroundColor : null,
          borders: b,
          radius: parseFloat(cs.borderTopLeftRadius) || 0,
          padding: {
            t: parseFloat(cs.paddingTop) || 0,
            r: parseFloat(cs.paddingRight) || 0,
            b: parseFloat(cs.paddingBottom) || 0,
            l: parseFloat(cs.paddingLeft) || 0,
          },
          textAlign: 'center',
          vAlign: 'middle',
          lineHeight: parseFloat(cs.lineHeight) || (parseFloat(cs.fontSize) * 1.35),
          fontSize: parseFloat(cs.fontSize) || 22,
          nowrap: true,
          isTag: true,
          runs,
        });
      }
      return;
    }

    // 特殊伪元素处理
    // (a) .nav li.on::after 蓝色底部指示条
    if (el.matches('.nav li.on')) {
      shapes.push({
        rect: { x: r.x, y: r.y + r.h - 2, w: r.w, h: 4 },
        bg: 'rgb(0, 122, 210)',
        borders: null,
        radius: 0,
        striped: false,
      });
    }
    // (b) #s05 .ev::after 竖线
    if (el.matches('#s05 .ev')) {
      const lx = el.classList.contains('first') ? r.x : (r.x + r.w / 2);
      lines.push({
        x1: lx, y1: r.y + 34, x2: lx, y2: r.y + 34 + 92,
        w: 2, c: 'rgb(0, 0, 0)', dashed: false,
      });
    }
    // (c) #s07 .ver .v::before 时间轴节点小方块
    if (el.matches('#s07 .ver .v')) {
      const isNow = el.classList.contains('now');
      shapes.push({
        rect: { x: r.x - 41, y: r.y + 8, w: 20, h: 20 },
        bg: isNow ? 'rgb(0, 122, 210)' : 'rgb(250, 247, 240)',
        borders: {
          top:    { w: 3, s: 'solid', c: 'rgb(0, 122, 210)' },
          right:  { w: 3, s: 'solid', c: 'rgb(0, 122, 210)' },
          bottom: { w: 3, s: 'solid', c: 'rgb(0, 122, 210)' },
          left:   { w: 3, s: 'solid', c: 'rgb(0, 122, 210)' },
        },
        radius: 0,
        striped: false,
      });
    }

    // 处理当前元素的背景与边框（忽略根 .slide）
    if (el !== slide) {
      const bg = hasColor(cs.backgroundColor) ? cs.backgroundColor : null;
      const striped = (cs.backgroundImage || '').includes('repeating-linear-gradient');
      const uniformBorder =
        b.top.w > 0 &&
        b.top.w === b.right.w && b.top.w === b.bottom.w && b.top.w === b.left.w &&
        b.top.c === b.right.c && b.top.c === b.bottom.c && b.top.c === b.left.c &&
        b.top.s === b.right.s && b.top.s === b.bottom.s && b.top.s === b.left.s;

      if (bg || striped || uniformBorder) {
        shapes.push({
          rect: r,
          bg: bg,
          borders: uniformBorder ? b : null,
          radius: parseFloat(cs.borderTopLeftRadius) || 0,
          striped,
        });
      }

      // 非统一边框：分别画各条边线（例如左粗条、顶/底分隔线、左虚线等）
      if (!uniformBorder) {
        // 如果三边相同（比如 pre.code / .log：上右下 1px 灰，左 4px 蓝/深蓝）
        if (b.top.w > 0) {
          lines.push({ x1: r.x, y1: r.y, x2: r.x + r.w, y2: r.y, w: b.top.w, c: b.top.c, dashed: b.top.s === 'dashed' });
        }
        if (b.bottom.w > 0) {
          lines.push({ x1: r.x, y1: r.y + r.h, x2: r.x + r.w, y2: r.y + r.h, w: b.bottom.w, c: b.bottom.c, dashed: b.bottom.s === 'dashed' });
        }
        if (b.right.w > 0) {
          lines.push({ x1: r.x + r.w, y1: r.y, x2: r.x + r.w, y2: r.y + r.h, w: b.right.w, c: b.right.c, dashed: b.right.s === 'dashed' });
        }
        if (b.left.w > 0) {
          if (b.left.w >= 4 && b.left.s === 'solid') {
            shapes.push({
              rect: { x: r.x, y: r.y, w: b.left.w, h: r.h },
              bg: b.left.c,
              borders: null,
              radius: 0,
              striped: false,
            });
          } else {
            lines.push({ x1: r.x, y1: r.y, x2: r.x, y2: r.y + r.h, w: b.left.w, c: b.left.c, dashed: b.left.s === 'dashed' });
          }
        }
      }
    }

    // 检查是否应该把整个元素作为一个文本框（例如 pre.code，或所有子元素均为纯内联）
    const childEls = [...el.children].filter(isVisible);
    const allChildrenInlineOrArrow = childEls.every((c) => isInlineTag(c) || isArrow(c));
    const isCode = el.tagName === 'PRE';

    if (isCode || (childEls.length === 0 && hasDirectText(el)) || (childEls.length > 0 && allChildrenInlineOrArrow && (hasDirectText(el) || childEls.some((c) => !isArrow(c))))) {
      // 如果内部包含内联箭头（.ar），先把内联箭头也画出来
      for (const c of childEls) {
        if (isArrow(c)) walk(c);
      }
      const runs = [];
      extractRunsFromNode(el, runs, isCode, new Set());
      const nonEmpty = runs.some((rn) => rn.br || (rn.text && rn.text.trim() !== ''));
      if (nonEmpty) {
        const pt = parseFloat(cs.paddingTop) || 0;
        const pr = parseFloat(cs.paddingRight) || 0;
        const pb = parseFloat(cs.paddingBottom) || 0;
        const pl = parseFloat(cs.paddingLeft) || 0;
        const bl = b.left.w || 0;
        const bt = b.top.w || 0;
        const brw = b.right.w || 0;
        const bb = b.bottom.w || 0;

        let vAlign = 'top';
        if (cs.display === 'flex' || cs.display === 'inline-flex') {
          if (cs.alignItems === 'center') vAlign = 'middle';
          else if (cs.alignItems === 'flex-end' || cs.alignItems === 'end') vAlign = 'bottom';
        }
        let textAlign = cs.textAlign;
        if (cs.display === 'flex' || cs.display === 'inline-flex') {
          if (cs.justifyContent === 'center') textAlign = 'center';
          else if (cs.justifyContent === 'flex-end') textAlign = 'right';
        }

        textboxes.push({
          rect: {
            x: r.x + bl + pl,
            y: r.y + bt + pt,
            w: Math.max(4, r.w - bl - brw - pl - pr),
            h: Math.max(4, r.h - bt - bb - pt - pb),
          },
          bg: null,
          borders: null,
          radius: 0,
          padding: { t: 0, r: 0, b: 0, l: 0 },
          textAlign,
          vAlign,
          lineHeight: parseFloat(cs.lineHeight) || (parseFloat(cs.fontSize) * 1.45),
          fontSize: parseFloat(cs.fontSize) || 24,
          nowrap: cs.whiteSpace === 'nowrap' || cs.whiteSpace === 'pre',
          isCode,
          isTag: false,
          runs,
        });
      }
      return;
    }

    // 混合情况：如果元素既有直接文本节点（或内联元素），又有块级子元素（如 .box, .step, .hd, .st, .evi 等）
    // 先把直接文本/内联子元素用 Range 测出精确边界，再递归块级子元素
    const hasMixedDirectText = [...el.childNodes].some((ch) => {
      if (ch.nodeType === Node.TEXT_NODE && (ch.nodeValue || '').trim() !== '') return true;
      if (ch.nodeType === Node.ELEMENT_NODE && isVisible(ch) && isInlineTag(ch)) return true;
      return false;
    });

    if (hasMixedDirectText) {
      // 把连续的直接文本+内联节点分组，测出每组的 Range bounding box
      let group = [];
      const flushGroup = () => {
        if (!group.length) return;
        const range = document.createRange();
        range.setStartBefore(group[0]);
        range.setEndAfter(group[group.length - 1]);
        const gRect = rel(range.getBoundingClientRect());
        const runs = [];
        for (const n of group) {
          extractRunsFromNode(n, runs, false, new Set());
        }
        const nonEmpty = runs.some((rn) => rn.br || (rn.text && rn.text.trim() !== ''));
        if (nonEmpty && gRect.w > 0 && gRect.h > 0) {
          // 如果该组跨多行或靠容器宽度折行，用容器内容区宽度避免窄裁切
          const pt = parseFloat(cs.paddingTop) || 0;
          const pr = parseFloat(cs.paddingRight) || 0;
          const pl = parseFloat(cs.paddingLeft) || 0;
          const bl = b.left.w || 0;
          const brw = b.right.w || 0;
          const contentLeft = r.x + bl + pl;
          const contentW = r.w - bl - brw - pl - pr;
          const useFullW = (cs.textAlign === 'center') || (gRect.h > (parseFloat(cs.fontSize) || 24) * 1.6);
          textboxes.push({
            rect: {
              x: useFullW ? contentLeft : gRect.x,
              y: gRect.y,
              w: useFullW ? Math.max(gRect.w, contentW) : gRect.w,
              h: gRect.h,
            },
            bg: null,
            borders: null,
            radius: 0,
            padding: { t: 0, r: 0, b: 0, l: 0 },
            textAlign: cs.textAlign,
            vAlign: 'top',
            lineHeight: parseFloat(cs.lineHeight) || (parseFloat(cs.fontSize) * 1.45),
            fontSize: parseFloat(cs.fontSize) || 24,
            nowrap: cs.whiteSpace === 'nowrap',
            isCode: false,
            isTag: false,
            runs,
          });
        }
        group = [];
      };

      for (const ch of el.childNodes) {
        if (ch.nodeType === Node.TEXT_NODE) {
          if ((ch.nodeValue || '').trim() !== '' || group.length > 0) {
            group.push(ch);
          }
        } else if (ch.nodeType === Node.ELEMENT_NODE && isVisible(ch)) {
          if (isInlineTag(ch)) {
            group.push(ch);
          } else {
            flushGroup();
            walk(ch);
          }
        }
      }
      flushGroup();
      return;
    }

    // 纯容器：递归子节点
    for (const ch of childEls) {
      walk(ch);
    }
  };

  walk(slide);

  return {
    id: slide.id,
    bg: sCs.backgroundColor,
    shapes,
    lines,
    arrows,
    images,
    tables,
    textboxes,
  };
}
"""


def set_shape_no_shadow(shape) -> None:
    """彻底清除 PowerPoint 主题自带的投影效果。"""
    spPr = shape._element.spPr
    effectLst = spPr.find(qn("a:effectLst"))
    if effectLst is None:
        etree.SubElement(spPr, qn("a:effectLst"))
    else:
        for ch in list(effectLst):
            effectLst.remove(ch)
    style = shape._element.find(qn("p:style"))
    if style is not None:
        effRef = style.find(qn("a:effectRef"))
        if effRef is not None:
            effRef.set("idx", "0")


def set_pattern_fill_striped(shape) -> None:
    """为斜纹进度条设置 PowerPoint 原生斜线图案填充（#D6E4F7 / #EEF4FC）。"""
    spPr = shape._element.spPr
    for tag in ("a:noFill", "a:solidFill", "a:gradFill", "a:pattFill"):
        old = spPr.find(qn(tag))
        if old is not None:
            spPr.remove(old)
    patt = etree.SubElement(spPr, qn("a:pattFill"), prst="wdUpDiag")
    fg = etree.SubElement(patt, qn("a:fgClr"))
    etree.SubElement(fg, qn("a:srgbClr"), val="D6E4F7")
    bg = etree.SubElement(patt, qn("a:bgClr"))
    etree.SubElement(bg, qn("a:srgbClr"), val="EEF4FC")


def set_run_highlight(run, hex_color: str) -> None:
    rPr = run._r.get_or_add_rPr()
    hl = etree.SubElement(rPr, qn("a:highlight"))
    etree.SubElement(hl, qn("a:srgbClr"), val=hex_color)


def set_run_letter_spacing(run, px_val: float) -> None:
    if abs(px_val) < 0.2:
        return
    # OOXML spc 单位是 1/100 pt；1px = 0.5pt => 50 * px
    spc = int(round(px_val * 50))
    rPr = run._r.get_or_add_rPr()
    rPr.set("spc", str(spc))


def set_run_ea_font(run, font_name: str) -> None:
    """同时设置西文 (latin) 和东亚 (ea) 字体，避免中文在 PowerPoint 里回退到宋体。"""
    run.font.name = font_name
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = etree.SubElement(rPr, qn(tag))
        el.set("typeface", font_name)


def set_cell_border(cell, side: str, width_px: float, color_hex: str | None) -> None:
    """side: L, R, T, B"""
    tcPr = cell._tc.get_or_add_tcPr()
    tag = qn(f"a:ln{side}")
    old = tcPr.find(tag)
    if old is not None:
        tcPr.remove(old)
    ln = etree.SubElement(tcPr, tag)
    if width_px <= 0 or not color_hex:
        etree.SubElement(ln, qn("a:noFill"))
    else:
        ln.set("w", str(max(6350, int(round(width_px * 6350)))))
        ln.set("cap", "flat")
        ln.set("cmpd", "sng")
        ln.set("algn", "ctr")
        sf = etree.SubElement(ln, qn("a:solidFill"))
        etree.SubElement(sf, qn("a:srgbClr"), val=color_hex)


def clear_cell_fill(cell) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for tag in ("a:solidFill", "a:gradFill", "a:pattFill", "a:noFill"):
        old = tcPr.find(qn(tag))
        if old is not None:
            tcPr.remove(old)
    etree.SubElement(tcPr, qn("a:noFill"))


def populate_text_frame(
    tf,
    runs: list[dict[str, Any]],
    text_align: str = "left",
    line_height_px: float | None = None,
    font_size_px: float = 24.0,
    is_code: bool = False,
    nowrap: bool = False,
) -> None:
    tf.word_wrap = not nowrap
    align_map = {
        "center": PP_ALIGN.CENTER,
        "right": PP_ALIGN.RIGHT,
        "end": PP_ALIGN.RIGHT,
        "justify": PP_ALIGN.JUSTIFY,
    }
    pp_align = align_map.get(text_align, PP_ALIGN.LEFT)

    # 按 br 或代码块里的 \n 拆分为段落
    paragraphs: list[list[dict[str, Any]]] = [[]]
    for r in runs:
        if r.get("br"):
            paragraphs.append([])
            continue
        txt = r.get("text", "")
        if is_code and "\n" in txt:
            parts = txt.split("\n")
            for idx, part in enumerate(parts):
                if idx > 0:
                    paragraphs.append([])
                if part:
                    cp = dict(r)
                    cp["text"] = part
                    paragraphs[-1].append(cp)
        else:
            paragraphs[-1].append(r)

    # 去除首尾纯空白（非代码块）
    if not is_code:
        for para in paragraphs:
            while para and para[0]["text"].strip() == "":
                para.pop(0)
            while para and para[-1]["text"].strip() == "":
                para.pop()
            if para:
                para[0] = dict(para[0], text=para[0]["text"].lstrip())
                para[-1] = dict(para[-1], text=para[-1]["text"].rstrip())

    # 计算相对行距倍数
    line_mult = None
    if line_height_px and font_size_px > 0:
        ratio = line_height_px / font_size_px
        if 0.85 <= ratio <= 2.2:
            # PowerPoint 的单倍行距对微软雅黑/Consolas 略宽于 CSS 1.0，微调避免撑出框
            line_mult = round(ratio * 0.88, 2) if is_code else round(ratio * 0.92, 2)

    for p_idx, para_runs in enumerate(paragraphs):
        p = tf.paragraphs[0] if p_idx == 0 else tf.add_paragraph()
        p.alignment = pp_align
        p.space_before = Pt(0)
        p.space_after = Pt(0)
        if line_mult is not None:
            p.line_spacing = line_mult

        if not para_runs:
            # 保留空行高度
            rn = p.add_run()
            rn.text = ""
            rn.font.size = Pt(px_pt(font_size_px))
            continue

        for r in para_runs:
            rn = p.add_run()
            rn.text = r["text"]
            fname = map_font_family(r.get("fontFamily"))
            set_run_ea_font(rn, fname)
            rn.font.size = Pt(px_pt(r.get("fontSize", font_size_px)))
            rn.font.bold = (r.get("fontWeight", 400) >= 600)
            rn.font.color.rgb = to_rgb_color(r.get("color"))
            set_run_letter_spacing(rn, r.get("letterSpacing", 0.0))
            if r.get("highlight"):
                set_run_highlight(rn, hex_rgb(r["highlight"], "FFE9D6"))


def add_rect_shape(slide, item: dict[str, Any]) -> None:
    rect = item["rect"]
    if rect["w"] <= 0.5 or rect["h"] <= 0.5:
        return
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if item.get("radius", 0) >= 3 else MSO_SHAPE.RECTANGLE
    shp = slide.shapes.add_shape(
        shape_type,
        Emu(px_emu(rect["x"])),
        Emu(px_emu(rect["y"])),
        Emu(px_emu(rect["w"])),
        Emu(px_emu(rect["h"])),
    )
    if shape_type == MSO_SHAPE.ROUNDED_RECTANGLE:
        try:
            shp.adjustments[0] = 0.08
        except Exception:
            pass
    if item.get("striped"):
        set_pattern_fill_striped(shp)
    elif item.get("bg"):
        shp.fill.solid()
        shp.fill.fore_color.rgb = to_rgb_color(item["bg"])
    else:
        shp.fill.background()

    borders = item.get("borders")
    if borders and borders["top"]["w"] > 0:
        shp.line.color.rgb = to_rgb_color(borders["top"]["c"])
        shp.line.width = Pt(px_pt(borders["top"]["w"]))
        if borders["top"]["s"] == "dashed":
            shp.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    else:
        shp.line.fill.background()

    set_shape_no_shadow(shp)


def add_line_shape(slide, item: dict[str, Any]) -> None:
    x1, y1, x2, y2 = item["x1"], item["y1"], item["x2"], item["y2"]
    if abs(x2 - x1) < 0.5 and abs(y2 - y1) < 0.5:
        return
    conn = slide.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT,
        Emu(px_emu(x1)),
        Emu(px_emu(y1)),
        Emu(px_emu(x2)),
        Emu(px_emu(y2)),
    )
    conn.line.color.rgb = to_rgb_color(item.get("c"))
    conn.line.width = Pt(max(0.5, px_pt(item.get("w", 1))))
    if item.get("dashed"):
        conn.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    set_shape_no_shadow(conn)


def add_arrow_shape(slide, item: dict[str, Any]) -> None:
    conn = slide.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT,
        Emu(px_emu(item["x1"])),
        Emu(px_emu(item["y1"])),
        Emu(px_emu(item["x2"])),
        Emu(px_emu(item["y2"])),
    )
    conn.line.color.rgb = to_rgb_color(item.get("color"), (90, 95, 102))
    conn.line.width = Pt(max(1.25, px_pt(item.get("width", 3))))
    ln = conn.line._get_or_add_ln()
    tail = etree.SubElement(ln, qn("a:tailEnd"))
    tail.set("type", "triangle")
    tail.set("w", "med")
    tail.set("len", "med")
    set_shape_no_shadow(conn)


def add_image_shape(slide, item: dict[str, Any], html_dir: Path) -> None:
    src = item["src"]
    parsed = urlparse(src)
    if parsed.scheme == "file":
        img_path = Path(unquote(parsed.path.lstrip("/")))
    else:
        img_path = (html_dir / src).resolve()
    if not img_path.exists():
        print(f"⚠ 找不到图片：{img_path}", file=sys.stderr)
        return
    r = item["rect"]
    pic = slide.shapes.add_picture(
        str(img_path),
        Emu(px_emu(r["x"])),
        Emu(px_emu(r["y"])),
        Emu(px_emu(r["w"])),
        Emu(px_emu(r["h"])),
    )
    b = item.get("borders")
    if b and b["top"]["w"] > 0:
        pic.line.color.rgb = to_rgb_color(b["top"]["c"], (203, 211, 221))
        pic.line.width = Pt(max(0.5, px_pt(b["top"]["w"])))


def add_table_shape(slide, item: dict[str, Any]) -> None:
    rows = item["rows"]
    if not rows:
        return
    n_rows = len(rows)
    n_cols = max(len(r["cells"]) for r in rows)
    r = item["rect"]

    tbl_shape = slide.shapes.add_table(
        n_rows,
        n_cols,
        Emu(px_emu(r["x"])),
        Emu(px_emu(r["y"])),
        Emu(px_emu(r["w"])),
        Emu(px_emu(r["h"])),
    )
    tbl = tbl_shape.table

    # 使用 PowerPoint 内置 "No Style, No Grid" 样式，彻底去掉默认网格线与斑马纹
    tblPr = tbl._tbl.tblPr
    for attr in ("bandRow", "firstRow", "bandCol", "firstCol", "lastRow", "lastCol"):
        tblPr.set(attr, "0")
    style_id = tblPr.find(qn("a:tableStyleId"))
    if style_id is None:
        style_id = etree.SubElement(tblPr, qn("a:tableStyleId"))
    style_id.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"

    # 设置精确列宽（取第一行宽度）
    for c_idx in range(n_cols):
        col_w = rows[0]["cells"][c_idx]["rect"]["w"] if c_idx < len(rows[0]["cells"]) else (r["w"] / n_cols)
        tbl.columns[c_idx].width = Emu(px_emu(col_w))

    # 填充每行每格
    for r_idx, row_data in enumerate(rows):
        tbl.rows[r_idx].height = Emu(px_emu(row_data["height"]))
        for c_idx, cell_data in enumerate(row_data["cells"]):
            cell = tbl.cell(r_idx, c_idx)

            pad = cell_data["padding"]
            cell.margin_top = Emu(px_emu(max(2, pad["t"] - 2)))
            cell.margin_bottom = Emu(px_emu(max(2, pad["b"] - 2)))
            cell.margin_left = Emu(px_emu(pad["l"]))
            cell.margin_right = Emu(px_emu(max(2, pad["r"] - 6)))
            cell.vertical_anchor = MSO_ANCHOR.TOP

            # OOXML tcPr 顺序要求：lnL, lnR, lnT, lnB 必须在 noFill 之前
            b = cell_data["borders"]
            set_cell_border(cell, "L", b["left"]["w"], hex_rgb(b["left"]["c"]) if b["left"]["w"] > 0 else None)
            set_cell_border(cell, "R", b["right"]["w"], hex_rgb(b["right"]["c"]) if b["right"]["w"] > 0 else None)
            set_cell_border(cell, "T", b["top"]["w"], hex_rgb(b["top"]["c"]) if b["top"]["w"] > 0 else None)
            set_cell_border(cell, "B", b["bottom"]["w"], hex_rgb(b["bottom"]["c"]) if b["bottom"]["w"] > 0 else None)
            clear_cell_fill(cell)

            populate_text_frame(
                cell.text_frame,
                cell_data["runs"],
                text_align=cell_data.get("textAlign", "left"),
                line_height_px=cell_data.get("lineHeight"),
                font_size_px=cell_data.get("fontSize", 24),
                is_code=False,
                nowrap=False,
            )


def add_textbox_shape(slide, item: dict[str, Any]) -> None:
    r = item["rect"]
    is_tag = item.get("isTag", False)
    is_code = item.get("isCode", False)
    nowrap = item.get("nowrap", False)

    x, y, w, h = r["x"], r["y"], r["w"], r["h"]
    # 给非居中、非徽章的文本框略微向右增加余量，防止 Microsoft YaHei 在 PPT 里字宽略大而意外折行
    if not is_tag and not is_code and item.get("textAlign", "left") in ("left", "start"):
        w = min(SLIDE_W_PX - x - 8, w + 10)
    if is_tag:
        # 徽章略微加宽 6px 保证不折行
        x -= 2
        w += 4

    if is_tag:
        shp = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE,
            Emu(px_emu(x)),
            Emu(px_emu(y)),
            Emu(px_emu(w)),
            Emu(px_emu(h)),
        )
        set_shape_no_shadow(shp)
        if item.get("bg"):
            shp.fill.solid()
            shp.fill.fore_color.rgb = to_rgb_color(item["bg"])
        else:
            shp.fill.background()
        b = item.get("borders")
        if b and b["top"]["w"] > 0:
            shp.line.color.rgb = to_rgb_color(b["top"]["c"])
            shp.line.width = Pt(max(0.75, px_pt(b["top"]["w"])))
        else:
            shp.line.fill.background()
    else:
        shp = slide.shapes.add_textbox(
            Emu(px_emu(x)),
            Emu(px_emu(y)),
            Emu(px_emu(w)),
            Emu(px_emu(h)),
        )

    tf = shp.text_frame
    tf.margin_left = Emu(0)
    tf.margin_right = Emu(0)
    tf.margin_top = Emu(0)
    tf.margin_bottom = Emu(0)

    v_map = {
        "middle": MSO_ANCHOR.MIDDLE,
        "bottom": MSO_ANCHOR.BOTTOM,
    }
    tf.vertical_anchor = v_map.get(item.get("vAlign", "top"), MSO_ANCHOR.TOP)

    populate_text_frame(
        tf,
        item["runs"],
        text_align=item.get("textAlign", "left"),
        line_height_px=item.get("lineHeight"),
        font_size_px=item.get("fontSize", 24),
        is_code=is_code,
        nowrap=nowrap,
    )


def build_editable_pptx(html_path: Path, out_path: Path, notes_path: Path | None, title: str | None) -> None:
    html_path = html_path.resolve()
    html_dir = html_path.parent
    total = len(re.findall(r'<section class="slide"', html_path.read_text(encoding="utf-8")))
    if not total:
        sys.exit(f"HTML 中未找到 <section class=\"slide\">：{html_path}")

    notes = parse_notes(notes_path) if notes_path and notes_path.exists() else {}

    slides_data: list[dict[str, Any]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": SLIDE_W_PX, "height": SLIDE_H_PX})
        for n in range(1, total + 1):
            page.goto(f"{html_path.as_uri()}?s={n}", wait_until="load")
            page.wait_for_timeout(120)
            data = page.evaluate(EXTRACT_JS)
            if not data:
                sys.exit(f"第 {n} 页提取失败")
            slides_data.append(data)
        browser.close()

    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H
    blank_layout = prs.slide_layouts[6]
    if title:
        prs.core_properties.title = title

    for idx, sdata in enumerate(slides_data, 1):
        slide = prs.slides.add_slide(blank_layout)
        # 背景色
        bg = slide.background
        bg.fill.solid()
        bg.fill.fore_color.rgb = to_rgb_color(sdata.get("bg"), (250, 247, 240))

        # 1. 背景色块/卡片/装饰矩形
        for shp_item in sdata["shapes"]:
            add_rect_shape(slide, shp_item)

        # 2. 分割线与单边边框
        for line_item in sdata["lines"]:
            add_line_shape(slide, line_item)

        # 3. 局部原单图片
        for img_item in sdata["images"]:
            add_image_shape(slide, img_item, html_dir)

        # 4. 原生 PowerPoint 表格
        for tbl_item in sdata["tables"]:
            add_table_shape(slide, tbl_item)

        # 5. 箭头连接线
        for ar_item in sdata["arrows"]:
            add_arrow_shape(slide, ar_item)

        # 6. 原生文本框与独立徽章
        for tb_item in sdata["textboxes"]:
            add_textbox_shape(slide, tb_item)

        # 7. 演讲者备注
        heading, body = notes.get(idx, (None, None))
        if heading:
            write_notes(slide, heading, body)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    print(f"已生成可编辑 PPTX：{out_path}（{total} 页，{out_path.stat().st_size / 1e6:.2f} MB）")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("html", type=Path, help="deck.html 路径")
    ap.add_argument("--out", type=Path, required=True, help="输出可编辑 .pptx 路径")
    ap.add_argument("--notes", type=Path, help="讲稿 Markdown（写入演讲者备注）")
    ap.add_argument("--title", default="PCIC 工程变更管理试点汇报", help="PPT 文档标题")
    args = ap.parse_args()
    build_editable_pptx(args.html, args.out, args.notes, args.title)


if __name__ == "__main__":
    main()
