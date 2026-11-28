# slides-to-pptx

把一组幻灯片图片打包成 16:9 的 .pptx：每张图铺满一页，可选把逐页讲稿写进演讲者备注（放映时在演讲者视图里看得到，加粗的必讲句保留粗体）。

## 用法

```bash
python tools/slides-to-pptx/pack.py <图片目录> [--out 输出.pptx] [--notes 讲稿.md] [--title 标题]
```

- 输入：图片目录，取其中的 png/jpg，按文件名排序成页。文件名开头的数字视为页码，用来对应讲稿（`03.png` 对应讲稿里的 `## 03 ……`）。
- `--notes`：Markdown 讲稿，每页一个 `## NN 小标题` 小节，小节正文写进该页备注；`**加粗**` 保留为粗体。缺小节的页会在结束时列出。
- `--out`：默认 `tmp/slides-to-pptx/slides.pptx`。
- `--title`：写入文件属性里的标题。
- 输出：页面尺寸 13.333 × 7.5 in（PowerPoint 默认宽屏）；图片原样嵌入，不重新压缩；图片替代文字取讲稿小标题。
- 依赖：`python-pptx`（`pip install python-pptx`；系统 Python 不让装时，先建虚拟环境：`python3 -m venv tmp/pptx-pack/venv`）。

页面文字是图片，在 PowerPoint 里不能直接改。要改内容，改 HTML 源文件，用 [slide-render](../slide-render/README.md) 重出图片，再重新打包。

## 示例

```bash
# 路演 PPT：重出第 5 页后重新打包
python tools/slide-render/render.py deck/src/deck.html --out deck/slides --pages 5
python tools/slides-to-pptx/pack.py deck/slides --notes deck/讲稿.md \
  --title "AI 辅助的全链路智能化工程变更管理系统" --out deck/路演.pptx
```
