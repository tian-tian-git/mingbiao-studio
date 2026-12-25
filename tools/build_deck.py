#!/usr/bin/env python3
"""构建 9 页 16:9 初赛演示 PDF，并在可用时输出可编辑 PPTX。"""

from __future__ import annotations

import json
import math
from pathlib import Path

from pypdf import PdfReader
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
DELIVERABLES = ROOT / "deliverables"
PDF_PATH = DELIVERABLES / "明标Studio_OpenCSG盐城赛_初赛演示.pdf"
PPTX_PATH = DELIVERABLES / "明标Studio_OpenCSG盐城赛_初赛演示.pptx"
SNAPSHOT_PATH = ROOT / "web" / "demo_report.json"
EXPECTED_PATH = ROOT / "tests" / "fixtures" / "expected_results.json"
SCREENSHOT_PATH = ROOT / "screenshots" / "01_console.png"
FONT_CANDIDATES = (
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/simhei.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
)
PAGE_W, PAGE_H = 960.0, 540.0
INK = HexColor("#162C2B")
MUTED = HexColor("#5E706E")
GREEN = HexColor("#167A68")
MINT = HexColor("#DDF0E9")
AMBER = HexColor("#B16B20")
PAPER = HexColor("#F4F7F5")
WHITE = HexColor("#FFFFFF")
LINE = HexColor("#D8E2DE")


def register_font() -> str:
    errors = []
    for path in FONT_CANDIDATES:
        if not path.is_file():
            continue
        try:
            pdfmetrics.registerFont(TTFont("MingBiaoCJK", str(path), subfontIndex=0))
            return "MingBiaoCJK"
        except Exception as exc:
            errors.append(f"{path}: {exc}")
    raise RuntimeError("未找到可嵌入的指定 CJK 字体；" + " | ".join(errors))


def load_snapshot() -> tuple[dict | None, str]:
    if not SNAPSHOT_PATH.is_file():
        return None, "待生成：未找到 web/demo_report.json；请先运行 python tools/build_static_snapshot.py"
    try:
        data = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("images"), list):
            raise ValueError("快照缺少 images 数组")
        return data, "实测来源：web/demo_report.json"
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return None, f"待生成：快照无法解析（{str(exc)[:100]}）"


def snapshot_metrics(snapshot: dict | None) -> dict[str, str]:
    if snapshot is None:
        return {
            "accuracy": "待生成",
            "accuracy_note": "12 样例预期匹配率将在真实快照就绪后计算",
            "elapsed": "待生成",
            "batch": "待生成",
            "tokens": "待生成",
            "cost": "待生成",
            "summary": "待生成",
            "generated_at": "待生成",
            "live_status": "OpenCSG 代码已接入；当前无实时成功调用快照，待脱敏联调",
        }
    summary = snapshot.get("summary", {})
    images = snapshot.get("images", [])
    expected = json.loads(EXPECTED_PATH.read_text(encoding="utf-8")) if EXPECTED_PATH.is_file() else {}
    by_filename = {str(item.get("file_name")): item for item in images}
    matched = 0
    compared = 0
    for sid, expectation in expected.items():
        actual = next((item for item in images if item.get("sample_id") == sid), None)
        actual = actual or by_filename.get(expectation.get("filename"))
        if actual is None:
            continue
        compared += 1
        actual_rules = {str(issue.get("rule_id")) for issue in actual.get("issues", [])}
        required_rules = set(expectation.get("key_rule_ids", []))
        if (
            actual.get("overall_status") == expectation.get("expected_status")
            and actual.get("metadata_label_count") == expectation.get("metadata_label_count")
            and required_rules.issubset(actual_rules)
        ):
            matched += 1
    if len(expected) == 12 and compared == 12:
        accuracy = f"{matched}/12 · {matched / 12:.1%}"
        accuracy_note = "状态 + 隐式标识份数 + 关键规则 ID 全部匹配才计为正确"
    else:
        accuracy = "待生成"
        accuracy_note = f"完整准确率需 12/12 快照；当前可比对 {compared}/12，暂不计最终准确率"
    elapsed = summary.get("average_elapsed_ms")
    batch = summary.get("batch_elapsed_ms")
    tokens = summary.get("total_tokens")
    cost = summary.get("cost_cny")
    mode = snapshot.get("analysis_mode", "local_rules")
    live_status = (
        "快照含 OpenCSG 实时调用记录；详见脱敏 model_call_log"
        if snapshot.get("model_call_log")
        else "当前快照为本地规则结果；OpenCSG 实时成功率待复赛联调压测"
    )
    return {
        "accuracy": accuracy,
        "accuracy_note": accuracy_note,
        "elapsed": f"{float(elapsed):.3f} ms / 图" if elapsed is not None else "快照未记录",
        "batch": f"{float(batch):.3f} ms / 批" if batch is not None else "快照未记录",
        "tokens": f"{int(tokens):,}" if tokens is not None else "快照未记录",
        "cost": f"¥{float(cost):.8f}" if cost is not None else "快照未记录",
        "summary": f"{summary.get('total', 0)} 张：通过 {summary.get('pass', 0)} / 警告 {summary.get('warn', 0)} / 不通过 {summary.get('fail', 0)}",
        "generated_at": str(snapshot.get("generated_at", "快照未记录")),
        "live_status": live_status + ("；live_opencsg" if mode == "live_opencsg" else "；local_rules"),
    }


