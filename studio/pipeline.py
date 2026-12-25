import base64
import hashlib
import json
import os
import time
from datetime import datetime, timezone

from . import RULESET_VERSION
from .geometry import evaluate_visual, issue
from .llm_client import LLMError, OpenCSGClient, extract_json
from .metadata import scan_metadata, validate_aigc_fields

SUGGESTED_TEXT = "人工智能生成内容"
RELEASE_STATEMENT = "本素材包含人工智能生成或合成内容，已按适用要求添加显式与隐式标识，发布前请再次核对画面与文件元数据。"


class BudgetTracker:
    def __init__(self, maximum):
        self.maximum = float(maximum)
        self.cost = 0.0

    @property
    def available(self):
        return self.cost < self.maximum

    def add(self, call_log):
        self.cost += float(call_log.get("cost_cny", 0))


def local_advice(result):
    steps = []
    ids = {item.get("rule_id") for item in result["issues"]}
    if "GB-6.1-missing" in ids:
        steps.append("在发布工具中补写一份符合附录 E 的 AIGC 文件元数据隐式标识，保留原始文件。")
    if "GB-6.1c-duplicate" in ids:
        steps.append("使用补标副本的重复合并选项，仅合并 AIGC 标识为一份，其他元数据保持不变。")
    if any(str(rule).startswith("GB-5.") for rule in ids):
        steps.append(f"在图片边或角添加“{SUGGESTED_TEXT}”，文字框高度至少为画面最短边的 5%，并确保清晰易辨。")
    if any(str(rule).startswith("GB-E-") for rule in ids):
        steps.append("按附录 E 修正七个字符串字段；Label 仅使用 1、2、3，制作与传播必填字段不可为空。")
    if not steps:
        steps.append("当前确定性检查未发现错误；发布前仍应人工复核实际渲染与目标平台要求。")
    return {
        "steps": steps,
        "release_statement": RELEASE_STATEMENT,
        "batch_order": ["先处理不通过项", "再复核警告项", "最后归档通过项及调用台账"],
    }


def inspect_image(name, data, media_type="image/png", role="producer", use_vlm=False,
                  use_llm_advice=False, client=None, budget=None, visual_hint=None):
    started = time.monotonic()
    client = client or OpenCSGClient()
    budget = budget or BudgetTracker(os.environ.get("MAX_BATCH_COST_CNY", "5.0"))
    metadata = scan_metadata(data, media_type)
    width, height = int(metadata.get("width") or 0), int(metadata.get("height") or 0)
    if width <= 0 or height <= 0:
        raise ValueError("无法读取图片真实像素尺寸")
    result = {
        "file_name": str(name),
        "sha256": hashlib.sha256(data).hexdigest(),
        "media_type": media_type,
        "width": width,
        "height": height,
        "shortest_side": min(width, height),
        "min_required_font_px": min(width, height) * 0.05,
        "metadata_label_count": len(metadata.get("carriers", [])),
        "metadata_labels": [],
        "metadata_carriers": metadata.get("carriers", []),
        "visual_check": {},
        "issues": [item for item in metadata.get("issues", []) if item.get("rule_id") not in {"GB-6.1-missing", "GB-6.1c-duplicate"}],
        "overall_status": "pass",
        "suggested_text_label": SUGGESTED_TEXT,
        "analysis_mode": "local_rules",
        "model_calls": [],
        "elapsed_ms": 0,
    }
    for carrier in metadata.get("carriers", []):
        fields = carrier.get("label_fields")
        if fields is not None:
            result["metadata_labels"].append({
                "location": carrier.get("location"), "profile": carrier.get("profile"), "fields": fields,
            })
            result["issues"].extend(validate_aigc_fields(fields, role))
    count = result["metadata_label_count"]
    if count == 0:
        result["issues"].append(issue(
            "GB-6.1-missing", "GB 45438—2025 §6.1 / 《人工智能生成合成内容标识办法》", "error",
            "缺少文件元数据隐式标识", "按 AI 图片声明检查，未发现 XMP、tEXt、EXIF UserComment、COM 等载体中的 AIGC 隐式标识。",
        ))
    elif count > 1:
        result["issues"].append(issue(
            "GB-6.1c-duplicate", "GB 45438—2025 §6.1(c)", "error",
            "文件元数据隐式标识重复", f"共扫描到 {count} 份隐式标识；即使内容相同，同一 AI 文件也只应保留 1 份。",
        ))
    visual = None
    if visual_hint is not None:
        visual = dict(visual_hint)
        visual["source"] = "offline_fixture"
    elif use_vlm and client.configured and budget.available:
        try:
            response = client.inspect_visual(base64.b64encode(data).decode("ascii"), media_type, width, height)
            result["model_calls"].append(response["call_log"])
            budget.add(response["call_log"])
            visual = extract_json(response["content"])
            if not isinstance(visual, dict):
                raise LLMError("视觉模型 JSON 顶层不是对象")
            visual["source"] = client.vlm_model
        except (LLMError, ValueError, TypeError, json.JSONDecodeError) as exc:
            result["issues"].append(issue(
                "OPENCSG-VLM-FALLBACK", "运行可靠性", "warning", "视觉模型未返回可用结果，已降级",
                f"{str(exc)[:240]}；本图未获得模型视觉判定，仅保留本地规则结果。",
            ))
    elif use_vlm and not client.configured:
        result["issues"].append(issue(
            "OPENCSG-NOT-CONFIGURED", "运行配置", "warning", "未启用 OpenCSG 视觉复核",
            "服务端未配置 OPENCSG_API_KEY；本次仅执行本地规则，未调用大模型。",
        ))
    elif use_vlm and not budget.available:
        result["issues"].append(issue(
            "BUDGET-LOCAL-FALLBACK", "批次成本控制", "warning", "达到批次预算，停止后续模型调用",
            f"批次硬预算 {budget.maximum:.2f} 元已用尽，本图自动降级本地规则。",
        ))
    result["visual_check"] = evaluate_visual(visual or {}, width, height)
    result["issues"].extend(result["visual_check"].pop("issues"))
    if any(call["kind"] == "visual_inspection" for call in result["model_calls"]):
        result["analysis_mode"] = "live_opencsg"
    if use_llm_advice and client.configured and budget.available:
        try:
            response = client.generate_advice(result["file_name"], result["issues"], SUGGESTED_TEXT)
            result["model_calls"].append(response["call_log"])
            budget.add(response["call_log"])
            advice = extract_json(response["content"])
            if not isinstance(advice, dict):
                raise LLMError("整改模型 JSON 顶层不是对象")
            result["remediation_advice"] = advice
            result["advice_source"] = client.text_model
            result["analysis_mode"] = "live_opencsg"
        except (LLMError, ValueError, TypeError, json.JSONDecodeError) as exc:
            result["remediation_advice"] = local_advice(result)
            result["advice_source"] = "local_rules"
            result["issues"].append(issue(
                "OPENCSG-ADVICE-FALLBACK", "运行可靠性", "warning", "整改模型失败，使用确定性模板",
                str(exc)[:240],
            ))
    else:
        result["remediation_advice"] = local_advice(result)
        result["advice_source"] = "local_rules"
        if use_llm_advice and not client.configured:
            result["issues"].append(issue(
                "OPENCSG-ADVICE-NOT-CONFIGURED", "运行配置", "warning", "未启用 AI 整改建议",
                "服务端未配置 OPENCSG_API_KEY；当前建议来自确定性模板。",
            ))
        elif use_llm_advice and not budget.available:
            result["issues"].append(issue(
                "BUDGET-ADVICE-FALLBACK", "批次成本控制", "warning", "整改建议已降级",
                "批次预算已用尽，未继续调用文本模型。",
            ))
    if not budget.available and any(c.get("cost_cny", 0) for c in result["model_calls"]):
        result["issues"].append(issue(
            "BUDGET-EXCEEDED", "批次成本控制", "warning", "批次预算阈值已触发",
            "已完成当前调用并记录实际成本，后续图片或建议请求将自动使用本地规则。",
        ))
    severities = {str(item.get("severity", "warning")).lower() for item in result["issues"]}
    result["overall_status"] = "fail" if severities & {"error", "critical", "fail"} else "warn" if severities else "pass"
    result["elapsed_ms"] = round((time.monotonic() - started) * 1000, 3)
    return result


