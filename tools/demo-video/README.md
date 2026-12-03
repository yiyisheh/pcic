# demo-video

生成 PCIC 演示视频（约 3 分钟）。脚本启动一个临时本地后端，用 Playwright 真浏览器按剧本操作前端并实时录屏，按赛题 9 项要求（三层必做 → 三条开放规则 → 三个延伸方向）逐项演示，叠加假鼠标、点击水波纹、高亮框、底部字幕和 edge-tts 配音，最后与片头片尾拼成 1080p MP4。

字幕上方有一个双栏进度徽章（蓝白圆角卡片，无四角星）：左侧 `#007AD2` 显示当前层级与进度（`1 / 9` ~ `9 / 9`），右侧展示章节副标题、橙色细节标签及赛题原话。字幕整体采用纯白色文字 + 深灰底色（`#1f2937`），重点词统一用橙色字（`#fb923c`）突出；页面高亮框用 `#2c76f9` 划出数据重点、橙色 `#f97316` 突出关键核心。

## 用法

```bash
python -u tools/demo-video/build_live_cursor_video.py [--out 输出.mp4] [--work-dir 目录] [--port 端口] [--draft]
```

- 输入：仓库当前检出的 `backend/` 和 `frontend/` 代码，录到的就是这一版界面。剧本写在脚本的 `chapter_*` 函数里：`d.req(...)` 是进度徽章对应的赛题要求，`d.sub('...')` 是字幕（即配音文案）。
- 输出：默认 `tools/demo-video/PCIC_演示视频_实操版.mp4`（1920×1080，30fps，H.264 + AAC）。
- `--draft`：草稿模式。不配音（按字数估算每句时长）、不做片头片尾和合成，每句字幕切换前截一张图到 `<work-dir>/snaps/`，改剧本时先用它检查画面和节奏，终端会打印正片总时长。
- `--work-dir`：中间文件目录，默认 `tmp/demo-video/`。里面有 `raw/`（录屏 webm）、`tts_cache/`（配音缓存，文案不变就不重新合成）、片头片尾，以及每次运行都会重建的临时演示库 `demo_live.sqlite3`。两个任务同时跑时请各用各的目录。
- `--port`：临时后端端口。默认由系统分配空闲端口，不和同时运行的其他录制任务抢端口；指定的端口被占用时也会自动换，并打印实际端口。
- 耗时：录屏按实际时长进行，整片约 3 分钟；首次配音要联网合成。

## 依赖

- Python 包：`playwright`（装完再执行 `python -m playwright install chromium`）、`Pillow`、`edge-tts`，以及后端依赖 `pip install -r backend/requirements.txt`。
- `ffmpeg`、`ffprobe` 在 PATH 里。
- 中文字体：片头片尾用 Windows 自带的微软雅黑、黑体（`C:\Windows\Fonts\msyh.ttc` 等）绘制。
- 配音调用微软在线 TTS（edge-tts），首次运行要联网，字幕文案会发给微软的语音服务；缓存命中后可离线。

## 说明

- 剧本依赖前端的页面结构和选择器，前端改版后剧本要跟着改；找不到点击或高亮目标时终端会打印 `[WARN]`。
- 脚本内部 API、视觉规范和避坑记录见仓库根目录的 [VIDEO_TOOL_GUIDE.md](../../VIDEO_TOOL_GUIDE.md)。