def cost_model() -> dict[str, float]:
    vlm_per_image = (1200 * 4.4 + 200 * 17.6) / 1_000_000
    vlm_100 = 100 * vlm_per_image
    grouped_text = 20 * (1500 * 1.1 + 600 * 4.4) / 1_000_000
    single_text = 100 * (500 * 1.1 + 250 * 4.4) / 1_000_000
    grouped_total = vlm_100 + grouped_text
    single_total = vlm_100 + single_text
    return {
        "vlm_per_image": vlm_per_image,
        "vlm_100": vlm_100,
        "grouped_text": grouped_text,
        "single_text": single_text,
        "grouped_total": grouped_total,
        "single_total": single_total,
        "grouped_images_20": math.floor(20 / (grouped_total / 100)),
        "single_images_20": math.floor(20 / (single_total / 100)),
    }


def wrapped(c: canvas.Canvas, text: str, x: float, y: float, width: float, size: float = 13,
            color=INK, leading: float | None = None) -> float:
    leading = leading or size * 1.55
    c.setFont("MingBiaoCJK", size)
    c.setFillColor(color)
    for paragraph in str(text).split("\n"):
        line = ""
        for char in paragraph:
            candidate = line + char
            if line and pdfmetrics.stringWidth(candidate, "MingBiaoCJK", size) > width:
                c.drawString(x, y, line)
                y -= leading
                line = char
            else:
                line = candidate
        c.drawString(x, y, line)
        y -= leading
    return y


def card(c: canvas.Canvas, x: float, y: float, w: float, h: float, fill=WHITE, stroke=LINE) -> None:
    c.setFillColor(fill)
    c.setStrokeColor(stroke)
    c.setLineWidth(0.8)
    c.roundRect(x, y, w, h, 14, fill=1, stroke=1)


def pill(c: canvas.Canvas, text: str, x: float, y: float, fill=MINT, color=GREEN) -> None:
    width = pdfmetrics.stringWidth(text, "MingBiaoCJK", 10) + 22
    c.setFillColor(fill)
    c.roundRect(x, y, width, 24, 12, fill=1, stroke=0)
    c.setFillColor(color)
    c.setFont("MingBiaoCJK", 10)
    c.drawCentredString(x + width / 2, y + 7, text)


def base_page(c: canvas.Canvas, number: int, title: str, section: str) -> None:
    c.setFillColor(PAPER)
    c.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
    c.setFillColor(GREEN)
    c.rect(0, 0, 8, PAGE_H, fill=1, stroke=0)
    c.setFont("MingBiaoCJK", 10)
    c.drawString(48, 506, f"0{number}  /  {section}")
    c.setFillColor(INK)
    c.setFont("MingBiaoCJK", 27)
    c.drawString(48, 466, title)
    c.setStrokeColor(LINE)
    c.line(48, 446, 912, 446)
    c.setFillColor(MUTED)
    c.setFont("MingBiaoCJK", 9)
    c.drawString(48, 26, "明标 Studio  ·  OpenCSG 盐城赛初赛")
    c.drawRightString(912, 26, f"{number} / 9")


