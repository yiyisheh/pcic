# PCIC 演示视频自动化录制工具链指南（AI 交接文档）

> **适用对象**：接手本项目的下一位 AI 助手或开发者  
> **核心脚本**：`tools/demo-video/build_live_cursor_video.py`（用法见 [tools/demo-video/README.md](tools/demo-video/README.md)）  
> **当前成品**：默认输出 `tools/demo-video/PCIC_演示视频_实操版.mp4`（1920×1080 · 30fps · 约 3 分钟 · 白天主题 · edge-tts 配音）

---

## 1. 环境与依赖清单

- **Python 3.13**：`playwright`、`Pillow`、`uvicorn`、`fastapi`、`edge-tts`
- **FFmpeg / FFprobe**：在 PATH 里
- **中文字体**：`C:\Windows\Fonts\msyh.ttc` / `msyhbd.ttc`（微软雅黑）

---

## 2. 视频结构与视觉规范

### 2.1 按赛题 9 项要求逐项演示（总长 ≤ 3 分钟）

片头列出 9 项 → 正片逐项演示 → 片尾 9 项全勾。正片主线是山泽纸箱变更单，各章用到的演示单据在 `seed_demo_state()` 里预置：

| # | 赛题要求 | 演示内容（嵌入的细节处理） |
| --- | --- | --- |
| ① | 第一层 · 流程与数据基线 | ERP 返单表导入并关联历史版本 → 切财务部、品质部看部门专属待办 → 业务部现场一票否决（工程部发起的单退回发起人并抄送业务部）→ 审计时间轴 |
| ② | 第二层 · AI 辅助评估 | 缺漏校验（380 外尺寸 vs 370 制造尺寸）→ 变更分类与路由 → 四维风险与处置责任人 → 人工复核必须手写“通过” → AI 身份审批返回 403 |
| ③ | 第三层 · 追溯、分析与配置化 | KT0469 版本树 → 报表 → 一键脱敏（员工统一显示“小X”）→ 慈溪/印尼工厂配置与 WMS 同步 → 自然语言问答 |
| ④ | 规则 1 · 修改后重新审批 | 只改费用承担 → 局部重审 TARGETED；采购改价 → 财务已签意见 EXPIRED |
| ⑤ | 规则 2 · 超时升级 | SLA 检查触发 L2 升级到变更总负责人；不在岗代办；分段计时 |
| ⑥ | 规则 3 · 关闭条件 | 首单错用 DWG-A、报废 10 只只过账 6 只 → 结案被拦 → 补齐后结案 → YL-RD4-001 电子签章归档单 |
| ⑦⑧⑨ | 延伸 · BOM / 齐套 / 排产 | BOM 上下游 → 工单齐套率与缺料建议 → 罗森泰/高登产线重排 → 计划部 CONFIRM（可 ROLLBACK） |

### 2.2 视觉基调

- **白天背景（Light Theme）**：`localStorage.setItem('pcic.theme', '"light"')` 且 `document.documentElement.dataset.theme = 'light'`。
- **真浏览器 + 假鼠标实时录屏**：Playwright `record_video_dir` 录 1920×1080 真操作，不是截图拼接。
- **需求气泡放在字幕正上方**，不放左上角：左上角会挡住侧边栏导航，字幕区本来就是观众视线落点。

---

## 3. 脚本 API 速查

### 3.1 后端辅助

- `start_backend()`：后台线程启动 FastAPI，重建临时库 `demo_live.sqlite3`。默认由系统分配空闲端口（`--port` 指定的端口被占用时也会自动换），不和同时运行的其他录制任务抢端口；以 `server.started` 判断启动成功，不用 HTTP 探活。
- `api(method, path, body, actor, dept)`：调用接口，失败直接抛错；`api_call` 是不抛错的版本。
- `seed_demo_state()` / `carton_price_change()` / `fix_execution_demo()`：把演示单据推到各章需要的状态。

### 3.2 浏览器叠加层（`INIT_SCRIPT`）

`#demo-layer`（`pointer-events: none`）里有：`#demo-cursor` 假鼠标、`.demo-ripple` 点击水波纹、`#demo-spot` 高亮框、`#demo-cap`（`#demo-req` 双栏进度徽章 + `#demo-sub` 字幕）。
统一配色规范：字幕纯白字 + 深灰底色（`#1f2937`），字幕重点词统一橙色字（`#fb923c`）；进度徽章主蓝 `#007AD2`；页面高亮框数据重点 `#2c76f9`（`DATA_BLUE`）、关键核心橙色 `#f97316`（`CORE_ORANGE`）。

### 3.3 `DemoDirector` 方法

