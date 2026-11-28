# PCIC 演示视频自动化录制工具链指南（AI 交接文档）

> **适用对象**：接手本项目的下一位 AI 助手或开发者  
> **核心脚本**：`tools/demo-video/build_live_cursor_video.py`（用法见 [tools/demo-video/README.md](tools/demo-video/README.md)）  
> **当前成品**：默认输出 `tmp/demo-video/PCIC_演示视频_实操版.mp4`（1920×1080 · 30fps · 142.7s · 白天主题 · 无配音待审版）

---

## 1. 环境与依赖清单

本机已就绪以下工具（Windows + PowerShell，**注意：PowerShell 5.1 不支持 `&&`，请使用 `;` 分隔命令**）：

- **Python 3.13**：已安装 `playwright`、`Pillow (PIL)`、`uvicorn`、`fastapi`、`opencv-python (cv2)`、`edge-tts`
- **FFmpeg / FFprobe**：已加入系统 PATH（`ffmpeg 9.0.2`）
- **中文字体**：`C:\Windows\Fonts\msyh.ttc` / `msyhbd.ttc`（微软雅黑）

---

## 2. 视频核心策略与视觉规范（请务必保持一致）

### 2.1 “第一认同”业务锚点（面向慈溪市甬联电子有限公司评委）
演示视频的目标不是展示通用 OA 审批流，而是让甬联驻场业务评委在前 30 秒产生“**他们真懂我们厂**”的第一认同：
1. **理念翻译**：把《甬联电子介绍》第 2 页“以客为尊、以人为本、共同发展”落成车间硬约束——**质量为本（首单用对版）、0 缺陷（主动阻断错版与假报废）、长期客户（返单换人也能还原历史交付版）**。
2. **两张真实 PDF 样单细节 & 彻底取代纸质单闭环**：
   - **Excel / CSV / ERP 结构化一键导入建单**：新建 ECR 弹窗内置 `.import-bar`，支持上传本地 Excel (`.csv/.tsv/.json`)、下载 UTF-8 Excel 模板、或一键导入 `ERP_返单变更导出_KT0469_V2.1.xlsx`，自动映射 18 项 `YL-RD4-001` 字段并关联历史父单与版本。
   - **标准《YL-RD4-001 A》受控电子签章归档单**：详情页顶栏支持一键打开 `[data-act="print-form"]`（`YL-RD4-001 电子签章单`），完整还原慈溪市甬联电子有限公司标准表格、四方库存三态标签、七方红色电子签章与时间戳、首张工单版本凭证、存量报废过账凭证及一键打印/导出 PDF。
   - 《山泽纸箱变更 (`REAL-ECN-20261007-02`)》：表头全空由 AI 从刀模图补全；**第 1 页外尺寸 `380×380×280 mm` vs 第 4 页展开图制造尺寸 `370×370×270 mm` 属性防呆**；`95，但未清点20` 核查线边余料；单价 `4.93 → 5.60`（`+13.59%`）、1200 只在制潜在呆滞 `¥5,916`；品质检测匹配甬联自有**破裂强度试验机**。
   - 《三拓增加合格证 (`REAL-ECN-20261027-01`)》：四方库存严格区分 **`CONFIRMED_ZERO`（填 0 = 确认零库存）** 与 **`PENDING_CHECK`（原单留空 = 待盘点核实）**。
3. **驻场最新答疑硬约束**：
   - **签字后失控阻断** (`DEMO-ECN-CARTON-EXECUTION`)：全员签收但首单仍用旧图 `DWG-A`、批废 10 只仅过账 6 只（隔离区差 4 只），品质部结案被**三个 100% 门禁**硬拦截；补齐凭证后全绿结案。
   - **财务部末位会签**：`财务部·孙光阳` 必须在其他必审部门全部通过后解锁；上游采购改价后财务已签意见自动变 `EXPIRED` 强制重算。
   - **非销售发起退回路径 & 开放规则**：工程部发起涉客单被否决时退回原发起人并抄送业务部；改商务条款走**局部定向重审 (`TARGETED`)**；区分**三种业务时钟**（旧料获准消耗 1 个月不算员工逾期）。