def bullets(c: canvas.Canvas, items: list[str], x: float, y: float, width: float,
            size: float = 12, color=INK, gap: float = 9) -> float:
    for item in items:
        c.setFillColor(GREEN)
        c.circle(x + 4, y + 4, 3, fill=1, stroke=0)
        y = wrapped(c, item, x + 17, y, width - 17, size, color, size * 1.55) - gap
    return y


def stat(c: canvas.Canvas, x: float, y: float, w: float, label: str, value: str, note: str = "") -> None:
    card(c, x, y, w, 92)
    c.setFillColor(MUTED)
    c.setFont("MingBiaoCJK", 10)
    c.drawString(x + 18, y + 67, label)
    c.setFillColor(INK)
    c.setFont("MingBiaoCJK", 20)
    c.drawString(x + 18, y + 38, value)
    if note:
        wrapped(c, note, x + 18, y + 17, w - 36, 8.5, MUTED, 11)


def draw_cover(c: canvas.Canvas) -> None:
    c.setFillColor(HexColor("#102E2C"))
    c.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
    c.setStrokeColor(HexColor("#2E5D55"))
    c.setLineWidth(1)
    for radius in (90, 145, 205, 275):
        c.circle(850, 470, radius, fill=0, stroke=1)
    c.setFillColor(HexColor("#D7B879"))
    c.rect(52, 450, 52, 5, fill=1, stroke=0)
    c.setFont("MingBiaoCJK", 12)
    c.drawString(52, 480, "OPENCSG  ·  OPC 先锋挑战赛（盐城站）")
    c.setFillColor(WHITE)
    c.setFont("MingBiaoCJK", 48)
    c.drawString(52, 348, "明标 Studio")
    c.setFont("MingBiaoCJK", 26)
    c.drawString(52, 292, "让每一份 AI 素材合规出门")
    wrapped(c, "AI 图片发布合规体检与整改工作台", 54, 245, 520, 15, HexColor("#C5D9D3"))
    pill(c, "中小电商 / MCN / 内容团队", 52, 175, HexColor("#274943"), HexColor("#E5D4A9"))
    pill(c, "标识新规落地", 270, 175, HexColor("#274943"), HexColor("#E5D4A9"))
    c.setFillColor(HexColor("#A8C4BC"))
    c.setFont("MingBiaoCJK", 11)
    c.drawString(52, 74, "本地确定性规则 × OpenCSG 多模态与文本模型")
    c.drawString(52, 48, "显式提示核验  /  隐式标识溯源  /  可归档整改台账")
    c.setFont("MingBiaoCJK", 9)
    c.drawRightString(906, 34, "1 / 9")


def draw_policy(c: canvas.Canvas) -> None:
    base_page(c, 2, "痛点与政策窗口", "为什么现在需要明标")
    card(c, 48, 190, 410, 230)
    pill(c, "2025-09-01 施行", 68, 378)
    wrapped(c, "《标识办法》与 GB 45438—2025", 68, 346, 365, 18, INK)
    bullets(c, [
        "图片显式提示应位于边或角，文字高度 ≥ 画面最短边的 5%；起始提示与清晰字色需要可核验。",
        "附录 E 要求 7 个字符串字段；同一 AI 文件仅保留 1 份文件元数据隐式标识。",
        "XMP、tEXt、EXIF UserComment 等载体可能并存，重复也必须被发现。",
    ], 70, 302, 360, 11.5)
    card(c, 482, 190, 430, 230)
    pill(c, "常见踩坑", 502, 378, HexColor("#F5E9D8"), AMBER)
    bullets(c, [
        "“AI绘图”缺“生成/合成”；提示居中；53.9px 与 54px 的边界差异。",
        "修图另存后 XMP + tEXt 双份 AIGC；Label='0'；制作与传播要素不一致。",
        "人工核查难读二进制容器；简单脚本只查有无，无法统一状态、证据与整改台账。",
    ], 504, 342, 380, 12, gap=15)
    card(c, 48, 66, 864, 96, HexColor("#EAF2EE"), HexColor("#C8DED5"))
    wrapped(c, "传统人工核查：慢且不可复现   ｜   单纯 LLM 判定：像素与字段不应猜测   ｜   明标：确定性规则给结论，模型只做视觉定位与整改表达", 70, 126, 820, 13, GREEN, 22)