def inspect_batch(images, role="producer", use_vlm=False, use_llm_advice=False, client=None):
    if role not in {"producer", "propagator"}:
        raise ValueError("role 必须为 producer 或 propagator")
    client = client or OpenCSGClient()
    budget = BudgetTracker(os.environ.get("MAX_BATCH_COST_CNY", "5.0"))
    results = []
    batch_started = time.monotonic()
    for image in images:
        result = inspect_image(
            image["name"], image["data"], image.get("media_type", "image/png"), role,
            use_vlm, use_llm_advice, client, budget, image.get("visual_hint"),
        )
        if image.get("sample_id"):
            result["sample_id"] = image["sample_id"]
        results.append(result)
    model_calls = []
    for item in results:
        for call in item["model_calls"]:
            model_calls.append({"file_name": item["file_name"], "sha256": item["sha256"], **call})
    total = len(results)
    failed = sum(item["overall_status"] == "fail" for item in results)
    warned = sum(item["overall_status"] == "warn" for item in results)
    passed = total - failed - warned
    prompt_tokens = sum(call["prompt_tokens"] for call in model_calls)
    completion_tokens = sum(call["completion_tokens"] for call in model_calls)
    return {
        "product": "明标 Studio",
        "report_version": "1.0",
        "ruleset_version": RULESET_VERSION,
        "rule_notes": "图片字高按 VLM/演示夹具文字框高度 ÷ 真实像素最短边计算；边/角操作化为框中心位于任一 25% 边界带。",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "role": role,
        "requested_vlm": bool(use_vlm),
        "requested_llm_advice": bool(use_llm_advice),
        "analysis_mode": "live_opencsg" if model_calls else "local_rules",
        "summary": {
            "total": total, "pass": passed, "warn": warned, "fail": failed,
            "pass_rate": round(passed / total, 4) if total else 0,
            "metadata_missing_or_abnormal": sum(item["metadata_label_count"] != 1 or any(i.get("rule_id", "").startswith("GB-E-") for i in item["issues"]) for item in results),
            "visual_noncompliant": sum(any(i.get("rule_id", "").startswith("GB-5.") for i in item["issues"]) for item in results),
            "duplicate_metadata": sum(any(i.get("rule_id") == "GB-6.1c-duplicate" for i in item["issues"]) for item in results),
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "cost_cny": round(sum(call["cost_cny"] for call in model_calls), 8),
            "max_batch_cost_cny": budget.maximum,
            "average_elapsed_ms": round(sum(item["elapsed_ms"] for item in results) / total, 3) if total else 0,
            "batch_elapsed_ms": round((time.monotonic() - batch_started) * 1000, 3),
        },
        "images": results,
        "model_call_log": model_calls,
    }
