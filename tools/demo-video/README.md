# demo-video

生成 PCIC 演示视频。脚本启动一个临时本地后端，用 Playwright 真浏览器按剧本操作前端并实时录屏，叠加假鼠标、点击水波纹、顶部章节条、底部字幕和 edge-tts 配音，最后与片头片尾拼成 1080p MP4。

## 用法

```bash
python -u tools/demo-video/build_live_cursor_video.py [--out 输出.mp4] [--work-dir 目录] [--port 8789]
```

- 输入：仓库当前检出的 `backend/` 和 `frontend/` 代码，录到的就是这一版界面。剧本、章节条和字幕（即配音文案）都写在脚本里（`d.hud(...)`、`d.sub(...)`）。
- 输出：默认 `tmp/demo-video/PCIC_演示视频_实操版.mp4`（1920×1080，30fps，H.264 + AAC）。
- `--work-dir`：中间文件目录，默认 `tmp/demo-video/`。里面有 `raw/`（录屏 webm）、`tts_cache/`（配音缓存，文案不变就不重新合成）、片头片尾，以及每次运行都会重建的临时演示库 `demo_live.sqlite3`。
- `--port`：临时后端端口，默认 8789。
- 耗时：录屏按实际时长进行，整片约 2～3 分钟。

## 依赖

- Python 包：`playwright`（装完再执行 `python -m playwright install chromium`）、`Pillow`、`edge-tts`，以及后端依赖 `pip install -r backend/requirements.txt`。
- `ffmpeg`、`ffprobe` 在 PATH 里。
- 中文字体：片头片尾用 Windows 自带的微软雅黑、黑体（`C:\Windows\Fonts\msyh.ttc` 等）绘制。
- 配音调用微软在线 TTS（edge-tts），首次运行要联网，字幕文案会发给微软的语音服务；缓存命中后可离线。

## 说明

- 剧本依赖前端的页面结构和选择器，前端改版后剧本要跟着改。
- 脚本内部 API、视觉规范和避坑记录见仓库根目录的 [VIDEO_TOOL_GUIDE.md](../../VIDEO_TOOL_GUIDE.md)。