def draw_architecture(c: canvas.Canvas) -> None:
    base_page(c, 3, "方案架构：模型各司其职，规则掌握判定", "本地容器解析 + 几何规则 + OpenCSG")
    boxes = [
        (48, "本地确定性引擎", "PNG / JPEG / WebP 容器解析\n7 字段校验 · 载体去重检测\n真实像素字高与边角判定"),
        (356, "qwen3.7-plus", "OpenCSG 多模态模型\n识别画面提示文案\n输出文字框 bbox 与对比度"),
        (664, "deepseek-v4.1-flash-1214", "OpenCSG 快速文本模型\n把已确认问题翻译为整改步骤\n生成提示语与发布声明草稿"),
    ]
    for x, heading, body in boxes:
        card(c, x, 192, 248, 214)
        c.setFillColor(GREEN)
        c.circle(x + 28, 374, 9, fill=1, stroke=0)
        wrapped(c, heading, x + 20, 342, 208, 16, INK)
        wrapped(c, body, x + 20, 296, 208, 11.5, MUTED, 23)
    for x in (306, 614):
        c.setStrokeColor(GREEN)
        c.setLineWidth(2)
        c.line(x, 300, x + 36, 300)
        c.line(x + 28, 307, x + 36, 300)
        c.line(x + 28, 293, x + 36, 300)
    card(c, 48, 75, 864, 86, HexColor("#152F2D"), HexColor("#152F2D"))
    wrapped(c, "硬边界：不让 LLM 算像素，不让 LLM 推翻或修改确定性判定；模型不可用时显式告警并降级本地规则。", 72, 125, 816, 14, WHITE)
    wrapped(c, "输出：逐图状态 / 条款依据 / SHA-256 / Token 与成本 / 脱敏调用日志 / CSV·JSON·HTML 台账", 72, 93, 816, 11, HexColor("#BCD4CC"))


def draw_demo(c: canvas.Canvas) -> None:
    base_page(c, 4, "核心功能演示：一键载入 12 个典型样例", "从导入、体检到整改与导出")
    card(c, 48, 98, 594, 320)
    if SCREENSHOT_PATH.is_file():
        image = ImageReader(str(SCREENSHOT_PATH))
        iw, ih = image.getSize()
        scale = min(562 / iw, 288 / ih)
        w, h = iw * scale, ih * scale
        c.drawImage(image, 64 + (562 - w) / 2, 114 + (288 - h) / 2, w, h, preserveAspectRatio=True, mask="auto")
        c.setFillColor(MUTED)
        c.setFont("MingBiaoCJK", 9)
        c.drawString(66, 105, "真实产品截图：screenshots/01_console.png")
    else:
        c.setFillColor(HexColor("#EDF3F0"))
        c.roundRect(66, 130, 558, 252, 10, fill=1, stroke=0)
        c.setStrokeColor(HexColor("#AAC8BC"))
        c.setDash(5, 4)
        c.roundRect(82, 146, 526, 220, 8, fill=0, stroke=1)
        c.setDash()
        wrapped(c, "产品截图待生成", 250, 285, 220, 22, GREEN)
        wrapped(c, "请将真实浏览器截图保存为 screenshots/01_console.png，然后重跑本脚本嵌入。", 142, 240, 390, 12, MUTED, 22)
        c.setFillColor(MUTED)
        c.setFont("MingBiaoCJK", 9)
        c.drawString(66, 105, "当前未找到截图，不以界面 mock 冒充真实截图")
    card(c, 666, 98, 246, 320)
    wrapped(c, "12 情形覆盖", 686, 384, 200, 16, INK)
    bullets(c, [
        "合规 XMP / EXIF / 5% 边界",
        "无显式无隐式 / 2% 字高",
        "文案缺项 / 提示居中",
        "XMP + tEXt 重复 / Label='0'",
        "producer 角色不一致 / 中文 WARN",
        "dc:title 与其他 TC260 属性保留",
    ], 686, 344, 202, 10.5, gap=6)
    wrapped(c, "缩略图叠加文字框 → 详情查看 7 字段与载体 → 用户主动生成补标副本 → 导出归档台账", 48, 69, 864, 12, GREEN)


