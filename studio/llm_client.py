import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid

BASE_URL = "https://opencsg.com/aigateway/v1"
DEFAULT_VLM_MODEL = "qwen3.7-plus"
DEFAULT_TEXT_MODEL = "deepseek-v4.1-flash-1214"
MODEL_PRICING = {
    DEFAULT_VLM_MODEL: {"input_cny_per_million": 4.4, "output_cny_per_million": 17.6},
    DEFAULT_TEXT_MODEL: {"input_cny_per_million": 1.1, "output_cny_per_million": 4.4},
}


class LLMError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def default_transport(url, headers, payload_dict, timeout_s):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload_dict, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            body = response.read().decode("utf-8")
            return response.status, dict(response.headers.items()), json.loads(body)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"error": {"message": raw[:500]}}
        return exc.code, dict(exc.headers.items()), payload


def extract_json(content):
    if isinstance(content, (dict, list)):
        return content
    text = str(content or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise LLMError("模型未返回有效 JSON")


def estimate_tokens(value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return max(1, (len(text) + 1) // 2)


class OpenCSGClient:
    def __init__(self, api_key=None, vlm_model=None, text_model=None, transport=None,
                 timeout_s=None, sleep=None):
        self.api_key = api_key if api_key is not None else os.environ.get("OPENCSG_API_KEY", "")
        self.vlm_model = vlm_model or os.environ.get("OPENCSG_VLM_MODEL", DEFAULT_VLM_MODEL)
        self.text_model = text_model or os.environ.get("OPENCSG_TEXT_MODEL", DEFAULT_TEXT_MODEL)
        self.timeout_s = float(timeout_s if timeout_s is not None else os.environ.get("OPENCSG_TIMEOUT_S", "25"))
        self.transport = transport or default_transport
        self.sleep = sleep or time.sleep

    @property
    def configured(self):
        return bool(self.api_key)

    def key_status(self):
        return f"已配置(长度{len(self.api_key)})" if self.configured else "未配置"

    def _call(self, model, messages, request_kind):
        if not self.configured:
            raise LLMError("服务端未配置 OPENCSG_API_KEY", 401)
        url = BASE_URL + "/chat/completions"
        payload = {"model": model, "messages": messages, "temperature": 0.1, "response_format": {"type": "json_object"}}
        headers = {"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json"}
        started = time.monotonic()
        last_status = None
        for attempt in range(3):
            status, response_headers, body = self.transport(url, headers, payload, self.timeout_s)
            last_status = status
            if status == 429 or 500 <= status <= 599:
                if attempt < 2:
                    self.sleep(0.15 * (2 ** attempt))
                    continue
            if status < 200 or status >= 300:
                message = body.get("error", {}).get("message", "网关请求失败") if isinstance(body, dict) else "网关请求失败"
                raise LLMError(f"OpenCSG {status}: {str(message)[:240]}", status)
            try:
                choice = body["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as exc:
                raise LLMError("OpenCSG 响应缺少 choices 内容", status) from exc
            usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
            prompt_tokens = int(usage.get("prompt_tokens") or estimate_tokens(messages))
            completion_tokens = int(usage.get("completion_tokens") or estimate_tokens(choice))
            pricing = MODEL_PRICING.get(model, MODEL_PRICING[DEFAULT_VLM_MODEL] if model == self.vlm_model else MODEL_PRICING[DEFAULT_TEXT_MODEL])
            cost = prompt_tokens * pricing["input_cny_per_million"] / 1_000_000 + completion_tokens * pricing["output_cny_per_million"] / 1_000_000
            response_headers = {str(k).lower(): v for k, v in (response_headers or {}).items()}
            call_log = {
                "kind": request_kind,
                "model": model,
                "endpoint_host": "opencsg.com",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
                "cost_cny": round(cost, 8),
                "latency_ms": round((time.monotonic() - started) * 1000, 2),
                "request_id": str(response_headers.get("x-request-id") or body.get("id") or uuid.uuid4())[:128],
                "status": "success",
            }
            return {"content": choice, "call_log": call_log, "raw_usage": usage}
        raise LLMError(f"OpenCSG 请求失败（状态 {last_status}）", last_status)

    def inspect_visual(self, data_base64, media_type, width, height):
        prompt = (
            f"你是图片显式标识定位器。图片宽 {width}px、高 {height}px。只输出严格 JSON，不要 Markdown："
            '{"visible_label_text":"...","present":true,"bbox":[x1,y1,x2,y2],'
            '"position_desc":"...","is_at_edge":true,"background_contrast":"high|medium|low","notes":"..."}。'
            "查找画面中明确提示 AI 生成/合成的文字；bbox 必须使用图片真实像素坐标，x2>x1、y2>y1。"
            "不要估算合规性，不要计算比例，不要修改规则结论；没有可用文字框时 present=false 且 bbox=null。"
        )
        messages = [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{data_base64}"}},
        ]}]
        return self._call(self.vlm_model, messages, "visual_inspection")

    def generate_advice(self, file_name, issues, suggested_text_label):
        prompt = (
            "你是合规整改文案助手。确定性规则引擎已经完成判定，你不得推翻、重算或弱化任何判定。"
            "只把已确认问题翻译为可执行整改步骤，并生成发布声明与批处理顺序。只输出严格 JSON："
            '{"steps":["..."],"release_statement":"...","batch_order":["..."]}。'
            f"建议显式提示语必须含 AI/人工智能与生成/合成，当前建议：{suggested_text_label}。"
        )
        messages = [{"role": "user", "content": prompt + "\n输入：" + json.dumps({
            "file_name": file_name, "confirmed_issues": issues,
        }, ensure_ascii=False)}]
        return self._call(self.text_model, messages, "remediation_advice")
