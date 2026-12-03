"""
PCIC 生产变更智能协同系统演示视频：真浏览器 + 假鼠标实时录屏，按赛题 9 项要求逐项演示。

结构：片头（9 项清单）→ ①第一层 ②第二层 ③第三层 → ④⑤⑥三条开放规则 → ⑦⑧⑨三个延伸方向 → 片尾（9 项全勾）。
叠加层：假鼠标与点击水波纹、呼吸高亮框、底部字幕；字幕上方的「需求气泡」标出当前画面对应的赛题要求，
以及我们额外做的细节处理，并用 9 个圆点显示进度。

用法见同目录 README.md。--draft 不配音、不合成片头片尾，每句字幕切换前存一张截图，用来快速检查剧本。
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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import uvicorn
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[2]  # 仓库根目录（本文件位于 tools/demo-video/）
sys.path.insert(0, str(ROOT))

from backend.main import create_app  # noqa: E402

TMP_DIR = ROOT / "tmp" / "demo-video"
RAW_DIR = TMP_DIR / "raw"
TTS_DIR = TMP_DIR / "tts_cache"
SNAP_DIR = TMP_DIR / "snaps"
DB_PATH = TMP_DIR / "demo_live.sqlite3"
OUTPUT_MP4 = ROOT / "tools" / "demo-video" / "PCIC_演示视频_实操版.mp4"
DRAFT = False

WIDTH, HEIGHT = 1920, 1080
PORT = 0  # 0 = 由系统分配空闲端口，避免和其他同时运行的录制任务抢端口
BASE_URL = ""
TTS_VOICE = "zh-CN-YunjianNeural"
TTS_RATE = "+15%"
DRAFT_CHARS_PER_SEC = 5.15  # --draft 下按字数估算配音时长（实测该音色 +12% 约 5 字/秒）
SAMPLE_RATE = 44100
CHANNELS = 2
SAMPLE_WIDTH = 2  # 16-bit PCM

# 同步标记：左下角一排黑白小方格，二进制编码字幕序号。Playwright 录屏的时间轴并不严格跟着挂钟走（实测漂移 ±1s），
# 所以合成时逐帧解码方格，按每句字幕真正出现在画面上的时刻放配音，最后用 delogo 抹掉方格。
# 用黑白而不用彩色：录屏是低码率 VP8，色度失真大（实测会误解码），亮度反差稳定。
MARK_X, MARK_Y = 2, 1070  # 侧边栏页脚文字下方的空白条，抹掉时不碰到文字
MARK_CELL, MARK_BITS = 8, 7  # 7 格：低 6 位是序号，最高位恒为 1 表示“已开始”
MARK_W, MARK_H = MARK_CELL * MARK_BITS, MARK_CELL
MARK_FPS = 50


def mark_code(k: int) -> str:
    return "".join(str((k >> i) & 1) for i in range(MARK_BITS - 1)) + "1"


def decode_mark(levels: bytes) -> int | None:
    bits = [v < 128 for v in levels]
    if not bits[-1]:
        return None
    return sum(1 << i for i, on in enumerate(bits[:-1]) if on)


def overlay_script() -> str:
    return (INIT_SCRIPT.replace("MARK_CELLS_HTML", "<i></i>" * MARK_BITS).replace("MARK_CELL", str(MARK_CELL))
            .replace("MARK_X", str(MARK_X)).replace("MARK_Y", str(MARK_Y)))

# 演示单据
VETO_ECN = "DEMO-ENG-VETO-R1"        # 工程部发起、涉客，录屏中业务部现场一票否决（①），再走规则 1（④）
FIN_ECN = "DEMO-FINANCE-SERIAL"      # 财务末位会签 + SLA / 代办（⑤）
CARTON = "REAL-ECN-20261007-02"      # 山泽纸箱真实样单：AI 评估（②）、改价失效（④）、BOM/齐套/排产（⑦⑧⑨）
EXEC_ECN = "DEMO-ECN-CARTON-EXECUTION"  # 签收后错版 + 报废差额，结案门禁（⑥）

# 顶栏角色下拉的索引（frontend/assets/js/constants.js ROLES）
ROLE_SALES, ROLE_PLAN, ROLE_QC, ROLE_FIN = 0, 2, 5, 6

# 统一配色规范：深灰字幕底色 + 主蓝进度徽章 + 数据重点蓝 + 关键核心橙，不再混杂多色
SUB_BG = "#1f2937"       # 字幕深灰背景底色
PRIMARY = "#007AD2"      # 进度徽章主蓝
DATA_BLUE = "#2c76f9"    # 划出数据重点
CORE_ORANGE = "#f97316"  # 突出关键核心

# 9 项赛题要求：(左侧层级短称, 右侧上行副标题)
CHAPTERS = {
    1: ("第一层", "流程与数据基线 · 必做"),
    2: ("第二层", "AI 辅助评估与风险提示 · 必做"),
    3: ("第三层", "追溯、分析与配置化 · 必做"),
    4: ("规则 1", "修改后重新审批 · 开放规则"),
    5: ("规则 2", "超时升级 · 开放规则"),
    6: ("规则 3", "关闭条件 · 开放规则"),
    7: ("延伸 1", "上下游影响分析 · 延伸加分"),
    8: ("延伸 2", "物料齐套校验 · 延伸加分"),
    9: ("延伸 3", "排产联动 · 延伸加分"),
}
INTRO_LINE = "按赛题九项要求，逐项演示。"
OUTRO_LINE = "九项要求全部可运行，谢谢各位评委。"


def strip_html_for_tts(html_text: str) -> str:
    """字幕 HTML → 配音文本：去标签，把数字、编号换成更顺口的读法。"""
    text = re.sub(r"<[^>]+>", "", html_text or "").strip()
    if not text:
        return ""
    replacements = [
        ("YL-RD4-001 ", "标准"),
        ("KT0469", "KT零四六九"),
        ("13.59%", "百分之十三点五九"),
        ("75%", "百分之七十五"),
        ("403", "四零三"),
        ("“小X”", "小某"),
        ("——", "，"),
    ]
    for old, new in replacements:
        text = text.replace(old, new)
    return re.sub(r"\s+", " ", text).strip()


def synthesize_tts(html_text: str) -> tuple[Path | None, float, str]:
    spoken = strip_html_for_tts(html_text)
    if not spoken:
        return None, 0.0, ""
    if DRAFT:
        return None, len(spoken) / DRAFT_CHARS_PER_SEC, spoken
    import edge_tts

    TTS_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.md5(f"{TTS_VOICE}:{TTS_RATE}:{spoken}".encode("utf-8")).hexdigest()[:14]
    mp3_path = TTS_DIR / f"tts_{digest}.mp3"
    if not mp3_path.exists() or mp3_path.stat().st_size < 256:
        for attempt in range(3):
            try:
                asyncio.run(edge_tts.Communicate(spoken, TTS_VOICE, rate=TTS_RATE).save(str(mp3_path)))
                break
            except Exception as err:
                if attempt == 2:
                    raise RuntimeError(f"TTS failed for '{spoken}': {err}") from err
                time.sleep(0.8)
    out = subprocess.check_output(
        [ffprobe(), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(mp3_path)],
        text=True,
    ).strip()
    return mp3_path, float(out) if out else 0.0, spoken


def ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError("ffmpeg not found in PATH")
    return path


def ffprobe() -> str:
    path = shutil.which("ffprobe")
    if not path:
        raise RuntimeError("ffprobe not found in PATH")
    return path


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


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(find_font(bold), size)


# =====================================================================
# 1. 临时后端与 API 辅助
# =====================================================================
def pick_free_port(preferred: int) -> int:
    """preferred 空闲就用它；为 0 或被占用（比如别的任务也在跑录制脚本）就让系统分配一个空闲端口。"""
    import socket

    if preferred:
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", preferred)) != 0:
                return preferred
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_backend() -> uvicorn.Server:
    global PORT, BASE_URL
    port = pick_free_port(PORT)
    if port != PORT:
        print(f"  [Port] {f'{PORT} 已被占用，' if PORT else ''}使用端口 {port}", flush=True)
        PORT, BASE_URL = port, f"http://127.0.0.1:{port}"
    if DB_PATH.exists():
        DB_PATH.unlink()
    app = create_app(db_path=str(DB_PATH))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    # 等本进程的 server 自己报告启动成功；不用 HTTP 探活，免得端口被别人抢先时连到别人的后端
    for _ in range(100):
        if server.started:
            return server
        if not thread.is_alive():
            break
        time.sleep(0.1)
    raise RuntimeError(f"Backend server failed to start on port {PORT}")


def api_call(method: str, path: str, body: dict[str, Any] | None = None, actor: str = "洪佳萍", dept: str = "业务部") -> tuple[int, Any]:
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


def api(method: str, path: str, body: dict[str, Any] | None = None, actor: str = "洪佳萍", dept: str = "业务部") -> Any:
    """api_call 的严格版：失败直接报错，免得剧本在错误状态上继续录。"""
    status, data = api_call(method, path, body, actor=actor, dept=dept)
    if status >= 400:
        raise RuntimeError(f"{method} {path} as {dept}/{actor} -> HTTP {status}: {data}")
    return data


def seed_demo_state() -> None:
    """录屏前把演示单据推到各章需要的初始状态。"""
    # ① / ④：工程部发起、涉客的单子，工程和生产已同意，业务部在录屏里现场一票否决
    api("POST", "/api/ecns", {
        "ecn_id": VETO_ECN, "customer_name": "三拓科技", "product_code": "KT0469", "customer_part_no": "KT0469-ST",
        "change_trigger": "试产异常", "change_types": ["包装", "标贴"],
        "before_change": "旧版合格证贴标位置", "after_change": "优化合格证覆膜贴标工艺，防止运输磨损",
        "price_handling": "维持原价", "cost_bearer": "客户不承担",
    }, actor="陈学文", dept="工程部")
    api("POST", f"/api/ecns/{VETO_ECN}/submit", actor="陈学文", dept="工程部")
    api("POST", f"/api/ecns/{VETO_ECN}/reviews/工程部", {"approved": True, "opinion": "工艺可行"}, actor="陈学文", dept="工程部")
    api("POST", f"/api/ecns/{VETO_ECN}/reviews/生产部", {"approved": True, "opinion": "工模满足"}, actor="胡高见", dept="生产部")

    # ⑤：财务末位会签单，前序部门已同意、采购部未签；采购部经办人出差，已授权代办
    api("POST", "/api/ecns", {
        "ecn_id": FIN_ECN, "customer_name": "深圳山泽基业科技有限公司", "product_code": "YL-CAT6-SZ380",
        "customer_part_no": "SAMZHE-BOX-380", "change_trigger": "客户要求", "change_types": ["包装", "物料"],
        "before_change": "旧版五层瓦楞纸箱 4.93元/只", "after_change": "高硬度环保纸箱 5.60元/只，单价上调",
        "changed_material_codes": ["BOX-SZ-380"], "price_handling": "维持原价", "cost_bearer": "客户不承担",
    })
    api("POST", f"/api/ecns/{FIN_ECN}/submit")
    for dept, actor in [("工程部", "陈学文"), ("业务部", "洪佳萍"), ("计划部", "何巧玲"), ("生产部", "胡高见"), ("品质部", "王工")]:
        api("POST", f"/api/ecns/{FIN_ECN}/reviews/{dept}", {"approved": True, "opinion": "同意"}, actor=actor, dept=dept)
    api("POST", f"/api/ecns/{FIN_ECN}/delegations/采购部", {
        "delegate_to": "小李", "reason": "小任出差，授权代办采购会签",
        "effective_until": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
    }, actor="任巧利", dept="采购部")


def carton_price_change() -> None:
    """④：纸箱单提交后财务先签，采购再改报价 → 财务意见自动 EXPIRED。"""
    api("POST", f"/api/ecns/{CARTON}/submit")
    api("POST", f"/api/ecns/{CARTON}/reviews/财务部", {"approved": True, "opinion": "按5.60元核算通过", "details": {"cost_satisfied": True}},
        actor="孙光阳", dept="财务部")
    api("POST", f"/api/ecns/{CARTON}/reviews/采购部", {
        "approved": True, "opinion": "三松包装二次议价更新为 5.75 元/只",
        "details": {"material_status": "材料重新报价", "original_price": 4.93, "current_price": 5.75},
    }, actor="任巧利", dept="采购部")


def fix_execution_demo() -> None:
    """⑥：仓库补齐报废过账、生产换新版图稿、品质复核异常、计划登记生效。"""
    api("PUT", f"/api/ecns/{EXEC_ECN}/dispositions/material_warehouse.stock_qty",
        {"status": "DISPOSED_COMPLETED", "completed_qty": 10, "voucher_no": "DEMO-SCRAP-010"}, actor="演示仓管员", dept="仓库")
    api("POST", f"/api/ecns/{EXEC_ECN}/signoffs/生产", {
        "execution_feedback": "已纠正换版，首张工单按新版图稿 DWG-B 生产",
        "execution_evidence": {"work_order": "DEMO-WO-001", "actual_version": "DWG-B", "voucher_no": "DEMO-WO-001-FIX"},
    }, actor="胡高见", dept="生产部")
    ecn = api("GET", f"/api/ecns/{EXEC_ECN}")
    for issue_id, issue in (ecn.get("issues") or {}).items():
        if issue.get("status") != "RESOLVED":
            api("POST", f"/api/ecns/{EXEC_ECN}/issues/{issue_id}/resolve",
                {"resolution": "品质部现场复核首检合格，确认切换新版图稿 DWG-B"}, actor="王工", dept="品质部")
    api("POST", f"/api/ecns/{EXEC_ECN}/effective", {"condition_value": "DEMO-WO-001"}, actor="何巧玲", dept="计划部")


# =====================================================================
# 2. 浏览器叠加层：假鼠标 + 水波纹 + 高亮框 + 字幕 + 需求气泡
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
        transform: translate(-3px, -2px); filter: drop-shadow(0 4px 8px rgba(15, 23, 42, 0.35));
        transition: transform 0.08s ease; z-index: 1000005;
      }
      #demo-cursor.clicking { transform: translate(-3px, -2px) scale(0.84); }
      .demo-ripple {
        position: fixed; width: 18px; height: 18px; border-radius: 50%;
        border: 3px solid #2c76f9; background: rgba(44, 118, 249, 0.25);
        transform: translate(-50%, -50%) scale(0.4); opacity: 1;
        animation: demoRipple 0.65s cubic-bezier(0.16, 1, 0.3, 1) forwards; z-index: 1000004;
      }
      @keyframes demoRipple { to { transform: translate(-50%, -50%) scale(3.8); opacity: 0; } }

      /* 底部：当前进度徽章（图一风格，无四角星）+ 字幕 */
      #demo-cap {
        position: fixed; left: 0; right: 0; bottom: 22px;
        display: flex; flex-direction: column; align-items: center; gap: 12px;
        z-index: 1000003; transition: opacity 0.2s ease;
      }
      #demo-cap.dim { opacity: 0.1; }
      #demo-req {
        position: relative; display: flex; align-items: stretch; max-width: 1740px;
        border-radius: 18px; overflow: hidden;
        background: #ffffff; border: 2.5px solid #007AD2;
        box-shadow: 0 8px 24px rgba(0, 122, 210, 0.22);
        opacity: 0; transform: translateY(8px); transition: opacity 0.25s ease, transform 0.25s ease;
      }
      #demo-req.show { opacity: 1; transform: translateY(0); }
      #demo-req.bump { animation: rqBump 0.65s ease; }
      @keyframes rqBump { 0% { transform: scale(1); } 35% { transform: scale(1.035); box-shadow: 0 0 0 8px rgba(0,122,210,0.18), 0 8px 24px rgba(0,122,210,0.24); } 100% { transform: scale(1); } }
      #demo-req .rq-left {
        flex: none; min-width: 112px; padding: 10px 20px; background: #007AD2; color: #ffffff;
        display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px;
        text-align: center; line-height: 1.2; white-space: nowrap;
      }
      #demo-req .rq-left b { font-size: 20px; font-weight: 800; letter-spacing: 0.03em; }
      #demo-req .rq-left span { font-size: 18px; font-weight: 800; opacity: 0.96; }
      #demo-req .rq-body {
        display: flex; flex-direction: column; justify-content: center; gap: 4px;
        padding: 10px 26px 11px 22px; background: #ffffff;
      }
      #demo-req .rq-top { display: flex; align-items: center; gap: 12px; flex-wrap: nowrap; }
      #demo-req .rq-sub { font-size: 16.5px; font-weight: 800; color: #007AD2; white-space: nowrap; }
      #demo-req .rq-detail {
        font-size: 14.5px; font-weight: 800; color: #ea580c; background: transparent;
        border: 1.5px solid #f97316; border-radius: 999px; padding: 1px 11px; white-space: nowrap;
      }
      #demo-req .rq-need { font-size: 21.5px; font-weight: 800; color: #0f172a; line-height: 1.3; }
      #demo-sub {
        max-width: 1640px; padding: 13px 34px; border-radius: 14px;
        background: rgba(31, 41, 55, 0.94); border: 2px solid rgba(255, 255, 255, 0.16);
        box-shadow: 0 10px 28px rgba(15, 23, 42, 0.34);
        color: #ffffff; font-size: 27px; font-weight: 700; line-height: 1.42; letter-spacing: 0.02em; text-align: center;
        opacity: 0; transform: translateY(10px); transition: opacity 0.22s ease, transform 0.22s ease;
      }
      #demo-sub.show { opacity: 1; transform: translateY(0); }
      #demo-sub .hl-data,
      #demo-sub .hl-core {
        color: #fb923c; font-weight: 800;
      }

      #demo-spot {
        position: fixed; border-radius: 12px; border: 3px solid #2c76f9;
        box-shadow: 0 0 0 5px rgba(44, 118, 249, 0.16), 0 10px 28px rgba(44, 118, 249, 0.18);
        opacity: 0; transition: opacity 0.08s ease; z-index: 1000001;
      }
      #demo-spot.show { opacity: 1; transition: opacity 0.16s ease; }
      /* 同步标记：黑白方格二进制编码当前字幕序号，合成时解码定位配音，再用 delogo 抹掉 */
      #demo-mark { position: fixed; left: MARK_Xpx; top: MARK_Ypx; display: flex; z-index: 1000009; }
      #demo-mark i { width: MARK_CELLpx; height: MARK_CELLpx; background: #fff; }
    `;
    document.head.appendChild(style);

    const layer = document.createElement('div');
    layer.id = 'demo-layer';
    layer.innerHTML = `
      <div id="demo-spot"></div>
      <div id="demo-cap"><div id="demo-req"></div><div id="demo-sub"></div></div>
      <div id="demo-mark">MARK_CELLS_HTML</div>
      <div id="demo-cursor">
        <svg width="32" height="32" viewBox="0 0 28 28" fill="none">
          <path d="M4 2.5L23.5 13.8L14.5 15.8L18.2 23.2L14.6 25L10.9 17.5L5.2 22.8L4 2.5Z"
                fill="#0f172a" stroke="#ffffff" stroke-width="2.2" stroke-linejoin="round"/>
        </svg>
      </div>
    `;
    document.body.appendChild(layer);
    if (window.__demoReqState) window.__demoSetReq(window.__demoReqState, true);
    if (window.__demoMarkCode) window.__demoSetMark(window.__demoMarkCode);
  };
  window.__demoSetMark = (code) => {
    ensureOverlay();
    window.__demoMarkCode = code;
    const cells = document.querySelectorAll('#demo-mark i');
    cells.forEach((c, i) => { c.style.background = code[i] === '1' ? '#000' : '#fff'; });
  };

  window.addEventListener('DOMContentLoaded', ensureOverlay);
  setInterval(ensureOverlay, 300);

  window.__demoSetCursor = (x, y) => {
    ensureOverlay();
    const el = document.getElementById('demo-cursor');
    if (el) { el.style.left = x + 'px'; el.style.top = y + 'px'; }
  };
  // 光标和滚动动画都在页面内用 requestAnimationFrame 跑，按真实时长结束（逐帧从 Python 驱动会被往返延迟拖慢）
  const ease = (t) => t * t * (3 - 2 * t);
  window.__demoAnimateCursor = (x0, y0, x1, y1, dur) => new Promise((resolve) => {
    const mx = (x0 + x1) / 2 + (y1 - y0) * 0.06, my = (y0 + y1) / 2 - (x1 - x0) * 0.04;
    const t0 = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - t0) / (dur * 1000)), e = ease(t);
      window.__demoSetCursor((1 - e) * (1 - e) * x0 + 2 * (1 - e) * e * mx + e * e * x1,
                             (1 - e) * (1 - e) * y0 + 2 * (1 - e) * e * my + e * e * y1);
      if (t < 1) requestAnimationFrame(step); else resolve(true);
    };
    requestAnimationFrame(step);
  });
  window.__demoScrollTo = (target, dur) => new Promise((resolve) => {
    const s = window.scrollY, t0 = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - t0) / (dur * 1000));
      window.scrollTo(0, s + (target - s) * ease(t));
      if (t < 1) requestAnimationFrame(step); else resolve(true);
    };
    requestAnimationFrame(step);
  });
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
  window.__demoDimCaption = (on) => {
    const cap = document.getElementById('demo-cap');
    if (cap) cap.classList.toggle('dim', !!on);
  };
  const esc = (s) => String(s || '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  // r = { n, layer, subtitle, need, detail }；n = 10 表示 9 项全部完成
  window.__demoSetReq = (r, silent) => {
    ensureOverlay();
    const el = document.getElementById('demo-req');
    if (!el) return;
    if (!r) { el.classList.remove('show'); window.__demoReqState = null; return; }
    const prev = window.__demoReqState;
    window.__demoReqState = r;
    const progress = r.n > 9 ? '9 / 9' : `${r.n} / 9`;
    el.innerHTML =
      `<div class="rq-left"><b>${esc(r.layer)}</b><span>${progress}</span></div>`
      + `<div class="rq-body">`
      + `<div class="rq-top"><span class="rq-sub">${esc(r.subtitle)}</span>`
      + (r.detail ? `<span class="rq-detail">${esc(r.detail)}</span>` : '')
      + `</div>`
      + `<div class="rq-need">${esc(r.need)}</div>`
      + `</div>`;
    el.classList.add('show');
    if (!silent && (!prev || prev.n !== r.n || prev.need !== r.need || prev.detail !== r.detail)) {
      el.classList.remove('bump'); void el.offsetWidth; el.classList.add('bump');
    }
  };
  window.__demoSetSub = (htmlText, markCode) => {
    ensureOverlay();
    if (markCode) window.__demoSetMark(markCode);
    const sub = document.getElementById('demo-sub');
    if (!sub) return;
    if (!htmlText) { sub.classList.remove('show'); return; }
    sub.innerHTML = htmlText;
    sub.classList.add('show');
  };
  // 按描述找元素并合并外接矩形。spec 为数组，每项：
  //   sel 选择器；text 文本过滤；all 取全部匹配（默认第一个）；last 取最后一个；
  //   closest 向上找祖先；child 再向下找子元素；view 先滚到元素所在滚动容器的中间
  window.__demoRect = (spec) => {
    const els = [];
    for (const s of spec) {
      let list = [...document.querySelectorAll(s.sel)];
      if (s.text) list = list.filter((e) => e.textContent.includes(s.text));
      list = s.all ? list : s.last ? list.slice(-1) : list.slice(0, 1);
      for (let e of list) {
        if (s.closest) e = e.closest(s.closest);
        if (e && s.child) e = e.querySelector(s.child);
        if (e) { if (s.view) e.scrollIntoView({ block: 'center' }); els.push(e); }
      }
    }
    const rs = els.map((e) => e.getBoundingClientRect()).filter((r) => r.width && r.height);
    if (!rs.length) return null;
    const x1 = Math.min(...rs.map((r) => r.left)), y1 = Math.min(...rs.map((r) => r.top));
    const x2 = Math.max(...rs.map((r) => r.right)), y2 = Math.max(...rs.map((r) => r.bottom));
    return { x: x1, y: y1, w: x2 - x1, h: y2 - y1 };
  };
  window.__demoSpotlightRect = (x, y, w, h, color) => {
    ensureOverlay();
    const spot = document.getElementById('demo-spot');
    if (!spot) return;
    const c = color || '#2c76f9';
    const top = Math.max(8, y - 6);
    spot.style.left = Math.max(8, x - 6) + 'px';
    spot.style.top = top + 'px';
    spot.style.width = Math.min(window.innerWidth - 16, w + 12) + 'px';
    spot.style.height = Math.max(24, Math.min(window.innerHeight - 200 - top, h + 12)) + 'px';
    spot.style.borderColor = c;
    spot.style.boxShadow = `0 0 0 5px ${c}28, 0 10px 28px ${c}30`;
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
        self.pending_req: dict[str, Any] | None = None
        self.snap_idx = 0
        self.mark = 0  # 同步标记序号：0 = 正片开始，之后每切一次字幕 +1
        self.audio_timeline: list[tuple[float, Path, float, str, int]] = []
        page.evaluate("(c) => window.__demoSetMark(c)", mark_code(0))

    def elapsed(self) -> float:
        return time.perf_counter() - self.t0

    # ---------- 需求气泡与字幕 ----------
    def req(self, n: int, need: str, detail: str | None = None, now: bool = False) -> None:
        """登记下一句字幕对应的赛题要求，在字幕切换的同一刻更新进度徽章；now=True 立即更新（同一句字幕里换要求）。"""
        layer, subtitle = CHAPTERS[n]
        self.pending_req = {"n": n, "layer": layer, "subtitle": subtitle, "need": need, "detail": detail}
        if now:
            self.page.evaluate("(r) => window.__demoSetReq && window.__demoSetReq(r)", self.pending_req)
            self.pending_req = None

    def finish_reqs(self, need: str) -> None:
        self.pending_req = {"n": 10, "layer": "已完成", "subtitle": "全部赛题要求 · 验证通过", "need": need, "detail": None}

    def snap(self) -> None:
        if DRAFT:
            SNAP_DIR.mkdir(parents=True, exist_ok=True)
            self.snap_idx += 1
            self.page.screenshot(path=str(SNAP_DIR / f"{self.snap_idx:02d}.png"))

    def sub(self, html_text: str) -> None:
        # 等上一句配音念完再切字幕，高亮框保留到这一刻
        if self.prev_sub_end > 0:
            rem = self.prev_sub_end + 0.1 - self.elapsed()
            if rem > 0.02:
                self.wait(rem)
        self.snap()
        self.clear_spot()
        if self.pending_req is not None:
            self.page.evaluate("(r) => window.__demoSetReq && window.__demoSetReq(r)", self.pending_req)
            self.pending_req = None
        self.mark += 1
        if not html_text:
            self.page.evaluate("([s, c]) => window.__demoSetSub(s, c)", ["", mark_code(self.mark)])
            self.prev_sub_end = 0.0
            return
        mp3_path, dur, spoken = synthesize_tts(html_text)
        start_sec = self.elapsed()
        self.page.evaluate("([s, c]) => window.__demoSetSub(s, c)", [html_text, mark_code(self.mark)])
        self.prev_sub_end = start_sec + max(dur, 1.5)
        if mp3_path and dur > 0:
            self.audio_timeline.append((start_sec, mp3_path, dur, spoken, self.mark))
        print(f"    [{start_sec:6.2f}s | {dur:4.2f}s] {spoken}", flush=True)

    # ---------- 高亮 ----------
    def clear_spot(self) -> None:
        self.page.evaluate("() => window.__demoClearSpot && window.__demoClearSpot()")

    def spot(self, spec: str | list[dict[str, Any]], color: str = DATA_BLUE, scroll_offset: int | None = 130, hold: float = 0.0) -> bool:
        """高亮 spec 描述的元素（见 INIT_SCRIPT 里的 __demoRect）。scroll_offset 不为 None 时先把它滚到视口上方该位置。"""
        if isinstance(spec, str):
            spec = [{"sel": spec}]
        rect_js = f"window.__demoRect({json.dumps(spec, ensure_ascii=False)})"
        if scroll_offset is not None:
            target_y = self.page.evaluate(
                f"() => {{ const r = {rect_js}; return r ? Math.max(0, window.scrollY + r.y - {scroll_offset}) : null; }}"
            )
            if target_y is not None and abs(target_y - self.page.evaluate("() => window.scrollY")) > 4:
                self.smooth_scroll(int(target_y))
                self.wait(0.1)
        rect = self.page.evaluate(f"() => {rect_js}")
        if not rect:
            print(f"    [WARN] spotlight target not found: {spec}", flush=True)
            return False
        self.page.evaluate(
            "([x, y, w, h, c]) => window.__demoSpotlightRect && window.__demoSpotlightRect(x, y, w, h, c)",
            [rect["x"], rect["y"], rect["w"], rect["h"], color],
        )
        if hold:
            self.wait(hold)
        return True

    # ---------- 鼠标与键盘 ----------
    def wait(self, sec: float) -> None:
        self.page.wait_for_timeout(int(sec * 1000))

    def move_to(self, tx: float, ty: float, duration: float = 0.4) -> None:
        self.page.evaluate("(a) => window.__demoAnimateCursor(...a)", [self.cx, self.cy, tx, ty, duration])
        self.page.mouse.move(tx, ty)
        self.cx, self.cy = tx, ty

    def click(self, selector: str, move_sec: float = 0.4, hold_before: float = 0.1, hold_after: float = 0.35) -> bool:
        self.clear_spot()
        loc = self.page.locator(selector).first
        try:  # 页面异步渲染：切角色、跳转、弹窗之后目标可能晚几百毫秒才出现
            loc.wait_for(state="visible", timeout=4000)
        except Exception:
            print(f"    [WARN] click target not found: {selector}", flush=True)
            return False
        loc.scroll_into_view_if_needed()
        self.page.wait_for_timeout(100)
        box = loc.bounding_box()
        if not box:
            print(f"    [WARN] click target not visible: {selector}", flush=True)
            return False
        tx = box["x"] + box["width"] / 2.0
        ty = box["y"] + box["height"] / 2.0
        near_caption = ty > HEIGHT - 210  # 目标在字幕区附近时，暂时淡出字幕和气泡
        if near_caption:
            self.page.evaluate("() => window.__demoDimCaption(true)")
        self.move_to(tx, ty, duration=move_sec)
        self.wait(hold_before)
        self.page.evaluate("([x, y]) => window.__demoClickEffect && window.__demoClickEffect(x, y)", [tx, ty])
        self.page.mouse.click(tx, ty)
        self.wait(hold_after)
        if near_caption:
            self.page.evaluate("() => window.__demoDimCaption(false)")
        return True

    def select(self, selector: str, value: str, hold_after: float = 0.6) -> None:
        """点一下下拉框再选值（无头浏览器的原生下拉弹层录不进视频，直接设值）。"""
        self.click(selector, hold_after=0.12)
        self.page.select_option(selector, value)
        self.wait(hold_after)

    def type(self, selector: str, text: str, append: bool = False, replace: bool = False, delay_ms: int = 45) -> None:
        self.click(selector, hold_after=0.12)
        if replace:
            self.page.keyboard.press("Control+A")
        elif append:
            self.page.keyboard.press("Control+End")
        self.page.keyboard.type(text, delay=delay_ms)
        self.wait(0.2)

    def search_go(self, ecn_id: str, tab: str | None = None) -> None:
        """顶栏搜索框输入单号回车跳转，再切到指定标签页。"""
        self.type('#search input[name="q"]', ecn_id, delay_ms=28)
        self.page.keyboard.press("Enter")
        self.page.wait_for_load_state("networkidle")
        self.page.evaluate("window.scrollTo(0, 0)")
        self.wait(0.5)
        if tab:
            self.click(f'[data-tab="{tab}"]', hold_after=0.7)

    def nav(self, href: str) -> None:
        self.click(f'#nav a[href="{href}"]', hold_after=0.8)
        self.page.evaluate("window.scrollTo(0, 0)")

    def smooth_scroll(self, target_y: int, duration: float = 0.6) -> None:
        self.clear_spot()
        self.page.evaluate("(a) => window.__demoScrollTo(...a)", [target_y, duration])

    def scroll_to_element(self, selector: str, top_offset: int = 110, duration: float = 0.6) -> bool:
        target_y = self.page.evaluate(
            """([sel, offset]) => {
                const el = document.querySelector(sel);
                if (!el) return null;
                return Math.max(0, window.scrollY + el.getBoundingClientRect().top - offset);
            }""",
            [selector, top_offset],
        )
        if target_y is None:
            return False
        self.smooth_scroll(int(target_y), duration=duration)
        self.wait(0.1)
        return True

    def switch_role(self, role_index: int) -> None:
        self.click('[data-act="role"]', hold_after=0.25)
        self.click(f'[data-role="{role_index}"]', hold_after=0.5)


# =====================================================================
# 3. 剧本：9 章
# =====================================================================
TODO_CARD = [{"sel": ".card-h h3", "text": "我的待办", "closest": ".card"}]


def chapter_1(d: DemoDirector, page: Page) -> None:
    """第一层：结构化导入 → 部门专属待办 → 一票否决 → 留痕。"""
    d.req(1, "纸质／Excel 变更单转成结构化数据；返单关联原产品与历史版本")
    d.sub('<span class="hl-data">ERP 返单表</span>一键导入，字段自动映射，并关联原产品和历史版本。')
    d.click('[data-act="create"]', hold_after=0.6)
    d.click('[data-import-preset="erp-repeat"]', hold_after=0.7)
    d.spot([{"sel": ".modal .field", "text": "关联父 ECN", "view": True},
            {"sel": ".modal .field", "text": "原产品版本"}, {"sel": ".modal .field", "text": "新产品版本"}],
           color=DATA_BLUE, scroll_offset=None, hold=1.3)
    d.click(".modal-h [data-close]", hold_after=0.3)

    d.req(1, "交付待办／进度视图", "按部门、岗位显示不同的待办与操作")
    d.sub('各部门界面不同：财务只见<span class="hl-data">末位会签</span>，业务部只见本部门待办。')
    d.switch_role(ROLE_FIN)
    d.spot(TODO_CARD, color=DATA_BLUE, scroll_offset=None, hold=1.0)
    d.switch_role(ROLE_SALES)
    d.spot(TODO_CARD, color=DATA_BLUE, scroll_offset=None, hold=0.5)

    d.req(1, "必须正确实现一票否决", "非销售发起：退回发起人并抄送业务部")
    d.sub('这张工程部发起的单，业务部<span class="hl-core">一票否决</span>并写明原因。')
    d.click(f'.todo[data-go="{VETO_ECN}"]', hold_after=0.5)
    d.click('[data-review="业务部"]', hold_after=0.4)
    d.click(".modal .radio-card.danger", hold_after=0.15)
    d.type('.modal textarea[name="opinion"]', "费用应由客户承担", delay_ms=30)
    d.click(".modal-f button[type=submit]", hold_after=0.6)
    page.evaluate("window.scrollTo(0, 0)")

    d.sub('整单<span class="hl-core">退回发起人并抄送业务部</span>，核准发布全部停止；处理人、意见、时间全部留痕。')
    d.spot([{"sel": ".page-h"}, {"sel": "#page .card"}], color=CORE_ORANGE, scroll_offset=None, hold=2.2)
    d.click('[data-tab="audit"]', hold_after=0.5)
    d.req(1, "保留处理人、意见与处理时间", "审计时间轴只追加，不可删改", now=True)
    d.spot("#tab-body .card", color=DATA_BLUE, scroll_offset=110)


def chapter_2(d: DemoDirector, page: Page) -> None:
    """第二层：缺漏校验 → 动态路由 → 四维风险 → 人工复核 → AI 越权 403。"""
    d.req(2, "校验变更前后差异与填写缺漏", "外尺寸 380 与制造尺寸 370 防误读")
    d.sub('AI 查缺漏：表头空白从附件补全，提醒外尺寸 <span class="hl-data">380</span> 与制造尺寸 <span class="hl-data">370</span> 不能混。')
    d.search_go(CARTON, tab="ai")
    d.click('[data-gen="validation"]', hold_after=0.8)
    d.spot([{"sel": '[data-gen="validation"]', "closest": ".ai-panel", "child": ".tbl.compact"}], color=DATA_BLUE, scroll_offset=200, hold=1.0)
    d.spot([{"sel": ".warn-item", "text": "CARTON_DIMENSION_ATTRIBUTES", "all": True},
            {"sel": ".warn-item", "text": "UNRECONCILED_STOCK", "all": True}], color=CORE_ORANGE, scroll_offset=220)

    d.req(2, "识别变更类型；按简单／复杂变更推荐流转部门与顺序")
    d.sub('识别变更类型和复杂度，按制度推荐<span class="hl-data">会签部门与顺序</span>。')
    d.scroll_to_element('[data-gen="routing"]', top_offset=170)
    d.click('[data-gen="routing"]', hold_after=0.8)
    d.spot([{"sel": '[data-gen="routing"]', "closest": ".ai-panel", "child": ".ai-body"}], color=DATA_BLUE, scroll_offset=150)

    d.req(2, "提示交期、成本、质量与齐套风险；存量处置明确责任人")
    d.sub('量化风险：涨价 <span class="hl-data">13.59%</span>、潜在呆滞 <span class="hl-data">5916 元</span>；存量给出处置方式和责任人。')
    d.scroll_to_element('[data-gen="copilot"]', top_offset=170)
    d.click('[data-gen="copilot"]', hold_after=0.8)
    d.spot([{"sel": '[data-gen="copilot"]', "closest": ".ai-panel", "child": ".grid.g4"}], color=CORE_ORANGE, scroll_offset=170)

    d.req(2, "关键判断可解释，支持人工修改与复核", "复核须亲手写“通过”，杜绝一键盲采")
    d.sub('每条判断都有依据；人工复核须<span class="hl-core">亲手写下“通过”</span>才能提交。')
    d.scroll_to_element('[data-decide="validation:MODIFY"]', top_offset=560)
    d.click('[data-decide="validation:MODIFY"]', hold_after=0.5)
    d.type('.modal textarea[name="opinion"]', "已核对", delay_ms=30)
    d.click(".modal-f button[type=submit]", hold_after=0.3)
    d.spot(".modal-err", color=CORE_ORANGE, scroll_offset=None, hold=0.8)
    d.type('.modal textarea[name="opinion"]', "，复核通过", append=True, delay_ms=30)
    d.click(".modal-f button[type=submit]", hold_after=0.7)
    d.spot([{"sel": '[data-gen="validation"]', "closest": ".ai-panel", "child": ".decision-bar"},
            {"sel": '[data-gen="validation"]', "closest": ".ai-panel", "child": ".review-log"}],
           color=DATA_BLUE, scroll_offset=320)

    d.req(2, "AI 只作参考，业务意见仍由相应部门填写", "AI 身份调用审批接口，服务端拒绝")
    d.sub('<span class="hl-core">AI 不能替人签字</span>：以 AI 身份审批，服务端直接返回 <span class="hl-data">403</span>。')
    d.nav("#/acceptance")
    d.click('[data-act="probe"]', hold_after=0.5)
    d.spot([{"sel": "#toasts > *", "last": True}], color=CORE_ORANGE, scroll_offset=None)


def chapter_3(d: DemoDirector, page: Page) -> None:
    """第三层：版本追溯 → 报表 → 脱敏 → 规则配置 / WMS → 自然语言问答。"""
    d.req(3, "按客户／料号／时间查询历次变更与版本变化")
    d.sub('按客户、料号查历次变更：<span class="hl-data">KT0469</span> 每版改了什么一目了然。')
    d.nav("#/trace")
    d.select('#trace-filter select[name="product_code"]', "KT0469", hold_after=0.1)
    d.click("#trace-filter button.btn-primary", hold_after=0.8)
    d.spot(".vtree", color=DATA_BLUE, scroll_offset=240)

    d.req(3, "生成客户变更频次、产品版本迭代等报表")
    d.sub('报表统计<span class="hl-data">客户变更频次</span>和<span class="hl-data">产品版本迭代</span>。')
    d.nav("#/reports")
    d.spot([{"sel": ".card-h h3", "text": "客户变更频次排行", "closest": ".card"},
            {"sel": ".card-h h3", "text": "产品版本数", "closest": ".card"}], color=DATA_BLUE, scroll_offset=None)

    d.req(3, "对外单据与数据自动脱敏", "员工姓名一律显示为“小X”")
    d.sub('<span class="hl-core">一键对外脱敏</span>：客户名、料号、单价自动打码。')
    d.click("#desens", hold_after=0.8)
    d.spot([{"sel": ".desens-banner"}, {"sel": ".card-h h3", "text": "客户变更频次排行", "closest": ".card"}],
           color=CORE_ORANGE, scroll_offset=None, hold=1.6)
    d.click("#desens", hold_after=0.3)

    d.req(3, "按工厂、变更类型配置节点、填写内容、审批顺序与通知对象；对接 WMS 自动取数")
    d.sub('审批节点、必填项、通知对象按工厂和变更类型配置；库存从 <span class="hl-data">WMS</span> 自动取数。')
    d.nav("#/config")
    d.select('[data-act="factory"]', "IDN-JKT", hold_after=0.6)
    d.spot([{"sel": ".card-h h3", "text": "动态审批路由配置", "closest": ".card"}], color=DATA_BLUE, scroll_offset=None, hold=1.0)
    d.click('[data-act="sync"]', hold_after=0.7)
    d.spot([{"sel": '[data-act="sync"]', "closest": ".card"}], color=DATA_BLUE, scroll_offset=None)

    d.req(3, "支持自然语言交互（如“这个料号近半年改过几次、改了什么”）")
    d.sub('也能直接问：<span class="hl-data">KT0469</span> 近半年改过几次、改了什么。')
    d.nav("#/nlq")
    d.click("[data-q]", hold_after=1.8)
    d.spot([{"sel": "#log > *", "last": True}], color=DATA_BLUE, scroll_offset=None)


def chapter_4(d: DemoDirector, page: Page) -> None:
    """规则 1：退回后修改重提，Diff 决定重审范围；上游改价让财务意见失效。"""
    d.req(4, "退回后能否修改重提；全部重审还是仅受影响部门重审")
    d.sub('退回后可修改重提：只改费用承担，就<span class="hl-core">只重审业务和财务</span>，其余意见保留。')
    d.search_go(VETO_ECN, tab="rules")
    d.select('#resub select[name="cost_bearer"]', "客户承担", hold_after=0.2)
    d.click('[data-act="r1-preview"]', hold_after=0.7)
    d.spot("#r1-result", color=CORE_ORANGE, scroll_offset=320)

    carton_price_change()
    d.req(4, "原已通过的意见保留还是失效", "上游改价 → 财务已签意见自动失效")
    d.sub('采购一改报价，<span class="hl-core">财务已签意见自动失效</span>，必须重算。')
    d.search_go(CARTON, tab="review")
    d.spot([{"sel": "table.tbl tbody tr", "text": "财务部"}, {"sel": ".review-log"}], color=CORE_ORANGE, scroll_offset=340)


def chapter_5(d: DemoDirector, page: Page) -> None:
    """规则 2：SLA 催办与逐级升级；不在岗代办；分段计时。"""
    d.req(5, "审批与反馈的处理时限、提醒频率、超时升级对象")
    d.sub('审批时限 <span class="hl-data">24 小时</span>：到 <span class="hl-data">75%</span> 催办，超时升级主管，超两倍<span class="hl-core">升级到变更总负责人</span>。')
    d.search_go(FIN_ECN, tab="rules")
    d.scroll_to_element("#sla-form", top_offset=560)
    # 输入框 step=0.5、起点 28.8（24h×1.2），52.8 合法且超过 2 倍时限 → 升级到变更总负责人
    d.type('#sla-form input[name="hours"]', "52.8", replace=True, delay_ms=60)
    d.click("#sla-form button.btn-warn", hold_after=0.8)
    d.spot([{"sel": ".section-title", "text": "催办 / 升级事件", "closest": ".col", "child": ".table-wrap"}],
           color=CORE_ORANGE, scroll_offset=360)

    d.req(5, "人员不在岗时的代办或转交方式", "审批、旧料消耗、现场执行分段计时")
    d.sub('不在岗可<span class="hl-core">授权代办</span>；旧料获准消耗期<span class="hl-data">单独计时</span>，不算员工逾期。')
    d.spot([{"sel": ".tbl.compact", "text": "原处理人 → 代办人"}], color=DATA_BLUE, scroll_offset=360, hold=1.6)
    d.spot([{"sel": ".card-h h3", "text": "规则 2", "closest": ".card", "child": ".card-b"}], color=DATA_BLUE, scroll_offset=None)


def chapter_6(d: DemoDirector, page: Page) -> None:
    """规则 3：三个 100% 结案门禁 → 整改后结案 → 电子签章归档单。"""
    d.req(6, "执行部门反馈完成、存量处置结束、问题处理完毕才能关闭", "首单错用旧图、报废差额都会被拦")
    d.sub('全员已签收，<span class="hl-core">结案却被拦下</span>：首张工单用了旧图，报废批 <span class="hl-data">10 只</span>只过账 <span class="hl-data">6 只</span>。')
    d.switch_role(ROLE_QC)
    d.search_go(EXEC_ECN, tab="exec")
    d.spot(".gates", color=CORE_ORANGE, scroll_offset=200, hold=0.6)
    d.click('[data-act="close-exec"]', hold_after=0.8)
    d.spot(".gates", color=CORE_ORANGE, scroll_offset=200)

    fix_execution_demo()
    d.req(6, "关闭操作人与审核权限", "只有品质部或变更总负责人能结案")
    d.sub('补齐凭证、整改复检后<span class="hl-core">门禁全绿</span>，品质部才能结案。')
    d.click('[data-act="reload"]', hold_after=0.8)
    d.spot(".gates", color=DATA_BLUE, scroll_offset=200, hold=0.7)
    d.click('[data-act="close-exec"]', hold_after=0.9)

    d.req(6, "关闭操作人与审核权限", "结案生成 YL-RD4-001 电子签章归档单")
    d.sub('并生成 <span class="hl-data">YL-RD4-001</span> <span class="hl-core">电子签章归档单</span>。')
    d.click('[data-act="print-form"]', hold_after=0.8)
    d.spot("#yl-printable-sheet", color=CORE_ORANGE, scroll_offset=None, hold=1.0)
    d.click(".modal-h [data-close]", hold_after=0.3)


def chapter_7_8_9(d: DemoDirector, page: Page) -> None:
    """延伸：BOM 上下游 → 齐套校验 → 排产重排与确认 / 回退。"""
    d.req(7, "向上追溯供应商、采购在途；向下识别半成品、成品与客户交付批次")
    d.sub('从纸箱料号出发，向上追到<span class="hl-data">供应商和在途采购</span>，向下追到<span class="hl-data">成品和客户批次</span>。')
    d.switch_role(ROLE_PLAN)
    d.nav("#/supply")
    d.spot(".graph-wrap", color=DATA_BLUE, scroll_offset=230, hold=1.4)
    d.spot([{"sel": ".graph-wrap"}, {"sel": ".grid.g3.mt12"}], color=DATA_BLUE, scroll_offset=None)

    d.req(8, "核对库存、在制、在途与工单需求，算齐套率与缺料项，给出预警及替代／挪用建议")
    d.sub('重算受影响工单<span class="hl-data">齐套率</span>，列出缺料，给出催交、替代或挪用建议。')
    d.spot([{"sel": "#sandbox .grid.g4"}], color=DATA_BLUE, scroll_offset=180)

    d.req(9, "变更触发工单调整与交期重算，给出重排前后对比")
    d.sub('模拟重排，对比<span class="hl-data">延期订单、产线负荷和换线成本</span>。')
    d.click('[data-sb="simulate"]', hold_after=1.0)
    d.spot([{"sel": "#sandbox .grid.g4", "text": "延期订单数"}], color=DATA_BLUE, scroll_offset=160, hold=1.2)
    d.spot(".gantt", color=DATA_BLUE, scroll_offset=160)

    d.req(9, "保留人工确认与回退", "变更 → 齐套 → 重排 闭环打通")
    d.sub('计划部<span class="hl-core">确认才生效，可一键回退</span>；变更、齐套、重排形成<span class="hl-core">闭环</span>。')
    d.click('[data-sb="CONFIRM"]', hold_after=0.8)
    d.spot([{"sel": '[data-sb="simulate"]', "closest": "div"}, {"sel": "#sandbox .grid.g4", "text": "延期订单数"}],
           color=CORE_ORANGE, scroll_offset=200)


def record_live_demo() -> tuple[Path, list[tuple[float, Path, float, str, int]], float, float]:
    """录屏。返回 (webm, 配音时间轴, 正片时长, 片首加载时长)；配音时间轴按挂钟以正片开始为 0，并带同步标记序号。"""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for f in RAW_DIR.glob("*.webm"):
        f.unlink()
    if DRAFT:
        for f in SNAP_DIR.glob("*.png"):
            f.unlink()
    seed_demo_state()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            record_video_dir=str(RAW_DIR),
            record_video_size={"width": WIDTH, "height": HEIGHT},
        )
        context.add_init_script(overlay_script())
        page = context.new_page()
        t_video = time.perf_counter()  # 录屏从建页开始；加载阶段在合成时裁掉
        page.goto(f"{BASE_URL}/#/", wait_until="networkidle")
        page.evaluate("localStorage.setItem('pcic.role', JSON.stringify({ dept: '业务部', actor: '洪佳萍' }));")
        page.reload(wait_until="networkidle")
        d = DemoDirector(page, time.perf_counter())
        lead_in = d.t0 - t_video
        d.wait(0.6)

        for idx, chapter in enumerate([chapter_1, chapter_2, chapter_3, chapter_4, chapter_5, chapter_6, chapter_7_8_9], 1):
            print(f"  [Chapter {chapter.__name__}]", flush=True)
            chapter(d, page)

        d.finish_reqs("九项赛题要求逐项演示完毕")
        d.sub("")
        d.wait(0.6)
        d.snap()

        video_path = Path(page.video.path())
        total_elapsed = d.elapsed()
        context.close()
        browser.close()
        return video_path, d.audio_timeline, total_elapsed, lead_in


# =====================================================================
# 4. 片头 / 片尾卡片
# =====================================================================
def draw_grid_background(color_a: tuple[int, int, int], color_b: tuple[int, int, int]) -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), (242, 246, 252))
    draw = ImageDraw.Draw(img)
    for x in range(0, WIDTH, 48):
        draw.line([(x, 0), (x, HEIGHT)], fill=(228, 235, 246), width=1)
    for y in range(0, HEIGHT, 48):
        draw.line([(0, y), (WIDTH, y)], fill=(228, 235, 246), width=1)
    draw.rectangle([0, 0, WIDTH, 10], fill=color_a)
    draw.rectangle([WIDTH // 2, 0, WIDTH, 10], fill=color_b)
    return img


def hex_rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def draw_nine_items(draw: ImageDraw.ImageDraw, top: int, checked: bool) -> None:
    """三列：三层必做 / 开放规则 / 延伸方向，每列 3 项（统一主蓝 / 数据蓝 / 核心橙）。"""
    columns = [
        ("三层必做", PRIMARY, [1, 2, 3]),
        ("开放设计规则 · 必做", DATA_BLUE, [4, 5, 6]),
        ("延伸方向 · 加分项", CORE_ORANGE, [7, 8, 9]),
    ]
    col_w, gap, left = 520, 40, (WIDTH - (520 * 3 + 40 * 2)) // 2
    for ci, (head, hex_c, items) in enumerate(columns):
        color = hex_rgb(hex_c)
        x0 = left + ci * (col_w + gap)
        draw.rounded_rectangle([x0, top, x0 + col_w, top + 360], radius=18, fill=(255, 255, 255), outline=(203, 213, 225), width=2)
        draw.rectangle([x0, top, x0 + col_w, top + 8], fill=color)
        draw.text((x0 + 28, top + 26), head, font=font(26, bold=True), fill=color)
        for ri, n in enumerate(items):
            y = top + 92 + ri * 86
            draw.ellipse([x0 + 28, y, x0 + 80, y + 52], fill=hex_rgb(CORE_ORANGE) if checked else color)
            if checked:  # 雅黑没有 ✓ 字形，用线段画勾
                draw.line([(x0 + 41, y + 27), (x0 + 51, y + 37), (x0 + 68, y + 17)], fill=(255, 255, 255), width=6, joint="curve")
            else:
                f = font(28, bold=True)
                tw = draw.textlength(str(n), font=f)
                draw.text((x0 + 54 - tw / 2, y + 7), str(n), font=f, fill=(255, 255, 255))
            name = CHAPTERS[n][1].split(" · ", 1)[0]
            draw.text((x0 + 100, y + 8), f"{n}. {name}", font=font(27, bold=True), fill=(15, 23, 42))


def make_title_card(path: Path) -> None:
    img = draw_grid_background(hex_rgb(PRIMARY), hex_rgb(DATA_BLUE))
    draw = ImageDraw.Draw(img)
    draw.text((120, 120), "PCIC · 生产变更智能协同系统", font=font(76, bold=True), fill=(15, 23, 42))
    draw.text((124, 222), "溪数坊第八期 Hello Hackathon · 慈溪市甬联电子有限公司真实业务赛题", font=font(28), fill=(71, 85, 105))
    draw.rounded_rectangle([120, 300, 760, 360], radius=30, fill=(224, 242, 254), outline=hex_rgb(PRIMARY), width=2)
    draw.text((150, 312), "按赛题 9 项要求逐项演示", font=font(30, bold=True), fill=hex_rgb(PRIMARY))
    draw_nine_items(draw, 420, checked=False)
    img.save(path)


def make_outro_card(path: Path) -> None:
    img = draw_grid_background(hex_rgb(PRIMARY), hex_rgb(CORE_ORANGE))
    draw = ImageDraw.Draw(img)
    title = "9 项要求全部可运行演示"
    f = font(72, bold=True)
    draw.text(((WIDTH - draw.textlength(title, font=f)) / 2, 150), title, font=f, fill=(15, 23, 42))
    sub = "PCIC · 生产变更智能协同系统 —— 感谢各位评委"
    f2 = font(32, bold=True)
    draw.text(((WIDTH - draw.textlength(sub, font=f2)) / 2, 260), sub, font=f2, fill=hex_rgb(PRIMARY))
    draw_nine_items(draw, 380, checked=True)
    img.save(path)


def make_card_mp4(img_path: Path, mp4_path: Path, duration: float, sub_text: str) -> None:
    mp3_path, tts_dur, spoken = synthesize_tts(sub_text)
    actual_dur = round(max(duration, tts_dur + 0.75), 2)
    print(f"  [Card TTS | {tts_dur:4.2f}s -> clip {actual_dur:4.2f}s] {spoken}", flush=True)

    img = Image.open(img_path).convert("RGBA")
    draw = ImageDraw.Draw(img)
    f_sub = font(28, bold=True)
    tw = int(draw.textlength(sub_text, font=f_sub))
    box_w = min(WIDTH - 120, tw + 72)
    bx1 = (WIDTH - box_w) // 2
    by2 = HEIGHT - 32
    by1 = by2 - 62
    draw.rounded_rectangle([bx1, by1, bx1 + box_w, by2], radius=14, fill=(*hex_rgb(SUB_BG), 240), outline=(255, 255, 255, 50), width=2)
    draw.text(((WIDTH - tw) // 2, by1 + 12), sub_text, font=f_sub, fill=(255, 255, 255, 255))
    framed = img_path.with_name(img_path.stem + "_sub.png")
    img.convert("RGB").save(framed)

    cmd = [ffmpeg(), "-y", "-loop", "1", "-i", str(framed)]
    if mp3_path:
        cmd.extend(["-i", str(mp3_path)])
    cmd.extend(["-t", str(actual_dur), "-vf", f"scale={WIDTH}:{HEIGHT},fps=30,fade=t=in:st=0:d=0.45,fade=t=out:st={actual_dur-0.45:.2f}:d=0.45"])
    if mp3_path:
        cmd.extend(["-af", "adelay=250|250,apad", "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS)])
    cmd.extend(["-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p", str(mp4_path)])
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ensure_title_outro_cards() -> tuple[Path, Path]:
    intro_png, outro_png = TMP_DIR / "intro_day.png", TMP_DIR / "outro_day.png"
    make_title_card(intro_png)
    make_outro_card(outro_png)
    intro_mp4, outro_mp4 = TMP_DIR / "intro.mp4", TMP_DIR / "outro.mp4"
    make_card_mp4(intro_png, intro_mp4, 3.5, INTRO_LINE)
    make_card_mp4(outro_png, outro_mp4, 3.5, OUTRO_LINE)
    return intro_mp4, outro_mp4


# =====================================================================
# 5. 配音预热、混音与封装
# =====================================================================
def prewarm_all_tts() -> None:
    """录屏前先把全部字幕的配音合成好并缓存，录屏时不再等网络。"""
    subs = re.findall(r"d\.sub\('([^']+)'\)", Path(__file__).read_text(encoding="utf-8"))
    print(f"  [TTS Prewarm] {len(subs)} subtitle clips ({TTS_VOICE}, rate={TTS_RATE})", flush=True)
    total = 0.0
    for idx, s in enumerate(subs, 1):
        _, dur, spoken = synthesize_tts(s)
        total += dur
        print(f"    [{idx:02d}/{len(subs):02d}] ({dur:4.2f}s) {spoken}", flush=True)
    print(f"  [TTS Prewarm] narration total {total:.1f}s", flush=True)


def sync_to_video(live_webm: Path, audio_timeline: list[tuple[float, Path, float, str, int]], lead_in: float
                  ) -> tuple[float, list[tuple[float, Path, float]]]:
    """逐帧解码同步标记，得到正片在 webm 里的起点，以及每句配音在正片里的起始时刻。
    解码失败的句子退回挂钟时间（并告警）。"""
    # 每帧把标记条缩成 MARK_BITS×1 的灰度像素（每格一个均值），再按黑白阈值解码
    raw = subprocess.check_output([
        ffmpeg(), "-v", "error", "-i", str(live_webm),
        "-vf", f"fps={MARK_FPS},crop={MARK_W}:{MARK_H - 4}:{MARK_X}:{MARK_Y + 2},scale={MARK_BITS}:1:flags=area",
        "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ])
    marks = [decode_mark(raw[i:i + MARK_BITS]) for i in range(0, len(raw) - MARK_BITS + 1, MARK_BITS)]
    first: dict[int, float] = {}
    last = -1
    for f in range(len(marks) - 2):  # 连续三帧一致、且序号递增才算出现，过滤偶发误解码
        k = marks[f]
        if k is not None and k > last and k == marks[f + 1] == marks[f + 2]:
            first[k] = f / MARK_FPS
            last = k
    start = first.get(0)
    if start is None:
        print(f"  [WARN] 未检测到同步标记，按挂钟对齐（片首裁 {lead_in:.2f}s）", flush=True)
        return lead_in, [(t, mp3, dur) for t, mp3, dur, _, _ in audio_timeline]
    synced, drift = [], []
    for wall, mp3, dur, spoken, mark in audio_timeline:
        if mark in first:
            t = first[mark] - start
            drift.append(t - wall)
        else:
            t = wall
            print(f"  [WARN] 同步标记 {mark} 未检出，按挂钟放置：{spoken}", flush=True)
        synced.append((t, mp3, dur))
    if drift:
        print(f"[Sync] 正片起点 {start:.2f}s；录屏相对挂钟偏差 {min(drift):+.2f}s ~ {max(drift):+.2f}s，已按画面对齐", flush=True)
    return start, synced


def build_live_wav(audio_timeline: list[tuple[float, Path, float]], total_duration_sec: float, wav_path: Path) -> None:
    frame_bytes = CHANNELS * SAMPLE_WIDTH
    max_end = max([start + dur for start, _, dur in audio_timeline], default=0.0)
    total_sec = max(total_duration_sec + 1.0, max_end + 1.0)
    master_pcm = bytearray(int(math.ceil(total_sec * SAMPLE_RATE)) * frame_bytes)
    for start_sec, mp3_path, _ in audio_timeline:
        raw_pcm = subprocess.check_output(
            [ffmpeg(), "-v", "error", "-i", str(mp3_path), "-f", "s16le", "-acodec", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS), "-"]
        )
        byte_start = max(0, int(start_sec * SAMPLE_RATE)) * frame_bytes
        byte_end = min(len(master_pcm), byte_start + len(raw_pcm))
        if byte_end > byte_start:
            master_pcm[byte_start:byte_end] = raw_pcm[: byte_end - byte_start]
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(master_pcm)


def mux_final_video(
    intro_mp4: Path, live_webm: Path, outro_mp4: Path,
    audio_timeline: list[tuple[float, Path, float, str, int]], total_elapsed: float, lead_in: float,
) -> None:
    start, synced = sync_to_video(live_webm, audio_timeline, lead_in)
    live_wav = TMP_DIR / "live_audio.wav"
    print(f"[Audio] Mixing {len(synced)} voiceover clips ({total_elapsed:.2f}s)...", flush=True)
    build_live_wav(synced, total_elapsed, live_wav)

    live_mp4 = TMP_DIR / "live_clean.mp4"
    print("[Encode] Live capture + voiceover -> 1080p H.264 + AAC...", flush=True)
    # 抹掉同步标记；四周多留几像素，盖住编码时溢出的颜色（下边界不能碰到画面最后一行）
    delogo = f"delogo=x={MARK_X - 1}:y={MARK_Y - 3}:w={MARK_W + 3}:h={min(MARK_H + 5, HEIGHT - MARK_Y + 2)}"
    subprocess.run(
        [ffmpeg(), "-y", "-ss", f"{start:.3f}", "-i", str(live_webm), "-i", str(live_wav),
         "-vf", f"{delogo},scale={WIDTH}:{HEIGHT},fps=30,fade=t=in:st=0:d=0.35",
         "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS), "-shortest", str(live_mp4)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    concat_list = TMP_DIR / "concat.txt"
    concat_list.write_text(f"file '{intro_mp4.as_posix()}'\nfile '{live_mp4.as_posix()}'\nfile '{outro_mp4.as_posix()}'\n", encoding="utf-8")
    print(f"[Concat] Intro + Live + Outro -> {OUTPUT_MP4.name}...", flush=True)
    subprocess.run(
        [ffmpeg(), "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
         "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS), "-movflags", "+faststart", str(OUTPUT_MP4)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print(f"[Done] {OUTPUT_MP4} ({OUTPUT_MP4.stat().st_size / (1024 * 1024):.2f} MB)", flush=True)


def parse_args() -> None:
    """命令行参数：工作目录、输出文件、后端端口、草稿模式。"""
    global TMP_DIR, RAW_DIR, TTS_DIR, SNAP_DIR, DB_PATH, OUTPUT_MP4, PORT, BASE_URL, DRAFT
    ap = argparse.ArgumentParser(description="PCIC 演示视频：按赛题 9 项要求真浏览器实时录屏 + 需求气泡 + 字幕 + 配音，合成 1080p MP4")
    ap.add_argument("--out", type=Path, default=None, help="输出 MP4（默认 tools/demo-video/PCIC_演示视频_实操版.mp4）")
    ap.add_argument("--work-dir", type=Path, default=TMP_DIR, help="中间文件与 TTS 缓存目录（默认 tmp/demo-video）")
    ap.add_argument("--port", type=int, default=0, help="临时本地后端端口（默认 0 = 自动选空闲端口；指定的端口被占用时也会自动换）")
    ap.add_argument("--draft", action="store_true", help="草稿：不配音、不合成成片，每句字幕切换前截图到 <work-dir>/snaps/")
    args = ap.parse_args()
    TMP_DIR = args.work_dir.resolve()
    RAW_DIR = TMP_DIR / "raw"
    TTS_DIR = TMP_DIR / "tts_cache"
    SNAP_DIR = TMP_DIR / "snaps"
    DB_PATH = TMP_DIR / "demo_live.sqlite3"
    OUTPUT_MP4 = (args.out or OUTPUT_MP4).resolve()
    OUTPUT_MP4.parent.mkdir(parents=True, exist_ok=True)
    PORT = args.port
    BASE_URL = f"http://127.0.0.1:{PORT}"
    DRAFT = args.draft


def main() -> None:
    parse_args()
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    if not DRAFT:
        print("[1/5] Title & outro cards...", flush=True)
        intro_mp4, outro_mp4 = ensure_title_outro_cards()
        print("[2/5] Pre-warming subtitle voiceovers...", flush=True)
        prewarm_all_tts()
    print("[3/5] Starting local PCIC backend...", flush=True)
    server = start_backend()
    try:
        print("[4/5] Recording live browser demo...", flush=True)
        live_webm, audio_timeline, total_elapsed, lead_in = record_live_demo()
    finally:
        server.should_exit = True
    if DRAFT:
        print(f"[Draft] live {total_elapsed:.1f}s · video {live_webm} · snapshots {SNAP_DIR}", flush=True)
        return
    print("[5/5] Encoding final 1080p MP4...", flush=True)
    mux_final_video(intro_mp4, live_webm, outro_mp4, audio_timeline, total_elapsed, lead_in)


if __name__ == "__main__":
    main()