def draw_integration(c: canvas.Canvas) -> None:
    base_page(c, 5, "OpenCSG 模型接入与可审计调用", "OpenAI 兼容网关 · 环境变量鉴权 · 脱敏日志")
    card(c, 48, 260, 420, 158)
    wrapped(c, "端点与模型", 68, 386, 370, 16, INK)
    bullets(c, [
        "Base URL：https://opencsg.com/aigateway/v1\nChat Completions：/chat/completions",
        "视觉：qwen3.7-plus；文本：deepseek-v4.1-flash-1214",
        "OPENCSG_API_KEY 只从环境变量读取；网页与仓库不保存真实密钥。",
    ], 68, 348, 370, 10.5, gap=5)
    card(c, 492, 260, 420, 158)
    wrapped(c, "Vision 消息格式", 512, 386, 370, 16, INK)
    wrapped(c, '{"role":"user","content":[\n  {"type":"text","text":"只输出严格 JSON…"},\n  {"type":"image_url","image_url":{"url":"data:image/png;base64,…"}}\n]}', 512, 350, 374, 10.5, MUTED, 19)
    card(c, 48, 72, 864, 158, HexColor("#152F2D"), HexColor("#152F2D"))
    wrapped(c, "脱敏调用日志结构", 70, 196, 390, 15, WHITE)
    wrapped(c, "{model, endpoint_host, prompt_tokens, completion_tokens, cost_cny, latency_ms, request_id}", 70, 162, 808, 12, HexColor("#D8E8E2"))
    wrapped(c, "request_id 取响应 x-request-id 或本地 UUID；记录 SHA-256 与耗时，不记录 Authorization 或完整密钥。仅 429/5xx 短退避重试 ≤2 次，批次预算默认 ¥5。", 70, 123, 808, 11, HexColor("#BCD4CC"), 20)


def draw_results(c: canvas.Canvas, metrics: dict[str, str], source: str) -> None:
    base_page(c, 6, "测试与真实量化结果", "只展示快照中可复核的数据")
    stat(c, 48, 316, 272, "12 样例预期匹配率", metrics["accuracy"])
    stat(c, 344, 316, 272, "本地规则平均耗时", metrics["elapsed"])
    stat(c, 640, 316, 272, "整批本地耗时", metrics["batch"])
    card(c, 48, 172, 416, 116)
    wrapped(c, "快照汇总", 68, 256, 360, 14, INK)
    wrapped(c, metrics["summary"], 68, 222, 360, 13, GREEN)
    wrapped(c, f"Token：{metrics['tokens']}   ｜   模型成本：{metrics['cost']}", 68, 190, 360, 11, MUTED)
    card(c, 488, 172, 424, 116)
    wrapped(c, "判定口径与来源", 508, 256, 370, 14, INK)
    wrapped(c, metrics["accuracy_note"], 508, 224, 376, 10.5, MUTED, 18)
    wrapped(c, source + " + expected_results.json", 508, 187, 376, 9.5, GREEN)
    card(c, 48, 62, 864, 84, HexColor("#F0E8D9"), HexColor("#E6D6B9"))
    wrapped(c, "单批模型成本 = (VLM 输入×¥4.4 + VLM 输出×¥17.6 + 文本输入×¥1.1 + 文本输出×¥4.4) ÷ 1,000,000；每次按响应 usage 精确累计。", 68, 112, 820, 11.5, HexColor("#765224"))
    wrapped(c, f"快照生成时间：{metrics['generated_at']}。本地规则成本为 0 不代表已完成实时模型联调。", 68, 79, 820, 10, MUTED)


