# slide-render

把 HTML 幻灯片逐页截图成高清 PNG（默认 3840×2160，16:9）。

## 用法

```bash
python tools/slide-render/render.py <deck.html> [--out 目录] [--pages 1,3,5-8] \
  [--width 1920 --height 1080 --scale 2] [--wait-ms 4000] [--browser 浏览器路径]
```

- 输入：一个 HTML 文件，其中每页是 `<section class="slide">`；页面用 `?s=N`（从 1 开始）打开时只显示第 N 页。
- 输出：`<out>/01.png`、`02.png`……；默认输出到当前目录下的 `tmp/slide-render/`。每页打印实际像素尺寸，与期望不符时给出提示。
- 浏览器：自动查找 Edge / Chrome / Chromium（macOS、Windows、Linux 常见路径），找不到时用 `--browser` 指定。
- 只依赖 Python 标准库。

## 示例

```bash
# 重出路演 PPT 第 5、8 页到 deck/slides
python tools/slide-render/render.py deck/src/deck.html --out deck/slides --pages 5,8
```
