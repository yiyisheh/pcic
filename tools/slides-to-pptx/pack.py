#!/usr/bin/env python3
"""把一组幻灯片图片打包成 16:9 的 .pptx，每张图铺满一页，可选把讲稿写进演讲者备注。

用法见同目录 README.md。依赖：python-pptx（pip install python-pptx）。
"""
import argparse
import re
import sys
from pathlib import Path

try:
    from pptx import Presentation
    from pptx.util import Emu, Pt
except ImportError:
    sys.exit("缺少 python-pptx：先运行 pip install python-pptx")

IMAGE_EXTS = {".png", ".jpg", ".jpeg"}
# 16:9 宽屏，与 PowerPoint 默认宽屏一致：13.333 in × 7.5 in
SLIDE_W, SLIDE_H = Emu(12192000), Emu(6858000)


def parse_notes(md_path):
    """按 `## NN 标题（时长）` 切分讲稿，返回 {页码: (标题, 正文)}。"""
    notes, cur, buf = {}, None, []
    for line in Path(md_path).read_text(encoding="utf-8").splitlines():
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


def write_notes(slide, heading, body):
    """写备注：首行为讲稿小标题，其后逐段；**加粗** 保留为粗体。"""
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


def page_no(path):
    m = re.match(r"\d+", path.stem)
    return int(m.group()) if m else None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("images", help="图片目录（按文件名排序成页）")
    ap.add_argument("--out", default="tmp/slides-to-pptx/slides.pptx", help="输出 .pptx 路径")
    ap.add_argument("--notes", help="讲稿 Markdown，按 `## 01 标题` 分页，写入演讲者备注")
    ap.add_argument("--title", help="写入文件属性的标题")
    args = ap.parse_args()

    images = sorted(p for p in Path(args.images).iterdir() if p.suffix.lower() in IMAGE_EXTS)
    if not images:
        sys.exit(f"{args.images} 里没有 png/jpg 图片")
    notes = parse_notes(args.notes) if args.notes else {}

    prs = Presentation()
    prs.slide_width, prs.slide_height = SLIDE_W, SLIDE_H
    blank = prs.slide_layouts[6]
    if args.title:
        prs.core_properties.title = args.title

    missing = []
    for idx, img in enumerate(images, 1):
        slide = prs.slides.add_slide(blank)
        pic = slide.shapes.add_picture(str(img), 0, 0, SLIDE_W, SLIDE_H)
        no = page_no(img) or idx
        heading, body = notes.get(no, (None, None))
        pic.name = f"Slide {no:02d}"
        if heading:
            # 图片替代文字用讲稿标题，读屏软件能读出这页讲什么
            pic._element.nvPicPr.cNvPr.set("descr", re.sub(r"（[^）]*秒）$", "", heading))
            write_notes(slide, heading, body)
        elif args.notes:
            missing.append(no)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(out)
    print(f"{out}：{len(images)} 页，{out.stat().st_size / 1e6:.1f} MB")
    if missing:
        print(f"注意：讲稿里没有这些页的小节，备注为空：{missing}")


if __name__ == "__main__":
    main()