def draw_cost(c: canvas.Canvas) -> None:
    base_page(c, 7, "运行成本测算：100 张图约 ¥1 量级", "官方单价 · 明确假设 · 规划估算而非实测账单")
    costs = cost_model()
    wrapped(c, "共同假设：每图 1 次 VLM，输入 1,200 token、输出 200 token。单图 = (1200×4.4 + 200×17.6)÷1e6 = ¥0.0088；100 张 VLM = ¥0.88。", 48, 418, 864, 12, INK)
    card(c, 48, 190, 416, 200)
    pill(c, "方案 A · 每 5 张合并整改", 68, 346)
    wrapped(c, "20 次文本请求；每次输入 1,500、输出 600 token", 68, 314, 370, 11, MUTED)
    wrapped(c, f"文本成本 ¥{costs['grouped_text']:.4f}", 68, 274, 350, 14, INK)
    wrapped(c, f"100 张总成本 ¥{costs['grouped_total']:.4f}", 68, 238, 350, 20, GREEN)
    wrapped(c, f"20 元 Token 券约 {costs['grouped_images_20']:,} 张", 68, 204, 350, 11, MUTED)
    card(c, 488, 190, 424, 200)
    pill(c, "方案 B · 每图单独整改", 508, 346, HexColor("#F5E9D8"), AMBER)
    wrapped(c, "100 次文本请求；每次输入 500、输出 250 token", 508, 314, 370, 11, MUTED)
    wrapped(c, f"文本成本 ¥{costs['single_text']:.4f}", 508, 274, 350, 14, INK)
    wrapped(c, f"100 张总成本 ¥{costs['single_total']:.4f}", 508, 238, 350, 20, AMBER)
    wrapped(c, f"20 元 Token 券约 {costs['single_images_20']:,} 张", 508, 204, 350, 11, MUTED)
    card(c, 48, 70, 864, 88, HexColor("#EAF2EE"), HexColor("#C8DED5"))
    wrapped(c, "文本单价：输入 ¥1.1 / 输出 ¥4.4 每百万 token；VLM：输入 ¥4.4 / 输出 ¥17.6。合并整改更省，两种假设下 20 元约为 2,000 张量级。", 68, 126, 820, 12, GREEN)
    wrapped(c, "实际结算以 OpenCSG 响应 usage 为准；图片 token 随分辨率与平台计费口径变化，批次硬预算防止超支。", 68, 91, 820, 10.5, MUTED)


def draw_safety(c: canvas.Canvas) -> None:
    base_page(c, 8, "合规与安全设计", "把边界写进产品，而不是只写进声明")
    items = [
        (48, 260, "只做加标与整改", "仅在用户显式点击后生成补标副本；不去水印、不剥离标识、不清除元数据，不提供规避检测建议。"),
        (488, 260, "密钥与素材边界", "OPENCSG_API_KEY 仅从环境变量读取，不落仓库；不上传第三方隐私素材给非授权接口，生成式 AI 用于视觉识别与整改文案。"),
        (48, 88, "防 SSRF 与隐私泄露", "后端不接收任意外部图片 URL；只接受本地 base64 / data URL 或内置样例，单张 ≤8MB、单批 ≤30 张。"),
        (488, 88, "诚实降级与可复核", "每图标注 local_rules / live_opencsg 与 model_calls；模型失败显式告警，规则结论不被模型改写，报告保留 SHA-256 与条款依据。"),
    ]
    for x, y, heading, body in items:
        card(c, x, y, 424, 142)
        c.setFillColor(GREEN)
        c.roundRect(x + 20, y + 102, 34, 5, 2, fill=1, stroke=0)
        wrapped(c, heading, x + 20, y + 76, 380, 16, INK)
        wrapped(c, body, x + 20, y + 44, 380, 10.5, MUTED, 18)


def draw_roadmap(c: canvas.Canvas, metrics: dict[str, str]) -> None:
    base_page(c, 9, "赛期进展与复赛计划", "可演示 MVP → 联调压测 → 多形态扩展")
    card(c, 48, 92, 416, 324)
    pill(c, "当前 MVP", 68, 368)
    bullets(c, [
        "已实现本地 PNG/JPEG 元数据解析、7 字段校验、重复载体检测与像素几何规则。",
        "12 张精致样本、本地批处理、补标回读、CSV/JSON/HTML 台账与 9 页演示材料。",
        "OpenCSG OpenAI 兼容客户端：双模型、usage 成本、脱敏日志、重试与批次预算降级。",
        metrics["live_status"],
    ], 68, 326, 370, 11, gap=7)
    card(c, 488, 92, 424, 324)
    pill(c, "复赛前", 508, 368, HexColor("#F5E9D8"), AMBER)
    bullets(c, [
        "使用授权素材完成实时联调，记录模型成功率、P50/P95 延迟、重试与预算降级证据。",
        "扩充模糊提示、复杂背景与损坏容器测试；保留真实失败，不用静态快照冒充 Live。",
        "下一步扩展视频抽帧：起始画面、字高 ≥5%、持续 ≥2 秒的时间维度核查。",
        "探索小程序 / 浏览器插件形态，让发布前检查进入实际内容生产流程。",
    ], 508, 326, 376, 11, gap=8)
    wrapped(c, "明标 Studio：确定性证据链守住合规底线，OpenCSG 模型提升识别与整改效率。", 48, 59, 864, 13, GREEN)