4. **延伸加分闭环 (+10 分)**：BOM 双向传导（`三松包装 → BOX-SZ-380 → YL-CAT6-SZ380`）→ 工单齐套率 → 甬联真实产线（**进口罗森泰串联机、高登成缆绞线机、成品包装贴标线**）MES 重排与一键回退；最后以 **八条固定验收准则 & OPA `HTTP 403` 实测** 收尾。

### 2.2 视觉基调（用户明确要求）
- **必须使用白天背景（Light Theme）**：`localStorage.setItem('pcic.theme', '"light"')` 且 `document.documentElement.dataset.theme = 'light'`。
- **采用真浏览器 + 假鼠标实时录屏**：Playwright `record_video_dir` 录制 1920×1080 真操作，而非静态截图拼接。

---

## 3. 核心脚本 `tools/demo-video/build_live_cursor_video.py` 工具 API 速查

脚本已完全自包含（无外部本地模块依赖，直接导入 `backend.main.create_app` 启动临时本地后端 `127.0.0.1:8789` 及独立测试库 `tmp/demo-video/demo_live.sqlite3`）。

### 3.1 后端辅助函数
- `start_backend()`：后台线程启动 FastAPI，自动清理并重建 `demo_live.sqlite3`。
- `api_call(method, path, body=None, actor="洪佳萍", dept="业务部")`：
  - 自动对 `path` 中文部分执行 `quote(path, safe='/:?=&._-')`，对 `X-Actor` / `X-Department` 执行 URL 编码。
  - 用于在录屏前/中快速构造演示状态（如预置 `DEMO-FINANCE-SERIAL`、`DEMO-ENG-VETO-R1` 或补齐处置凭证）。

### 3.2 浏览器注入层 (`INIT_SCRIPT`)
通过 `context.add_init_script(INIT_SCRIPT)` 在浏览器所有页面挂载 `#demo-layer`（`pointer-events: none; z-index: 999999`）：
- `#demo-cursor`：高对比度自定义 SVG 假鼠标光标。
- `.demo-ripple`：每次点击触发的青色扩散水波纹动画。
- `#demo-hud`：顶部磨砂白章节条（标签 + 锚点说明）。
- `#demo-sub`：底部深色电影感字幕条，支持 4 种关键词高亮 class：
  - `<span class="hl">青色</span>`
  - `<span class="hl-red">红色</span>`
  - `<span class="hl-green">绿色</span>`
  - `<span class="hl-amber">琥珀色</span>`
- `#demo-spot` / `#demo-spot-label`：DOM 呼吸聚焦高亮框与悬浮标签。

### 3.3 `DemoDirector` 导演类方法
| 方法 | 说明 |
| :--- | :--- |
| `d.hud(tag, desc)` | 设置顶部章节 HUD（传空字符串隐藏） |
| `d.sub(html_text)` | 设置底部高亮字幕（传空字符串隐藏） |
| `d.wait(sec)` | 停留等待指定秒数 |
| `d.move_to(tx, ty, duration=0.55)` | 假鼠标沿二次贝塞尔曲线 + 三次缓动平滑移动 |
| `d.click_selector(selector, move_sec=0.55, hold_before=0.16, hold_after=0.45)` | 自动滚动元素入屏 → 假鼠标移至中心 → 触发点击水波纹 + 真实点击 |
| `d.smooth_scroll(target_y, duration=0.85)` | 平滑缓动滚动到指定 Y 坐标 |
| `d.scroll_to_element(selector, top_offset=110, duration=0.75)` | 动态计算目标元素位置并平滑滚动到视口上方 `top_offset` 处 |
| `d.spotlight(selector, label, color="#0891b2")` | 按 CSS 选择器实时框选高亮 DOM 元素 |
| `d.spotlight_by_js(js_rect_expr, label, color="#0891b2", scroll_offset=130)` | **推荐**：执行自定义 JS 返回 `{x, y, w, h}`，先自动滚入视口再精准框选（适合联合框选多个卡片或表格行） |
| `d.clear_spot()` | 隐藏聚焦高亮框 |
| `d.switch_role(role_index)` | 真实点击顶栏角色下拉框切换岗位（索引见下表） |

**顶栏角色切换索引 (`frontend/assets/js/constants.js` `ROLES`)**：
`0` 业务部·洪佳萍 | `1` 工程部·陈学文 | `2` 计划部·何巧玲 | `3` 采购部·任巧利 | `4` 生产部·胡高见 | `5` 品质部·王工 | `6` 财务部·孙光阳 | `7` 副总经理·方总 | `8` 开发部·金海娣 | `9` 系统管理员·Admin