| 方法 | 说明 |
| :--- | :--- |
| `d.req(n, need, detail=None, now=False)` | 登记气泡：第 n 项要求、题目原话 `need`、我们的细节 `detail`；默认在下一句字幕出现时生效，`now=True` 立即生效 |
| `d.sub(html)` | 等上一句配音念完，再切字幕并播放这一句配音 |
| `d.spot(spec, color, scroll_offset=130, hold=0)` | 高亮元素。`spec` 为选择器字符串，或 `[{sel, text, all, last, closest, child, view}]` 列表（见 `__demoRect`）；`scroll_offset` 不为 None 时先把目标滚到视口上方该位置 |
| `d.click(selector)` | 假鼠标移过去并真实点击；目标在字幕区附近时临时淡出字幕和气泡 |
| `d.select(selector, value)` / `d.type(selector, text, append, replace)` | 下拉选值 / 键盘输入 |
| `d.search_go(ecn_id, tab)` | 顶栏搜索框跳转到单据，再切标签页 |
| `d.nav(href)` / `d.switch_role(i)` | 点侧边栏导航 / 顶栏切换角色（`ROLE_SALES=0`、`ROLE_PLAN=2`、`ROLE_QC=5`、`ROLE_FIN=6`） |

---

## 4. 常用命令

```powershell
# 草稿：不配音，每句字幕切换前截图到 tmp/demo-video/draft/snaps/，打印正片时长
python -u tools/demo-video/build_live_cursor_video.py --draft --work-dir tmp/demo-video/draft

# 正式出片
python -u tools/demo-video/build_live_cursor_video.py

# 看时长与分辨率
ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 tmp/demo-video/PCIC_演示视频_实操版.mp4

# 抽帧拼图质检
ffmpeg -y -i tmp/demo-video/PCIC_演示视频_实操版.mp4 -vf "fps=1/12,scale=480:270,tile=4x4" -frames:v 1 tmp/demo-video/verify_grid.png
```

---

## 5. 避坑记录（请勿回退）

- **控制总时长**：配音约 5 字/秒（`+15%`），整片旁白约 690 字。改剧本先跑 `--draft` 看正片时长，再出正片。
- **动画在页面内跑**：鼠标移动和滚动用页面内 `requestAnimationFrame`（`__demoAnimateCursor` / `__demoScrollTo`），按设定时长结束；从 Python 逐帧驱动会被往返延迟拖慢一倍以上。
- **音画同步**：Playwright 录屏的时间轴不严格跟着挂钟走（实测字幕与配音偏差在 -0.3s ~ +0.8s 之间来回漂），按挂钟放配音会对不上。现在每次切字幕时，左下角页脚文字下方的同步标记（`#demo-mark`，7 个黑白小方格，二进制编码字幕序号）同时变化；合成时 `sync_to_video()` 逐帧解码，找到每句字幕真正出现在画面上的时刻再放配音，并按序号 0 的出现时刻裁掉片首加载段，最后用 `delogo` 抹掉标记。终端的 `[Sync]` 行会打印这次录屏相对挂钟的偏差范围。
- **同步标记别用彩色**：录屏是低码率 VP8，色度失真大，彩色编码实测会把某几帧误解成别的序号；黑白亮度反差稳定。解码时要求连续三帧一致且序号递增。标记别贴着文字放，否则 `delogo` 会把旁边的字抹糊。
- **端口冲突**：别的任务占着端口时，HTTP 探活会连到别人的后端，种子数据报 `ECN 编号已存在`。现在默认用系统分配的空闲端口；同时跑两个任务时 `--work-dir` 也要分开。不要按端口去结束“占用端口的进程”，那可能是别的任务。
- **异步渲染**：切角色、跳转、开弹窗后目标元素可能晚几百毫秒出现，`d.click` 会等目标可见（最多 4 秒）再点。
- **`add_init_script` 空指针**：`document_start` 时 `document.documentElement` / `document.body` 可能为 `null`，保留 `if (document.documentElement)` 和 `if (!document.head || !document.body) return;` 防护。
- **切页滚动残留**：SPA 换页后可能保留上一页 `scrollY`，`d.nav` / `d.search_go` 已在跳转后回到顶部。
- **不要写死坐标**：卡片高度会随数据变化，一律用 `d.spot(spec)` 实时测量；`#toasts` 是整列容器，高亮提示要用 `{"sel": "#toasts > *", "last": True}`。
- **SLA 模拟时长**：输入框 `step=0.5`、起点 28.8，必须填 28.8 + 0.5k（剧本用 52.8），否则浏览器表单校验拦截提交。