def build_pdf(snapshot: dict | None, source: str) -> None:
    register_font()
    metrics = snapshot_metrics(snapshot)
    DELIVERABLES.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(PDF_PATH), pagesize=(PAGE_W, PAGE_H), pageCompression=1)
    c.setTitle("明标 Studio —— OpenCSG 盐城赛初赛演示")
    c.setAuthor("明标 Studio")
    pages = [
        lambda: draw_cover(c),
        lambda: draw_policy(c),
        lambda: draw_architecture(c),
        lambda: draw_demo(c),
        lambda: draw_integration(c),
        lambda: draw_results(c, metrics, source),
        lambda: draw_cost(c),
        lambda: draw_safety(c),
        lambda: draw_roadmap(c, metrics),
    ]
    for index, draw in enumerate(pages):
        draw()
        c.showPage()
        if index == len(pages) - 1:
            break
    c.save()


def pptx_content(metrics: dict[str, str], source: str) -> list[tuple[str, list[str]]]:
    costs = cost_model()
    return [
        ("明标 Studio —— 让每一份 AI 素材合规出门", ["目标用户：中小电商 / MCN / 内容团队", "痛点：标识新规落地", "本地确定性规则 × OpenCSG 多模态与文本模型"]),
        ("痛点与政策窗口", ["《标识办法》与 GB 45438—2025（2025-09-01 施行）", "字高 ≥5%、边/角起始提示；同一文件仅 1 份隐式标识", "AI绘图缺生成/合成、提示居中、XMP+tEXt 重复等常见踩坑", "人工慢且难读容器；单纯脚本无法统一证据与整改台账"]),
        ("方案架构图", ["本地确定性容器 / 几何规则引擎：读取文件、校验 7 字段、精确计算像素", "OpenCSG qwen3.7-plus：视觉定位与文案识别", "OpenCSG deepseek-v4.1-flash-1214：整改文案生成", "不让 LLM 算像素，不让 LLM 改判定"]),
        ("核心功能演示", ["一键载入 12 典型样例", "截图：screenshots/01_console.png" if SCREENSHOT_PATH.is_file() else "真实浏览器截图待生成：screenshots/01_console.png", "缩略图叠加文字框 → 7 字段与载体详情 → 主动补标 → 导出台账"]),
        ("OpenCSG 模型接入说明", ["端点：https://opencsg.com/aigateway/v1/chat/completions", "模型：qwen3.7-plus / deepseek-v4.1-flash-1214", "Vision 消息：text + image_url(data:image/...;base64,...)", "鉴权：OPENCSG_API_KEY 环境变量", "日志：model / endpoint_host / tokens / cost_cny / latency_ms / request_id"]),
        ("测试与真实量化结果", [f"12 样例预期匹配率：{metrics['accuracy']}", f"本地规则平均：{metrics['elapsed']}；整批：{metrics['batch']}", metrics["summary"], f"Token：{metrics['tokens']}；模型成本：{metrics['cost']}", f"数据来源：{source} + expected_results.json", "成本 = (VLM输入×4.4+VLM输出×17.6+文本输入×1.1+文本输出×4.4)÷1e6"]),
        ("运行成本测算（规划估算）", ["每图 VLM 输入 1200 / 输出 200：单图 ¥0.0088，100 张 ¥0.88", f"每 5 张合并：100 张总成本 ¥{costs['grouped_total']:.4f}；20 元约 {costs['grouped_images_20']} 张", f"每图整改：100 张总成本 ¥{costs['single_total']:.4f}；20 元约 {costs['single_images_20']} 张", "单价：VLM ¥4.4/¥17.6；文本 ¥1.1/¥4.4 每百万 token；实际按 usage 结算"]),
        ("合规与安全设计", ["只做加标与整改建议，绝不去标识", "密钥环境变量不落仓库；生成式 AI 用于视觉识别与整改文案", "防 SSRF：不接外部 URL；本地 base64 / 内置样例；限制大小与批量", "不上传第三方隐私素材给非授权接口；模式与 model_calls 如实披露"]),
        ("赛期进展与复赛计划", ["MVP：本地解析、几何规则、12 样例、批量报告、补标与导出", metrics["live_status"], "复赛：实时模型成功率与延迟压测，保留脱敏记录和真实失败", "扩展：视频抽帧显式标识核查；小程序 / 浏览器插件形态"]),
    ]