### 3.4 片头/片尾与封装
- `make_title_card(path)` / `make_outro_card(path)`：用 Pillow 绘制 1920×1080 白天主题工业风片头/片尾卡片。
- `make_card_mp4(img_path, mp4_path, duration, sub_text)`：转为带淡入淡出的 30fps H.264 视频段。
- `mux_final_video(intro_mp4, live_webm, outro_mp4)`：将 Playwright 录制的 `.webm` 转为 1080p H.264，与片头/片尾无缝拼接输出至 `PCIC_演示视频_实操版.mp4`。

---

## 4. 一键运行与抽帧质检命令

```powershell
# 1. 重新录制并生成完整 1080p MP4（约 2.5 分钟）
python -u tools/demo-video/build_live_cursor_video.py

# 2. 查看视频分辨率、帧率与时长
ffprobe -v error -select_streams v:0 -show_entries stream=width,height,r_frame_rate,duration -of default=noprint_wrappers=1 tmp/demo-video/PCIC_演示视频_实操版.mp4

# 3. 抽帧生成全片 4x3 缩略图拼图用于视觉质检
ffmpeg -y -i tmp/demo-video/PCIC_演示视频_实操版.mp4 -vf "fps=1/11,scale=480:270,tile=4x3" -frames:v 1 tmp/demo-video/verify_grid.png

# 4. 定点抽帧检查指定时间段（例如 44s~76s）
ffmpeg -y -ss 44 -t 32 -i tmp/demo-video/PCIC_演示视频_实操版.mp4 -vf "fps=1/4,scale=640:360,tile=4x2" -frames:v 1 tmp/demo-video/verify_act2.png
```

---

## 5. 已知待办与避坑指南（重要！）

### 5.1 待优化项（用户已反馈）
1. **去掉或调整 `#demo-spot-label` 悬浮标签**：
   - 在 Copilot 四维风险卡片处，`#demo-spot-label`（`top: -36px`）会压住下方卡片原本的灰色副标题（如 `POST /assessments/copilot`）。
   - **建议**：在 `INIT_SCRIPT` 中隐藏 `#demo-spot-label`（只保留干净的呼吸高亮框，因为顶部 HUD + 底部字幕已经足够清晰），或给其增加避让逻辑。
2. **用户审完无声版后接入 `edge-tts` 男音配音**：
   - 推荐音色：`zh-CN-YunxiNeural` 或 `zh-CN-YunjianNeural`（可配合 `rate='+8%'`）。
   - **避坑**：当前环境安装的 `edge-tts 7.2.8` 此前请求遇到过 `WSServerHandshakeError 403`，PyPI 已有 `7.3.1`，接入前请先运行 `pip install --upgrade edge-tts` 并单句测试。
   - **音画精准同步方案**：
     - 先将所有 `d.sub(...)` 文案按顺序生成独立音频 `seg_00.mp3, seg_01.mp3, ...`，用 `ffprobe` 读取每段精确时长 `dur_i`。
     - 在 `record_live_demo()` 中，每句字幕的 `d.wait(...)` 动态按 `max(操作耗时, dur_i + 0.35)` 计算，同时记录每句字幕开始时的视频精确时间戳 `t_start`。
     - 最后用 `ffmpeg` `adelay` + `amix` 合成完整音轨，与 `PCIC_演示视频_实操版.mp4` 无损混流为带配音终版。

### 5.2 已踩过的坑（请勿回退）
- **`add_init_script` 空指针坑**：`add_init_script` 在 `document_start` 执行时 `document.documentElement` / `document.body` 可能为 `null`，必须保留 `if (document.documentElement)` 和 `if (!document.head || !document.body) return;` 防护，否则整个假鼠标与字幕注入会静默失败。
- **切页滚动条残留坑**：SPA 哈希路由切换页面后浏览器可能保留上一个页面的 `scrollY`，每次跨页跳转后务必 `page.evaluate("window.scrollTo(0, 0)")`。
- **禁止硬编码聚焦坐标**：页面卡片高度会随 AI 预警条目数动态变化，一律使用 `d.spotlight_by_js(...)` 或 `d.spotlight(...)` 实时测距，严禁使用写死像素坐标。
