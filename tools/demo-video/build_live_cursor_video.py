"""
PCIC 生产变更智能协同系统 — 真浏览器 + 假鼠标模拟点击 + 实时录屏版（白天背景 + 字幕 + 动效，暂不配音）
特点：
  1. 全程真实 FastAPI + Playwright 1920x1080 实时录屏（record_video_dir），真实点击每一个按钮、下拉框、弹窗、Toast！
  2. 注入高颜值自定义假鼠标光标 + 缓动轨迹 + 青色点击水波纹 + 原生 DOM 呼吸高亮聚焦框 + 顶部章节 HUD + 底部电影感字幕条！
  3. 出片极快（录完即合成，约 20 秒完成 H.264 1080p MP4 封装）！

输出文件: 默认 tmp/demo-video/PCIC_演示视频_实操版.mp4（--out 可改，用法见同目录 README.md）
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Any
from urllib.parse import quote

import edge_tts
import uvicorn
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[2]  # 仓库根目录（本文件位于 tools/demo-video/）
sys.path.insert(0, str(ROOT))

from backend.main import create_app  # noqa: E402

TMP_DIR = ROOT / "tmp" / "demo-video"
RAW_DIR = TMP_DIR / "raw"
TTS_DIR = TMP_DIR / "tts_cache"
DB_PATH = TMP_DIR / "demo_live.sqlite3"
OUTPUT_MP4 = TMP_DIR / "PCIC_演示视频_实操版.mp4"

WIDTH, HEIGHT = 1920, 1080
PORT = 8789
BASE_URL = f"http://127.0.0.1:{PORT}"
TTS_VOICE = "zh-CN-YunjianNeural"
TTS_RATE = "+26%"
SAMPLE_RATE = 44100
CHANNELS = 2
SAMPLE_WIDTH = 2  # 16-bit PCM


def strip_html_for_tts(html_text: str) -> str:
    text = re.sub(r"<[^>]+>", "", html_text or "").strip()
    if not text:
        return ""
    replacements = [
        ("380×380×280", "380乘380乘280"),
        ("370×370×270", "370乘370乘270"),
        ("380mm ≠ 第4页制造尺寸 370mm", "380毫米 不等于 第四页制造尺寸 370毫米"),
        ("380mm", "380毫米"),
        ("370mm", "370毫米"),
        ("¥5,916", "5916元"),
        ("¥5.75", "5.75元"),
        ("+13.59%", "百分之13.59"),
        ("100%", "百分之一百"),
        ("5/6", "6个中的5个"),
        ("V2.0 → V2.1", "V2.0 升级到 V2.1"),
        ("V1.0 到 V2.0", "V1.0 到 V2.0"),
        ("KT0469", "K T 0 4 6 9"),
        ("DWG-A", "图稿A"),
        ("DWG-B", "图稿B"),
        ("EXPIRED", "已失效状态"),
        ("TARGETED", "定向重审"),
        ("NLQ", "自然语言"),
        ("OPA", "O P A"),
        ("BOM", "B O M"),
        ("MES", "M E S"),
        ("SLA", "S L A"),
        ("HTTP 403", "403权限拒绝"),
        ("YL-RD4-001", "标准受控"),
        ("REAL-ECN-20261027-01", "合格证历史父单"),
        ("【", ""),
        ("】", ""),
        ("——", "，"),
    ]
    for old, new in replacements:
        text = text.replace(old, new)
    return re.sub(r"\s+", " ", text).strip()


LEGACY_SPOKEN_LIST = [
    "纸质变更单跑遍八个部门只是开始，真正让甬联头疼的，是签字后的忘换图与假报废！",
    "PCIC 生产变更智能协同系统，懂制度、懂样单、更懂甬联车间现场，感谢各位评委！",
    "看这张全员已签收的纸箱变更单：品质部王工点击 尝试品质结案，系统瞬间红灯拦截！",
    "车间首单仍错用旧图 DWG-A，批废 10 只旧箱只报废 6 只、未清差额 4 只，只隔离绝不能冒充完成！",
    "仓库补齐剩余 4 只过账凭证、生产部换上 DWG-B 并经品质验证闭环后，刷新查看门禁，",
    "三个 百分之一百 门禁瞬间全绿！点击 尝试品质结案，单据在同一事务内正式归档。",
    "点击 YL-RD4-001 电子签章单：自动生成带七方电子红章、首单凭证与防伪溯源的标准受控单，彻底取代纸质单！",
    "进入工作台：点击 新建 ECR / 返单变更，演示从 Excel / ERP 导出表一键结构化建单！",
    "无需人工逐项抄写纸质单！点击 导入 ERP 返单样表 KT0469 V2.1 或上传本地 Excel/CSV，",
    "18 项字段瞬间自动映射填充，并精准关联历史父单 合格证历史父单 (V2.0 升级到 V2.1)，人工确认即可建单！",
    "点击顶栏 对外脱敏 开关，客户名称、料号、单价与签名瞬间自动掩码！",
    "点开真实样单 《山泽纸箱变更》，进入 AI 评估 Copilot，一键触发缺漏与图纸校验！",
    "纸质单表头全空，AI 从刀模图补全 深圳山泽基业；更精准区分 第1页外尺寸 380毫米 不等于 第四页制造尺寸 370毫米！",
    "每项判断均披露置信度与条款引用，支持 一键采纳 / 修改 / 驳回手写，AI 只作参考，人掌最终决定权！",
    "四维风险 Copilot 量化纸箱涨价 百分之13.59、1200 只在制潜在呆滞 5916元，并匹配甬联现有 破裂强度试验机！",
    "再看《三拓增加合格证》：四方库存严格区分 确认零库存 与 留空待盘点，绝不把空白当 0 放行！",
    "顶栏切换为 财务部 · 孙光阳，实测驻场最新答疑的财务末位会签硬约束！",
    "前序 6 个必审部门还有 1 个未签完：财务部被后端锁定 前序 6个中的5个 已完成，无法提前同步会签！",
    "即便财务已签核，一旦上游采购部任巧利调整报价为 5.75元，财务意见自动变 已失效状态 强制重算！",
    "若工程部陈学文发起且涉客，一票否决后 退回原发起人并自动抄送业务部。",
    "开放规则 1 差分引擎：将费用承担改为客户承担并点击 预览 Diff，",
    "系统自动判定为 局部定向重审 ：仅重置业务部与财务部，保留工程与生产已过意见！",
    "切到 计划部 · 何巧玲，进入供应链与 MES 排产沙盘：沿山泽纸箱 BOM 双向追溯供应商与受影响工单。",
    "实时核算受影响工单齐套率，点击 模拟变更重排 触发甬联真实产线排程重算！",
    "直观对比 进口罗森泰串联机、高登成缆机 负荷变化与换线成本，支持计划部一键确认或回退！",
    "点击 版本追溯树：KT0469 从 V1.0 到 V2.0 一目了然，换业务员也能精准还原上次实际交付版。",
    "进入 NLQ 智能问答，点击高频问题，秒级输出变更次数、涨价风险与原始引用单据！",
    "最后打开 验收准则 / 案例对标，点击 验证 AI 结案拦截 现场实测 OPA 权限红线！",
    "后端直接返回 HTTP 403 并写入安全审计！八条固定准则全绿灯，四大标杆案例证据可查。",
]
LEGACY_CACHE_MAP = {
    re.sub(r"[^\w\u4e00-\u9fff]", "", s): s for s in LEGACY_SPOKEN_LIST
}


def synthesize_tts(html_text: str) -> tuple[Path | None, float, str]:
    spoken = strip_html_for_tts(html_text)
    if not spoken:
        return None, 0.0, ""
    TTS_DIR.mkdir(parents=True, exist_ok=True)
    # Match existing cached audio even after removing exclamation marks so audio stays 100% untouched
    norm_key = re.sub(r"[^\w\u4e00-\u9fff]", "", spoken)
    cache_spoken = LEGACY_CACHE_MAP.get(norm_key, spoken)
    digest = hashlib.md5(f"{TTS_VOICE}:{TTS_RATE}:{cache_spoken}".encode("utf-8")).hexdigest()[:14]
    mp3_path = TTS_DIR / f"tts_{digest}.mp3"
    if not mp3_path.exists() or mp3_path.stat().st_size < 256:
        for attempt in range(2):
            try:
                asyncio.run(edge_tts.Communicate(spoken, TTS_VOICE, rate=TTS_RATE).save(str(mp3_path)))
                break
            except Exception as err:
                if attempt == 1:
                    est_dur = round(max(2.2, min(6.5, len(spoken) * 0.145)), 2)
                    print(f"    [TTS Offline Fallback | {est_dur:.2f}s] {spoken}", flush=True)
                    return None, est_dur, spoken
                time.sleep(0.4)
    ffprobe_bin = shutil.which("ffprobe")
    assert ffprobe_bin
    out = subprocess.check_output(
        [
            ffprobe_bin, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(mp3_path),
        ],
        text=True,
    ).strip()
    dur = float(out) if out else 0.0
    return mp3_path, dur, spoken


def find_font(bold: bool = False) -> str:
    candidates = (
        [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\msyh.ttc"]
        if bold
        else [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc"]
    )
    for p in candidates:
        if os.path.exists(p):
            return p
    raise RuntimeError("No Chinese font found")


FONT_REG = find_font(False)
FONT_BOLD = find_font(True)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)


# =====================================================================
# 1. Backend Server & API Helper
# =====================================================================
def start_backend() -> tuple[uvicorn.Server, threading.Thread]:
    os.environ["PCIC_AI_PROVIDER"] = "deterministic"
    if DB_PATH.exists():
        DB_PATH.unlink()
    app = create_app(db_path=str(DB_PATH))
    config = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    import urllib.request

    for _ in range(60):
        try:
            with urllib.request.urlopen(f"{BASE_URL}/health", timeout=1) as resp:
                if resp.status == 200:
                    return server, thread
        except Exception:
            time.sleep(0.15)
    raise RuntimeError("Backend server failed to start")


def api_call(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    actor: str = "洪佳萍",
    dept: str = "业务部",
) -> tuple[int, Any]:
    import urllib.error
    import urllib.request

    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"X-Actor": quote(actor), "X-Department": quote(dept)}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{BASE_URL}{quote(path, safe='/:?=&._-')}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        return err.code, json.loads(raw) if raw else None


# =====================================================================
# 2. Injected Fake Cursor + Ripple + DOM Spotlight + HUD + Subtitles
# =====================================================================
INIT_SCRIPT = r"""
(() => {
  try { localStorage.setItem('pcic.theme', JSON.stringify('light')); } catch (e) {}
  if (document.documentElement) document.documentElement.dataset.theme = 'light';

  const ensureOverlay = () => {
    if (document.documentElement) document.documentElement.dataset.theme = 'light';
    if (!document.head || !document.body) return;
    if (document.getElementById('demo-layer')) return;
    const style = document.createElement('style');
    style.textContent = `
      #demo-layer { position: fixed; inset: 0; pointer-events: none; z-index: 999999; font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif; }
      #demo-cursor {
        position: fixed; left: 960px; top: 540px; width: 32px; height: 32px;
        transform: translate(-3px, -2px);
        filter: drop-shadow(0 4px 8px rgba(15, 23, 42, 0.35));
        transition: transform 0.08s ease;
        z-index: 1000005;
      }
      #demo-cursor.clicking { transform: translate(-3px, -2px) scale(0.84); }
      .demo-ripple {
        position: fixed; width: 18px; height: 18px; border-radius: 50%;
        border: 3px solid #0891b2; background: rgba(8, 145, 178, 0.25);
        transform: translate(-50%, -50%) scale(0.4); opacity: 1;
        animation: demoRipple 0.65s cubic-bezier(0.16, 1, 0.3, 1) forwards;
        z-index: 1000004;
      }
      @keyframes demoRipple {
        to { transform: translate(-50%, -50%) scale(3.8); opacity: 0; }
      }
      #demo-hud {
        position: fixed; left: 250px; top: 10px;
        display: flex; align-items: center; gap: 10px;
        padding: 4px 16px 4px 5px; border-radius: 999px;
        background: rgba(255, 255, 255, 0.94);
        border: 2px solid rgba(8, 145, 178, 0.78);
        box-shadow: 0 6px 20px rgba(15, 23, 42, 0.12);
        backdrop-filter: blur(8px);
        opacity: 0; transform: translateY(-6px);
        transition: opacity 0.25s ease, transform 0.25s ease;
        z-index: 1000002;
      }
      #demo-hud.show { opacity: 1; transform: translateY(0); }
      #demo-hud .tag {
        background: linear-gradient(135deg, #0891b2, #2563eb);
        color: #fff; font-weight: 700; font-size: 15px;
        padding: 4px 12px; border-radius: 999px; letter-spacing: 0.02em;
      }
      #demo-hud .desc { color: #0f172a; font-size: 15px; font-weight: 600; }

      #demo-sub-wrap {
        position: fixed; left: 0; right: 0; bottom: 26px;
        display: flex; justify-content: center;
        z-index: 1000003;
      }
      #demo-sub {
        max-width: 1620px; padding: 13px 34px; border-radius: 16px;
        background: rgba(15, 23, 42, 0.88);
        border: 2px solid rgba(56, 189, 248, 0.65);
        box-shadow: 0 12px 32px rgba(15, 23, 42, 0.28);
        color: #f8fafc; font-size: 27px; font-weight: 700; line-height: 1.38;
        letter-spacing: 0.02em; text-align: center;
        opacity: 0; transform: translateY(10px);
        transition: opacity 0.22s ease, transform 0.22s ease;
      }
      #demo-sub.show { opacity: 1; transform: translateY(0); }
      #demo-sub .hl { color: #38bdf8; }
      #demo-sub .hl-red { color: #fb7185; }
      #demo-sub .hl-green { color: #4ade80; }
      #demo-sub .hl-amber { color: #fbbf24; }

      #demo-spot {
        position: fixed; border-radius: 12px;
        border: 3px solid #0891b2;
        box-shadow: 0 0 0 5px rgba(8, 145, 178, 0.16), 0 10px 28px rgba(8, 145, 178, 0.18);
        opacity: 0; transition: opacity 0.08s ease;
        z-index: 1000001;
      }
      #demo-spot.show { opacity: 1; transition: opacity 0.16s ease; }
      #demo-spot-label {
        position: absolute; left: 0; top: -36px;
        padding: 5px 14px; border-radius: 8px;
        background: #0891b2; color: #fff;
        font-size: 16px; font-weight: 700; white-space: nowrap;
        box-shadow: 0 6px 16px rgba(15, 23, 42, 0.18);
      }
    `;
    document.head.appendChild(style);

    const layer = document.createElement('div');
    layer.id = 'demo-layer';
    layer.innerHTML = `
      <div id="demo-hud"><span class="tag" id="demo-hud-tag"></span><span class="desc" id="demo-hud-desc"></span></div>
      <div id="demo-spot"><div id="demo-spot-label"></div></div>
      <div id="demo-sub-wrap"><div id="demo-sub"></div></div>
      <div id="demo-cursor">
        <svg width="32" height="32" viewBox="0 0 28 28" fill="none">
          <path d="M4 2.5L23.5 13.8L14.5 15.8L18.2 23.2L14.6 25L10.9 17.5L5.2 22.8L4 2.5Z"
                fill="#0f172a" stroke="#ffffff" stroke-width="2.2" stroke-linejoin="round"/>
        </svg>
      </div>
    `;
    document.body.appendChild(layer);
  };

  window.addEventListener('DOMContentLoaded', ensureOverlay);
  setInterval(ensureOverlay, 300);

  window.__demoPos = { x: 960, y: 540 };
  window.__demoSetCursor = (x, y) => {
    ensureOverlay();
    window.__demoPos = { x, y };
    const el = document.getElementById('demo-cursor');
    if (el) { el.style.left = x + 'px'; el.style.top = y + 'px'; }
  };
  window.__demoClickEffect = (x, y) => {
    ensureOverlay();
    const cur = document.getElementById('demo-cursor');
    if (cur) { cur.classList.add('clicking'); setTimeout(() => cur.classList.remove('clicking'), 160); }
    const rip = document.createElement('div');
    rip.className = 'demo-ripple';
    rip.style.left = x + 'px';
    rip.style.top = y + 'px';
    document.getElementById('demo-layer').appendChild(rip);
    setTimeout(() => rip.remove(), 700);
  };
  window.__demoSetHud = (tag, desc) => {
    ensureOverlay();
    const hud = document.getElementById('demo-hud');
    if (!hud) return;
    if (!tag) { hud.classList.remove('show'); return; }
    document.getElementById('demo-hud-tag').textContent = tag;
    document.getElementById('demo-hud-desc').textContent = desc;
    hud.classList.add('show');
  };
  window.__demoSetSub = (htmlText) => {
    ensureOverlay();
    const sub = document.getElementById('demo-sub');
    if (!sub) return;
    if (!htmlText) { sub.classList.remove('show'); return; }
    sub.innerHTML = htmlText;
    sub.classList.add('show');
  };
  window.__demoSpotlightRect = (x, y, w, h, label, color) => {
    ensureOverlay();
    const spot = document.getElementById('demo-spot');
    const lbl = document.getElementById('demo-spot-label');
    if (!spot) return;
    const c = color || '#0891b2';
    spot.style.left = Math.max(8, x - 6) + 'px';
    spot.style.top = Math.max(8, y - 6) + 'px';
    spot.style.width = Math.min(window.innerWidth - 16, w + 12) + 'px';
    spot.style.height = Math.min(window.innerHeight - 130, h + 12) + 'px';
    spot.style.borderColor = c;
    spot.style.boxShadow = `0 0 0 5px ${c}28, 0 10px 28px ${c}30`;
    lbl.textContent = label || '';
    lbl.style.background = c;
    lbl.style.display = 'none';
    spot.classList.add('show');
  };
  window.__demoClearSpot = () => {
    const spot = document.getElementById('demo-spot');
    if (spot) spot.classList.remove('show');
  };
})();
"""


class DemoDirector:
    def __init__(self, page: Page, t0: float):
        self.page = page
        self.t0 = t0
        self.cx = 960.0
        self.cy = 540.0
        self.prev_sub_end = 0.0
        self.audio_timeline: list[tuple[float, Path, float, str]] = []

    def elapsed(self) -> float:
        return time.perf_counter() - self.t0

    def hud(self, tag: str, desc: str) -> None:
        self.page.evaluate("([t, d]) => window.__demoSetHud && window.__demoSetHud(t, d)", [tag, desc])

    def sub(self, html_text: str) -> None:
        self.clear_spot()
        # Ensure previous subtitle voiceover has completely finished before switching!
        if self.prev_sub_end > 0:
            rem = self.prev_sub_end + 0.22 - self.elapsed()
            if rem > 0.02:
                self.wait(rem)
        if not html_text:
            self.page.evaluate("(s) => window.__demoSetSub && window.__demoSetSub(s)", "")
            self.prev_sub_end = 0.0
            return
        mp3_path, dur, spoken = synthesize_tts(html_text)
        start_sec = self.elapsed()
        self.page.evaluate("(s) => window.__demoSetSub && window.__demoSetSub(s)", html_text)
        if mp3_path and dur > 0:
            self.prev_sub_end = start_sec + dur
            self.audio_timeline.append((start_sec, mp3_path, dur, spoken))
            print(f"    [TTS {start_sec:6.2f}s | {dur:4.2f}s] {spoken}", flush=True)
        else:
            self.prev_sub_end = start_sec + 1.5

    def clear_spot(self) -> None:
        self.page.evaluate("() => window.__demoClearSpot && window.__demoClearSpot()")

    def spotlight(self, selector: str, label: str, color: str = "#0891b2") -> None:
        loc = self.page.locator(selector).first
        if loc.count() == 0:
            return
        box = loc.bounding_box()
        if not box:
            return
        self.page.evaluate(
            "([x, y, w, h, l, c]) => window.__demoSpotlightRect && window.__demoSpotlightRect(x, y, w, h, l, c)",
            [box["x"], box["y"], box["width"], box["height"], label, color],
        )

    def scroll_to_element(self, selector: str, top_offset: int = 110, duration: float = 0.75) -> bool:
        target_y = self.page.evaluate(
            """([sel, offset]) => {
                const el = document.querySelector(sel);
                if (!el) return null;
                const r = el.getBoundingClientRect();
                return Math.max(0, window.scrollY + r.top - offset);
            }""",
            [selector, top_offset],
        )
        if target_y is None:
            return False
        self.smooth_scroll(int(target_y), duration=duration)
        self.wait(0.18)
        return True

    def spotlight_by_js(self, js_rect_expr: str, label: str, color: str = "#0891b2", scroll_offset: int | None = 130) -> bool:
        """Evaluate a JS function returning {x, y, w, h} in viewport coords, optionally scrolling it into view first."""
        if scroll_offset is not None:
            target_y = self.page.evaluate(
                f"""() => {{
                    const r = ({js_rect_expr})();
                    if (!r) return null;
                    return Math.max(0, window.scrollY + r.y - {scroll_offset});
                }}"""
            )
            if target_y is not None:
                self.smooth_scroll(int(target_y), duration=0.75)
                self.wait(0.18)
        rect = self.page.evaluate(f"() => ({js_rect_expr})()")
        if not rect:
            return False
        self.page.evaluate(
            "([x, y, w, h, l, c]) => window.__demoSpotlightRect && window.__demoSpotlightRect(x, y, w, h, l, c)",
            [rect["x"], rect["y"], rect["w"], rect["h"], label, color],
        )
        return True

    def spotlight_rect(self, x: int, y: int, w: int, h: int, label: str, color: str = "#0891b2") -> None:
        self.page.evaluate(
            "([x, y, w, h, l, c]) => window.__demoSpotlightRect && window.__demoSpotlightRect(x, y, w, h, l, c)",
            [x, y, w, h, label, color],
        )

    def wait(self, sec: float) -> None:
        self.page.wait_for_timeout(int(sec * 1000))

    def move_to(self, tx: float, ty: float, duration: float = 0.55) -> None:
        steps = max(12, int(duration * 45))
        sx, sy = self.cx, self.cy
        # Slight natural arc offset
        mx = (sx + tx) / 2.0 + (ty - sy) * 0.06
        my = (sy + ty) / 2.0 - (tx - sx) * 0.04
        dt_ms = max(8, int((duration * 1000) / steps))
        for i in range(1, steps + 1):
            t = i / steps
            # Cubic ease-in-out
            e = t * t * (3.0 - 2.0 * t)
            # Quadratic bezier
            x = (1 - e) ** 2 * sx + 2 * (1 - e) * e * mx + e**2 * tx
            y = (1 - e) ** 2 * sy + 2 * (1 - e) * e * my + e**2 * ty
            self.page.mouse.move(x, y)
            self.page.evaluate("([x, y]) => window.__demoSetCursor && window.__demoSetCursor(x, y)", [x, y])
            self.page.wait_for_timeout(dt_ms)
        self.cx, self.cy = tx, ty

    def click_selector(self, selector: str, move_sec: float = 0.55, hold_before: float = 0.16, hold_after: float = 0.45) -> bool:
        self.clear_spot()
        loc = self.page.locator(selector).first
        if loc.count() == 0:
            return False
        loc.scroll_into_view_if_needed()
        self.page.wait_for_timeout(120)
        box = loc.bounding_box()
        if not box:
            return False
        tx = box["x"] + box["width"] / 2.0
        ty = box["y"] + box["height"] / 2.0
        self.move_to(tx, ty, duration=move_sec)
        self.wait(hold_before)
        self.page.evaluate("([x, y]) => window.__demoClickEffect && window.__demoClickEffect(x, y)", [tx, ty])
        self.page.mouse.click(tx, ty)
        self.wait(hold_after)
        return True

    def smooth_scroll(self, target_y: int, duration: float = 0.85) -> None:
        self.clear_spot()
        start_y = self.page.evaluate("() => window.scrollY")
        steps = max(16, int(duration * 40))
        dt_ms = max(10, int((duration * 1000) / steps))
        for i in range(1, steps + 1):
            t = i / steps
            e = t * t * (3.0 - 2.0 * t)
            y = start_y + (target_y - start_y) * e
            self.page.evaluate(f"window.scrollTo(0, {y:.1f})")
            self.page.wait_for_timeout(dt_ms)

    def switch_role(self, role_index: int) -> None:
        """Click top-right role button and choose role by index in ROLES list."""
        self.click_selector('[data-act="role"]', move_sec=0.45, hold_before=0.12, hold_after=0.35)
        self.click_selector(f'[data-role="{role_index}"]', move_sec=0.42, hold_before=0.15, hold_after=0.55)

    def type_text(self, selector: str, text: str, char_delay: float = 0.04) -> bool:
        """Click an input/textarea with the fake cursor and visibly type text character by character."""
        if not self.click_selector(selector, move_sec=0.45, hold_before=0.12, hold_after=0.18):
            return False
        self.page.keyboard.press("Control+a")
        self.page.keyboard.press("Backspace")
        for ch in text:
            self.page.keyboard.type(ch)
            self.wait(char_delay)
        self.wait(0.3)
        return True


# =====================================================================
# 3. Daytime Title & Outro Cards -> Short MP4 clips
# =====================================================================
def make_card_mp4(img_path: Path, mp4_path: Path, duration: float, sub_text: str) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    assert ffmpeg_bin
    mp3_path, tts_dur, spoken = synthesize_tts(sub_text)
    actual_dur = round(max(duration, tts_dur + 0.75), 2)
    print(f"  [Card TTS | {tts_dur:4.2f}s -> clip {actual_dur:4.2f}s] {spoken}", flush=True)

    # Draw subtitle onto card directly for crisp consistency
    img = Image.open(img_path).convert("RGBA")
    draw = ImageDraw.Draw(img)
    f_sub = font(28, bold=True)
    tw = int(draw.textlength(sub_text, font=f_sub))
    box_w = min(WIDTH - 120, tw + 72)
    bx1 = (WIDTH - box_w) // 2
    by2 = HEIGHT - 32
    by1 = by2 - 62
    draw.rounded_rectangle([bx1, by1, bx1 + box_w, by2], radius=16, fill=(15, 23, 42, 228), outline=(56, 189, 248, 175), width=2)
    draw.text(((WIDTH - tw) // 2, by1 + 12), sub_text, font=f_sub, fill=(248, 250, 252, 255))
    framed = img_path.with_name(img_path.stem + "_sub.png")
    img.convert("RGB").save(framed)

    cmd = [
        ffmpeg_bin, "-y",
        "-loop", "1", "-i", str(framed),
    ]
    if mp3_path:
        cmd.extend(["-i", str(mp3_path)])
    cmd.extend([
        "-t", str(actual_dur),
        "-vf", f"scale={WIDTH}:{HEIGHT},fps=30,fade=t=in:st=0:d=0.45,fade=t=out:st={actual_dur-0.45:.2f}:d=0.45",
    ])
    if mp3_path:
        cmd.extend(["-af", "adelay=250|250,apad", "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS)])
    cmd.extend([
        "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
        str(mp4_path),
    ])
    subprocess.run(
        cmd,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def make_title_card(path: Path) -> None:
    img = Image.new("RGB", (WIDTH, HEIGHT), (242, 246, 252))
    draw = ImageDraw.Draw(img)
    for x in range(0, WIDTH, 48):
        draw.line([(x, 0), (x, HEIGHT)], fill=(228, 235, 246), width=1)
    for y in range(0, HEIGHT, 48):
        draw.line([(0, y), (WIDTH, y)], fill=(228, 235, 246), width=1)
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.ellipse((1360, -180, 2120, 580), fill=(8, 145, 178, 24))
    od.ellipse((-220, 560, 520, 1280), fill=(37, 99, 235, 22))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, WIDTH, 10], fill=(8, 145, 178))
    draw.rectangle([WIDTH // 2, 0, WIDTH, 10], fill=(37, 99, 235))
    draw.rounded_rectangle([140, 118, 920, 172], radius=27, fill=(224, 242, 254), outline=(8, 145, 178), width=2)
    draw.text((172, 130), "溪数坊第八期 Hello Hackathon · 慈溪市甬联电子有限公司真实业务赛题", font=font(24, bold=True), fill=(14, 116, 144))
    draw.text((140, 220), "PCIC · 生产变更智能协同系统", font=font(80, bold=True), fill=(15, 23, 42))
    draw.text((140, 326), "Production Change Intelligent Collaboration System", font=font(30, bold=False), fill=(71, 85, 105))
    draw.rectangle([140, 392, 520, 398], fill=(8, 145, 178))
    draw.rounded_rectangle([140, 442, 1780, 668], radius=20, fill=(255, 255, 255), outline=(203, 213, 225), width=2)
    draw.rectangle([140, 442, 152, 668], fill=(37, 99, 235))
    draw.text((190, 472), "把甬联企业理念「以客为尊 · 以人为本 · 共同发展」落成车间可验证的硬约束：", font=font(28, bold=True), fill=(30, 64, 175))
    pillars = [
        ("质量为本", "首张适用工单精准用对版本", (8, 145, 178)),
        ("0 缺陷", "错版与假报废主动阻断纠偏", (225, 29, 72)),
        ("长期客户", "返单换人也能还原历史交付版", (22, 163, 74)),
    ]
    for idx, (head, desc, col) in enumerate(pillars):
        x0, y0 = 190 + idx * 525, 532
        draw.rounded_rectangle([x0, y0, x0 + 495, y0 + 104], radius=14, fill=(248, 250, 252), outline=col, width=2)
        draw.text((x0 + 24, y0 + 16), head, font=font(30, bold=True), fill=col)
        draw.text((x0 + 24, y0 + 58), desc, font=font(22, bold=False), fill=(51, 65, 85))
    cx = 140
    for text in ("制度基线：YL-SL3-001 D/0", "数字表单：YL-RD4-001 A", "100% 真实 PDF 样单驱动", "8 条固定验收准则全绿灯"):
        tw = int(draw.textlength(text, font=font(22, bold=True)))
        draw.rounded_rectangle([cx, 720, cx + tw + 44, 770], radius=12, fill=(255, 255, 255), outline=(148, 163, 184), width=1)
        draw.text((cx + 22, 731), text, font=font(22, bold=True), fill=(51, 65, 85))
        cx += tw + 64
    img.save(path)


def make_outro_card(path: Path) -> None:
    img = Image.new("RGB", (WIDTH, HEIGHT), (242, 246, 252))
    draw = ImageDraw.Draw(img)
    for x in range(0, WIDTH, 48):
        draw.line([(x, 0), (x, HEIGHT)], fill=(228, 235, 246), width=1)
    for y in range(0, HEIGHT, 48):
        draw.line([(0, y), (WIDTH, y)], fill=(228, 235, 246), width=1)
    draw.rectangle([0, 0, WIDTH, 10], fill=(22, 163, 74))
    draw.rectangle([WIDTH // 2, 0, WIDTH, 10], fill=(8, 145, 178))
    title = "PCIC · 生产变更智能协同系统"
    draw.text(((WIDTH - draw.textlength(title, font=font(76, bold=True))) / 2, 220), title, font=font(76, bold=True), fill=(15, 23, 42))
    sub = "懂制度（YL-SL3-001） · 懂样单（380外尺寸 vs 370制造尺寸） · 更懂甬联车间现场"
    draw.text(((WIDTH - draw.textlength(sub, font=font(32, bold=True))) / 2, 330), sub, font=font(32, bold=True), fill=(8, 145, 178))
    cards = [
        ("第一层 · 流程基线", "7 阶段状态机 · 一票否决\n财务末位会签 · 三个 100% 门禁"),
        ("第二层 · 可解释 AI", "尺寸防呆 · 新旧料动态供求\n手打“通过” · 禁用一键采纳 · OPA 403"),
        ("第三层 · 追溯配置", "原单三栏留存 · 返单版本树\n一键脱敏 · 手打提问 NLQ"),
        ("延伸闭环 · +10 分", "BOM 传导 · 工单齐套率\n罗森泰/高登产线重排与回退"),
    ]
    for i, (h, b) in enumerate(cards):
        x0, y0 = 130 + i * 425, 440
        draw.rounded_rectangle([x0, y0, x0 + 395, y0 + 210], radius=16, fill=(255, 255, 255), outline=(203, 213, 225), width=2)
        draw.rectangle([x0, y0, x0 + 395, y0 + 8], fill=(8, 145, 178) if i % 2 == 0 else (37, 99, 235))
        draw.text((x0 + 24, y0 + 34), h, font=font(26, bold=True), fill=(15, 23, 42))
        draw.multiline_text((x0 + 24, y0 + 86), b, font=font(21), fill=(71, 85, 105), spacing=10)
    thanks = "质量为本 · 0 缺陷 · 长期客户 —— 感谢各位评委审阅"
    draw.text(((WIDTH - draw.textlength(thanks, font=font(34, bold=True))) / 2, 720), thanks, font=font(34, bold=True), fill=(22, 163, 74))
    img.save(path)


def ensure_title_outro_cards() -> tuple[Path, Path]:
    intro_png = TMP_DIR / "intro_day.png"
    outro_png = TMP_DIR / "outro_day.png"
    make_title_card(intro_png)
    make_outro_card(outro_png)

    intro_mp4 = TMP_DIR / "intro.mp4"
    outro_mp4 = TMP_DIR / "outro.mp4"
    make_card_mp4(
        intro_png,
        intro_mp4,
        3.6,
        "纸质变更单跑遍八个部门只是开始，签后忘换图、假报废才是甬联最头疼的现场问题。",
    )
    make_card_mp4(
        outro_png,
        outro_mp4,
        3.6,
        "PCIC 生产变更智能协同系统，懂制度、懂样单、更懂甬联车间，感谢各位评委。",
    )
    return intro_mp4, outro_mp4


# =====================================================================
# 4. Live Interactive Browser Recording Script
# =====================================================================
def record_live_demo() -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for f in RAW_DIR.glob("*.webm"):
        f.unlink()

    # Pre-seed the two extra demo ECNs needed for Finance-Locked & Non-Sales Veto scenes (with 小X actors)
    api_call(
        "POST",
        "/api/ecns",
        {
            "ecn_id": "DEMO-FINANCE-SERIAL",
            "customer_name": "深圳山泽基业科技有限公司",
            "product_code": "YL-CAT6-SZ380",
            "customer_part_no": "SAMZHE-BOX-380",
            "change_trigger": "客户要求",
            "change_types": ["包装", "物料"],
            "before_change": "旧版五层瓦楞纸箱 4.93元/只",
            "after_change": "高硬度环保纸箱 5.60元/只，单价上调",
            "changed_material_codes": ["BOX-SZ-380"],
            "price_handling": "维持原价",
            "cost_bearer": "客户不承担",
        },
        actor="小洪",
        dept="业务部",
    )
    api_call("POST", "/api/ecns/DEMO-FINANCE-SERIAL/submit", actor="小洪", dept="业务部")
    for dept_n, act_n in [("工程部", "小陈"), ("业务部", "小洪"), ("计划部", "小何"), ("生产部", "小胡"), ("品质部", "小王")]:
        api_call("POST", f"/api/ecns/DEMO-FINANCE-SERIAL/reviews/{dept_n}", {"approved": True, "opinion": "同意"}, actor=act_n, dept=dept_n)

    api_call(
        "POST",
        "/api/ecns",
        {
            "ecn_id": "DEMO-ENG-VETO-R1",
            "customer_name": "三拓科技",
            "product_code": "KT0469",
            "customer_part_no": "KT0469-ST",
            "change_trigger": "试产异常",
            "change_types": ["包装", "标贴"],
            "before_change": "旧版合格证贴标位置",
            "after_change": "优化合格证覆膜贴标工艺，防止运输磨损",
            "price_handling": "维持原价",
            "cost_bearer": "客户不承担",
        },
        actor="小陈",
        dept="工程部",
    )
    api_call("POST", "/api/ecns/DEMO-ENG-VETO-R1/submit", actor="小陈", dept="工程部")
    api_call("POST", "/api/ecns/DEMO-ENG-VETO-R1/reviews/工程部", {"approved": True, "opinion": "工艺可行"}, actor="小陈", dept="工程部")
    api_call("POST", "/api/ecns/DEMO-ENG-VETO-R1/reviews/生产部", {"approved": True, "opinion": "工模满足"}, actor="小胡", dept="生产部")
    api_call("POST", "/api/ecns/DEMO-ENG-VETO-R1/reviews/业务部", {"approved": False, "opinion": "费用承担需改为客户承担后再议"}, actor="小洪", dept="业务部")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            record_video_dir=str(RAW_DIR),
            record_video_size={"width": WIDTH, "height": HEIGHT},
        )
        context.add_init_script(INIT_SCRIPT)
        page = context.new_page()
        t0 = time.perf_counter()
        d = DemoDirector(page, t0)

        # Boot straight into Daytime Light Mode as 业务部·小洪 on Dashboard (Scene 1-1)
        page.goto(f"{BASE_URL}/#/", wait_until="networkidle")
        page.evaluate("localStorage.setItem('pcic.role', JSON.stringify({ dept: '业务部', actor: '小洪' }));")
        page.reload(wait_until="networkidle")
        d.wait(0.6)

        # ==============================================================
        # 第一幕（3×3 之第 1 组）：建单、原单三栏留存与清醒 AI 复核
        # ==============================================================
        print("  [ACT 1 · 1-1] 业务部·小洪专属工作台 + ERP/Excel 导入 + 原单三栏对照 + 脱敏", flush=True)
        d.hud("第一幕 1-1 · 建单与原单留存", "业务部·小洪专属视图 · ERP一键导入 · 原单 vs AI vs 人工三栏对照")
        d.sub('登录 <span class="hl">业务部 · 小洪</span>，工作台与权限视图按部门动态隔离。点击新建，一键导入 ERP 返单表。')
        d.click_selector('[data-act="create"]', move_sec=0.45, hold_before=0.12, hold_after=0.6)
        d.click_selector('[data-import-preset="erp-repeat-xlsx"]', move_sec=0.45, hold_before=0.12, hold_after=0.9)
        d.sub('18 项字段秒填，返单校验兼容老品首次无父单与派生型号；点击关闭，核查真实样单的原单留存。')
        d.click_selector('.modal-h [data-close]', move_sec=0.4, hold_before=0.1, hold_after=0.4)

        d.click_selector('a[href="#/ecn/REAL-ECN-20261007-02"]', move_sec=0.45, hold_before=0.1, hold_after=0.7)
        d.spotlight_by_js(
            """() => {
                const card = [...document.querySelectorAll('.card')].find(c => c.textContent.includes('原单原始数据留存'));
                if (!card) return null;
                const r = card.getBoundingClientRect();
                return { x: r.left, y: r.top, w: r.width, h: Math.min(r.height, 480) };
            }""",
            "原单快照 (source_evidence) vs AI 参考 vs 人工生效值三栏隔离",
            "#0891b2",
            scroll_offset=120,
        )
        d.sub('系统三栏分存 <span class="hl">原单快照、AI 提取参考与人工生效值</span>；点击顶栏脱敏，敏感信息自动掩码。')
        d.wait(1.0)
        d.clear_spot()
        d.click_selector("#desens", move_sec=0.35, hold_before=0.1, hold_after=0.6)
        d.click_selector("#desens", move_sec=0.3, hold_before=0.08, hold_after=0.3)

        print("  [ACT 1 · 1-2] 山泽纸箱 380/370 防呆 + 新旧料供求动态顺序 + 合格证库存三态", flush=True)
        d.hud("第一幕 1-2 · 样单防呆与动态供求", "380外尺寸 ≠ 370制造尺寸 · 新旧料供求比对动态调整切换顺序")
        d.click_selector('[data-tab="ai"]', move_sec=0.35, hold_before=0.08, hold_after=0.4)
        d.click_selector('[data-gen="validation"]', move_sec=0.35, hold_before=0.1, hold_after=0.6)
        d.sub('AI 精准区分 <span class="hl-amber">第1页外尺寸 380mm ≠ 第4页制造尺寸 370mm</span>，并比对新旧料供求动态排序，锁定首张适用工单。')
        d.spotlight_by_js(
            """() => {
                const items = [...document.querySelectorAll('.warn-item')].filter(el =>
                    el.textContent.includes('CARTON_DIMENSION_ATTRIBUTES') || el.textContent.includes('UNRECONCILED_STOCK')
                );
                if (!items.length) return null;
                const rects = items.map(el => el.getBoundingClientRect());
                const x1 = Math.min(...rects.map(r => r.left));
                const y1 = Math.min(...rects.map(r => r.top));
                const x2 = Math.max(...rects.map(r => r.right));
                const y2 = Math.max(...rects.map(r => r.bottom));
                return { x: x1, y: y1, w: x2 - x1, h: y2 - y1 };
            }""",
            "外尺寸 380 vs 制造尺寸 370 防呆 + 95未清点20线边核查",
            "#0891b2",
            scroll_offset=180,
        )
        d.wait(1.0)
        d.spotlight_by_js(
            """() => {
                const el = [...document.querySelectorAll('.callout')].find(c => c.textContent.includes('推荐策略'));
                if (!el) return null;
                const r = el.getBoundingClientRect();
                return { x: r.left, y: r.top, w: r.width, h: r.height };
            }""",
            "新旧料供求分析：不足时自动先采新料再停旧料，并绑定首张适用工单",
            "#2563eb",
            scroll_offset=200,
        )
        d.wait(1.0)
        d.clear_spot()

        print("  [ACT 1 · 1-3] 禁用一键采纳 + 真人打字敲入“通过”完成清醒复核 + 四维 Copilot", flush=True)
        d.hud("第一幕 1-3 · 责任在人（禁一键采纳）", "取消无脑一键采纳 · 须由员工在清醒状态下手工打字输入“通过”")
        d.scroll_to_element('[data-decide="validation:MODIFY"]', top_offset=460, duration=0.45)
        d.sub('界面 <span class="hl-red">已取消一键采纳</span>！小洪打开核对弹窗，必须手工键盘打出 <span class="hl-green">“通过”</span> 字样，确保清醒决策、责任在人。')
        d.click_selector('[data-decide="validation:MODIFY"]', move_sec=0.35, hold_before=0.1, hold_after=0.45)
        d.type_text('.modal textarea[name="opinion"]', "已核对原单刀模图与料号，复核通过", char_delay=0.032)
        d.click_selector('.modal button[type="submit"]', move_sec=0.35, hold_before=0.08, hold_after=0.6)

        d.scroll_to_element('[data-gen="copilot"]', top_offset=220, duration=0.45)
        d.click_selector('[data-gen="copilot"]', move_sec=0.35, hold_before=0.08, hold_after=0.6)
        d.sub('四维风险量化纸箱涨价 <span class="hl-red">+13.59%</span>、呆滞 <span class="hl-amber">¥5,916</span>，并匹配甬联现有 <span class="hl-green">破裂强度试验机</span>。')
        d.spotlight_by_js(
            """() => {
                const btn = document.querySelector('[data-gen="copilot"]');
                const panel = btn ? btn.closest('.ai-panel') : null;
                const grid = panel ? panel.querySelector('.grid.g4') : null;
                if (!grid) return null;
                const r = grid.getBoundingClientRect();
                return { x: r.left, y: r.top, w: r.width, h: r.height };
            }""",
            "四维风险量化：交期 · 成本 · 破裂强度试验机 · 齐套",
            "#7c3aed",
            scroll_offset=160,
        )
        d.wait(1.0)
        d.clear_spot()

        # ==============================================================
        # 第二幕（3×3 之第 2 组）：部门差异化权限界面与开放规则 1、2
        # ==============================================================
        print("  [ACT 2 · 2-1] 切换小任/小孙展示部门专属界面 + 财务末位会签锁", flush=True)
        d.hud("第二幕 2-1 · 部门权限差异界面", "不同部门登录看到不同待办、专属按钮与专属表单 · 财务末位锁")
        d.sub('切换角色到 <span class="hl">采购部 · 小任</span>，仅采购行亮起操作按钮；再切到 <span class="hl">财务部 · 小孙</span>，界面与权限随即隔离变化。')
        page.goto(f"{BASE_URL}/#/ecn/DEMO-FINANCE-SERIAL/review", wait_until="networkidle")
        page.evaluate("window.scrollTo(0, 0)")
        d.switch_role(3)  # 采购部·小任
        d.wait(0.8)
        d.switch_role(6)  # 财务部·小孙
        d.sub('前序 6 个必审还有 1 个未签完：财务部被后端锁定 <span class="hl-amber">前序 5/6 已完成</span>，无法提前同步会签。')
        d.spotlight_by_js(
            """() => {
                const row = [...document.querySelectorAll('table.tbl tbody tr')].find(tr => tr.textContent.includes('财务部'));
                if (!row) return null;
                const r = row.getBoundingClientRect();
                return { x: r.left, y: r.top, w: r.width, h: r.height };
            }""",
            "财务末位核算节点锁：前序未全部通过前不可点同意",
            "#ea580c",
            scroll_offset=340,
        )
        d.wait(1.0)
        d.clear_spot()

        print("  [ACT 2 · 2-2] 采购改价触发财务 EXPIRED + 工程小陈否决退回与商务局部重审", flush=True)
        d.hud("第二幕 2-2 · 改价失效与局部重审", "采购重报价 → 财务 EXPIRED 重算 · 非销售否决退回抄送 · 局部定向重审")
        api_call("POST", "/api/ecns/REAL-ECN-20261007-02/submit", actor="小洪", dept="业务部")
        api_call("POST", "/api/ecns/REAL-ECN-20261007-02/reviews/财务部", {"approved": True, "opinion": "按5.60元核算通过", "details": {"cost_satisfied": True}}, actor="小孙", dept="财务部")
        api_call(
            "POST",
            "/api/ecns/REAL-ECN-20261007-02/reviews/采购部",
            {"approved": True, "opinion": "三松包装二次议价更新为 5.75 元/只", "details": {"material_status": "材料重新报价", "original_price": 4.93, "current_price": 5.75}},
            actor="小任",
            dept="采购部",
        )
        page.goto(f"{BASE_URL}/#/ecn/REAL-ECN-20261007-02/review", wait_until="networkidle")
        page.evaluate("window.scrollTo(0, 0)")
        d.wait(0.45)
        d.sub('一旦采购小任改价为 <span class="hl-red">¥5.75</span>，财务已签意见自动变 <span class="hl-amber">EXPIRED</span> 强制重算！')
        d.spotlight_by_js(
            """() => {
                const row = [...document.querySelectorAll('table.tbl tbody tr')].find(tr => tr.textContent.includes('财务部'));
                if (!row) return null;
                const r = row.getBoundingClientRect();
                return { x: r.left, y: r.top, w: r.width, h: r.height };
            }""",
            "上游改价自动触发财务 EXPIRED 失效并留痕",
            "#ea580c",
            scroll_offset=340,
        )
        d.wait(1.0)
        d.clear_spot()

        page.goto(f"{BASE_URL}/#/ecn/DEMO-ENG-VETO-R1/rules", wait_until="networkidle")
        page.evaluate("window.scrollTo(0, 0)")
        d.wait(0.45)
        d.sub('工程小陈发起涉客单被否决后，退回小陈并抄送业务；仅改商务条款触发 <span class="hl-amber">局部定向重审 (TARGETED)</span>。')
        d.click_selector('#resub select[name="cost_bearer"]', move_sec=0.35, hold_before=0.08, hold_after=0.1)
        page.select_option('#resub select[name="cost_bearer"]', "客户承担")
        d.click_selector('[data-act="r1-preview"]', move_sec=0.35, hold_before=0.08, hold_after=0.5)
        d.spotlight("#r1-result", "仅重置业务与财务部，保留工程与生产已过意见", "#d97706")
        d.wait(1.0)
        d.clear_spot()

        print("  [ACT 2 · 2-3] 三种业务时钟 + SLA 升级到对应的变更总负责人", flush=True)
        d.hud("第二幕 2-3 · 三段时钟与精准升级", "旧料自然消耗期不计逾期 · SLA 超时精准上升到变更总负责人")
        page.goto(f"{BASE_URL}/#/ecn/DEMO-FINANCE-SERIAL/rules", wait_until="networkidle")
        page.evaluate("window.scrollTo(0, 0)")
        d.wait(0.45)
        d.scroll_to_element('#sla-form', top_offset=420, duration=0.45)
        d.type_text('#sla-form input[name="hours"]', "50", char_delay=0.04)
        d.click_selector('#sla-form button[type="submit"]', move_sec=0.35, hold_before=0.08, hold_after=0.6)
        d.sub('系统严格区分审批、旧料消耗与执行时钟；超时二倍后，精准升级至 <span class="hl">对应的变更总负责人</span>，而非盲目推给副总。')
        d.spotlight_by_js(
            """() => {
                const sec = [...document.querySelectorAll('section.card')].find(s => s.textContent.includes('规则 2'));
                if (!sec) return null;
                const r = sec.getBoundingClientRect();
                return { x: r.left, y: r.top, w: r.width, h: Math.min(r.height, 440) };
            }""",
            "三段时钟分离 + 升级到变更总负责人（对应业务线负责人）",
            "#0891b2",
            scroll_offset=120,
        )
        d.wait(1.1)
        d.clear_spot()

        # ==============================================================
        # 第三幕（3×3 之第 3 组）：三个 100% 门禁、+10 分排产沙盘与打字提问 NLQ
        # ==============================================================
        print("  [ACT 3 · 3-1] 品质部小王专属结案门禁：红灯拦截 → 凭证核平 → 绿灯归档 + 红章单", flush=True)
        d.hud("第三幕 3-1 · 三个 100% 结案门禁", "错用旧图 DWG-A 与报废差 4 只硬阻断 → 补齐凭证绿灯归档")
        page.goto(f"{BASE_URL}/#/ecn/DEMO-ECN-CARTON-EXECUTION/exec", wait_until="networkidle")
        page.evaluate("window.scrollTo(0, 0)")
        d.switch_role(5)  # 品质部·小王
        d.sub('切到 <span class="hl">品质部 · 小王</span> 专属界面，点击尝试结案——首单错用 <span class="hl-red">DWG-A</span> 且批废 10 只差 4 只，瞬间红灯阻断！')
        d.click_selector('[data-act="close-exec"]', move_sec=0.35, hold_before=0.1, hold_after=0.6)
        d.spotlight(".gates", "铁证阻断：错用 DWG-A + 批废 10 只仅过账 6 只差 4 只", "#e11d48")
        d.wait(1.0)
        d.clear_spot()

        # Rectify via API: Warehouse 小苏 finishes remaining 4, Production 小胡 switches to DWG-B, Quality 小王 resolves
        api_call(
            "PUT",
            "/api/ecns/DEMO-ECN-CARTON-EXECUTION/dispositions/material_warehouse.stock_qty",
            {"status": "DISPOSED_COMPLETED", "completed_qty": 10, "voucher_no": "DEMO-SCRAP-010"},
            actor="小苏",
            dept="仓库",
        )
        api_call(
            "POST",
            "/api/ecns/DEMO-ECN-CARTON-EXECUTION/signoffs/生产",
            {
                "execution_feedback": "已纠正换版，首张工单按新版图稿 DWG-B 生产",
                "execution_evidence": {"work_order": "DEMO-WO-001", "actual_version": "DWG-B", "voucher_no": "FIRST-ARTICLE-001"},
            },
            actor="小胡",
            dept="生产部",
        )
        _, demo_data = api_call("GET", "/api/ecns/DEMO-ECN-CARTON-EXECUTION")
        for issue_id, issue in (demo_data.get("issues") or {}).items():
            if issue.get("status") != "RESOLVED":
                api_call(
                    "POST",
                    f"/api/ecns/DEMO-ECN-CARTON-EXECUTION/issues/{issue_id}/resolve",
                    {"resolution": "品质部小王现场复核首检 FIRST-ARTICLE-001 合格，确认切换 DWG-B"},
                    actor="小王",
                    dept="品质部",
                )
        api_call("POST", "/api/ecns/DEMO-ECN-CARTON-EXECUTION/effective", {"condition_value": "DEMO-WO-001"}, actor="小何", dept="计划部")

        d.click_selector('[data-act="reload"]', move_sec=0.35, hold_before=0.08, hold_after=0.5)
        d.sub('补齐 4 只过账凭证与 <span class="hl-green">DWG-B</span> 首检后三门禁全绿！点击结案，弹出 <span class="hl">标准电子签章单</span>。')
        d.click_selector('[data-act="close-exec"]', move_sec=0.35, hold_before=0.08, hold_after=0.6)
        d.click_selector('[data-act="print-form"]', move_sec=0.35, hold_before=0.08, hold_after=0.7)
        d.spotlight("#yl-printable-sheet", "《YL-RD4-001 A》受控电子签章归档单 · 彻底取代纸质跑签", "#16a34a")
        d.wait(1.0)
        d.clear_spot()
        d.click_selector('.modal-h [data-close]', move_sec=0.35, hold_before=0.08, hold_after=0.3)

        print("  [ACT 3 · 3-2] 计划部小何专属 +10 分延伸闭环：BOM 传导 → 齐套 → 罗森泰产线重排", flush=True)
        d.hud("第三幕 3-2 · +10 分延伸闭环", "计划部·小何专属沙盘：BOM 双向传导 → 工单齐套 → 罗森泰/高登重排与回退")
        d.switch_role(2)  # 计划部·小何
        d.click_selector('a[href="#/supply"]', move_sec=0.35, hold_before=0.08, hold_after=0.6)
        d.sub('切到 <span class="hl">计划部 · 小何</span>，沿山泽纸箱 BOM 向上查三松包装 PO、向下穿到交付批次并重算齐套率。')
        d.spotlight(".graph-wrap", "三松包装 → BOX-SZ-380 → 成品 YL-CAT6-SZ380 → 客户交付批次", "#2563eb")
        d.wait(1.0)
        d.clear_spot()
        d.smooth_scroll(620, duration=0.45)
        d.click_selector('[data-sb="simulate"]', move_sec=0.35, hold_before=0.08, hold_after=0.6)
        d.smooth_scroll(940, duration=0.45)
        d.sub('联动 <span class="hl">进口罗森泰串联机、高登成缆机</span> 重算延期单与换线成本，计划部可一键确认或回退。')
        d.spotlight(".gantt", "甬联真实产线甘特图（虚线=重排前，实色=重排后）", "#2563eb")
        d.wait(1.1)
        d.clear_spot()

        print("  [ACT 3 · 3-3] 真人键盘打字提问 NLQ 自然语言助手 + 八条验收准则 OPA 403 实测", flush=True)
        d.hud("第三幕 3-3 · 打字提问 NLQ & OPA 403", "手打自然语言查版本历史 · 现场实测 AI 结案 HTTP 403 拦截")
        d.click_selector('a[href="#/nlq"]', move_sec=0.35, hold_before=0.08, hold_after=0.45)
        d.sub('进入自然语言问答，直接键盘输入：<span class="hl">查一下KT0469近半年改过几次、改了什么</span>，秒级出答案与引用单据！')
        d.type_text('#ask input[name="q"]', "查一下KT0469近半年改过几次、改了什么", char_delay=0.03)
        d.click_selector('#ask button[type="submit"]', move_sec=0.35, hold_before=0.08, hold_after=1.0)

        d.click_selector('a[href="#/acceptance"]', move_sec=0.35, hold_before=0.08, hold_after=0.5)
        d.sub('最后实测 <span class="hl-red">【验证 AI 结案拦截】</span>：服务端返回 <span class="hl-green">HTTP 403</span> 并写入安全审计，八条准则全绿灯！')
        d.click_selector('[data-act="probe"]', move_sec=0.35, hold_before=0.08, hold_after=0.9)
        d.smooth_scroll(620, duration=0.45)
        d.wait(1.0)
        d.clear_spot()
        d.sub("")
        d.hud("", "")
        d.wait(0.35)

        video_path = Path(page.video.path())
        total_elapsed = d.elapsed()
        context.close()
        browser.close()
        return video_path, d.audio_timeline, total_elapsed


def prewarm_all_tts() -> None:
    """Pre-generate and cache all subtitle TTS audio clips before launching Playwright so recording has zero network wait."""
    src = Path(__file__).read_text(encoding="utf-8")
    subs = re.findall(r"d\.sub\('([^']+)'\)", src)
    print(f"  [TTS Prewarm] Caching {len(subs)} subtitle voiceover segments ({TTS_VOICE}, rate={TTS_RATE})...", flush=True)
    for idx, s in enumerate(subs, 1):
        _, dur, spoken = synthesize_tts(s)
        print(f"    [{idx:02d}/{len(subs):02d}] ({dur:4.2f}s) {spoken}", flush=True)


def build_live_wav(audio_timeline: list[tuple[float, Path, float, str]], total_duration_sec: float, wav_path: Path) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    assert ffmpeg_bin
    frame_bytes = CHANNELS * SAMPLE_WIDTH  # 4 bytes per stereo 16-bit frame
    max_end = max([start + dur for start, _, dur, _ in audio_timeline], default=0.0)
    total_sec = max(total_duration_sec + 1.0, max_end + 1.0)
    total_frames = int(math.ceil(total_sec * SAMPLE_RATE))
    master_pcm = bytearray(total_frames * frame_bytes)

    for start_sec, mp3_path, dur, _ in audio_timeline:
        raw_pcm = subprocess.check_output(
            [
                ffmpeg_bin, "-v", "error",
                "-i", str(mp3_path),
                "-f", "s16le", "-acodec", "pcm_s16le",
                "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS),
                "-",
            ]
        )
        offset_frame = max(0, int(start_sec * SAMPLE_RATE))
        byte_start = offset_frame * frame_bytes
        byte_end = min(len(master_pcm), byte_start + len(raw_pcm))
        if byte_end > byte_start:
            master_pcm[byte_start:byte_end] = raw_pcm[: byte_end - byte_start]

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(master_pcm)


def mux_final_video(
    intro_mp4: Path,
    live_webm: Path,
    outro_mp4: Path,
    audio_timeline: list[tuple[float, Path, float, str]],
    total_elapsed: float,
) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    assert ffmpeg_bin and ffprobe_bin

    webm_dur_str = subprocess.check_output(
        [
            ffprobe_bin, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(live_webm),
        ],
        text=True,
    ).strip()
    webm_dur = float(webm_dur_str) if webm_dur_str and webm_dur_str != "N/A" else total_elapsed

    live_wav = TMP_DIR / "live_audio.wav"
    print(f"[Audio] Mixing {len(audio_timeline)} voiceover clips onto master timeline ({webm_dur:.2f}s)...", flush=True)
    build_live_wav(audio_timeline, webm_dur, live_wav)

    live_mp4 = TMP_DIR / "live_clean.mp4"
    print(f"[Encode] Converting live browser capture ({live_webm.name}) + WAV voiceover to 1080p H.264 + AAC...", flush=True)
    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-i", str(live_webm),
            "-i", str(live_wav),
            "-vf", f"scale={WIDTH}:{HEIGHT},fps=30,fade=t=in:st=0:d=0.35",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS),
            "-shortest",
            str(live_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    concat_list = TMP_DIR / "concat.txt"
    concat_list.write_text(
        f"file '{intro_mp4.as_posix()}'\n"
        f"file '{live_mp4.as_posix()}'\n"
        f"file '{outro_mp4.as_posix()}'\n",
        encoding="utf-8",
    )
    print(f"[Concat] Merging Intro + Live Demo + Outro (with full voiceover) -> {OUTPUT_MP4.name}...", flush=True)
    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS),
            "-movflags", "+faststart",
            str(OUTPUT_MP4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print(f"[Done] Voiced Live Cursor Demo Video saved to: {OUTPUT_MP4} ({OUTPUT_MP4.stat().st_size / (1024 * 1024):.2f} MB)", flush=True)


def parse_args() -> None:
    """命令行参数：覆盖工作目录、输出文件和本地后端端口。"""
    global TMP_DIR, RAW_DIR, TTS_DIR, DB_PATH, OUTPUT_MP4, PORT, BASE_URL
    ap = argparse.ArgumentParser(description="PCIC 演示视频：真浏览器实时录屏 + 字幕 + 配音，合成 1080p MP4")
    ap.add_argument("--out", type=Path, default=None, help="输出 MP4（默认 <work-dir>/PCIC_演示视频_实操版.mp4）")
    ap.add_argument("--work-dir", type=Path, default=TMP_DIR, help="中间文件与 TTS 缓存目录（默认 tmp/demo-video）")
    ap.add_argument("--port", type=int, default=PORT, help=f"临时本地后端端口（默认 {PORT}）")
    args = ap.parse_args()
    TMP_DIR = args.work_dir.resolve()
    RAW_DIR = TMP_DIR / "raw"
    TTS_DIR = TMP_DIR / "tts_cache"
    DB_PATH = TMP_DIR / "demo_live.sqlite3"
    OUTPUT_MP4 = (args.out or TMP_DIR / OUTPUT_MP4.name).resolve()
    OUTPUT_MP4.parent.mkdir(parents=True, exist_ok=True)
    PORT = args.port
    BASE_URL = f"http://127.0.0.1:{PORT}"


def main() -> None:
    parse_args()
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    print("[1/5] Generating Daytime Title & Outro clips (with TTS voiceover)...", flush=True)
    intro_mp4, outro_mp4 = ensure_title_outro_cards()

    print("[2/5] Pre-warming all subtitle TTS voiceovers...", flush=True)
    prewarm_all_tts()

    print("[3/5] Starting local PCIC backend...", flush=True)
    server, _ = start_backend()
    try:
        print("[4/5] Recording Live Interactive Browser Demo (audio-synced pacing)...", flush=True)
        live_webm, audio_timeline, total_elapsed = record_live_demo()
    finally:
        server.should_exit = True

    print("[5/5] Encoding final 1080p MP4 with synchronized voiceover...", flush=True)
    mux_final_video(intro_mp4, live_webm, outro_mp4, audio_timeline, total_elapsed)


if __name__ == "__main__":
    main()