def build_pptx(metrics: dict[str, str], source: str) -> bool:
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.text import PP_ALIGN
        from pptx.util import Inches, Pt
    except ImportError:
        print("未安装 python-pptx：跳过可编辑 PPTX，PDF 不受影响")
        return False
    prs = Presentation()
    prs.slide_width = Inches(13.333333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]
    content = pptx_content(metrics, source)
    for number, (title, lines) in enumerate(content, start=1):
        slide = prs.slides.add_slide(blank)
        background = slide.background.fill
        background.solid()
        background.fore_color.rgb = RGBColor(244, 247, 245)
        band = slide.shapes.add_shape(1, 0, 0, Inches(0.10), prs.slide_height)
        band.fill.solid()
        band.fill.fore_color.rgb = RGBColor(22, 122, 104)
        band.line.fill.background()
        title_box = slide.shapes.add_textbox(Inches(0.65), Inches(0.45), Inches(12), Inches(0.75))
        paragraph = title_box.text_frame.paragraphs[0]
        paragraph.text = title
        paragraph.font.name = "Microsoft YaHei"
        paragraph.font.size = Pt(27 if number > 1 else 32)
        paragraph.font.bold = True
        paragraph.font.color.rgb = RGBColor(22, 44, 43)
        body = slide.shapes.add_textbox(Inches(0.75), Inches(1.55), Inches(11.7), Inches(4.9))
        frame = body.text_frame
        frame.word_wrap = True
        for index, line in enumerate(lines):
            p = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            p.text = line
            p.font.name = "Microsoft YaHei"
            p.font.size = Pt(18 if number == 1 else 16)
            p.font.color.rgb = RGBColor(54, 78, 74)
            p.space_after = Pt(18)
        if number == 4 and SCREENSHOT_PATH.is_file():
            slide.shapes.add_picture(str(SCREENSHOT_PATH), Inches(0.8), Inches(2.8), width=Inches(6.0))
        footer = slide.shapes.add_textbox(Inches(0.7), Inches(7.02), Inches(11.9), Inches(0.25))
        p = footer.text_frame.paragraphs[0]
        p.text = f"明标 Studio  ·  OpenCSG 盐城赛初赛                                             {number} / 9"
        p.font.name = "Microsoft YaHei"
        p.font.size = Pt(9)
        p.font.color.rgb = RGBColor(94, 112, 110)
        p.alignment = PP_ALIGN.LEFT
    prs.save(PPTX_PATH)
    reopened = Presentation(str(PPTX_PATH))
    assert len(reopened.slides) == 9
    for index, slide in enumerate(reopened.slides, start=1):
        text = "".join(shape.text for shape in slide.shapes if hasattr(shape, "text_frame"))
        assert any("\u4e00" <= char <= "\u9fff" for char in text), f"PPTX 第 {index} 页无中文文本"
    print(f"PPTX：{PPTX_PATH}（9 页，可编辑，中文文本自检通过）")
    return True


def validate_pdf() -> None:
    reader = PdfReader(str(PDF_PATH))
    assert len(reader.pages) == 9, f"PDF 页数错误：{len(reader.pages)}"
    for index, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        assert text.strip(), f"PDF 第 {index} 页文本为空"
        assert any("\u4e00" <= char <= "\u9fff" for char in text), f"PDF 第 {index} 页无可用中文文本"
        print(f"PDF 第 {index} 页：提取 {len(text.strip())} 字符，中文自检通过")


def main() -> None:
    snapshot, source = load_snapshot()
    metrics = snapshot_metrics(snapshot)
    build_pdf(snapshot, source)
    validate_pdf()
    print(f"PDF：{PDF_PATH}")
    build_pptx(metrics, source)
    if snapshot is None:
        print(source)
    else:
        print(f"量化结果已读取真实快照：{SNAPSHOT_PATH}")


if __name__ == "__main__":
    main()
