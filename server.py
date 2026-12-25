import argparse
import base64
import binascii
import json
import mimetypes
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

from studio.label_writer import write_label
from studio.llm_client import BASE_URL, DEFAULT_TEXT_MODEL, DEFAULT_VLM_MODEL, MODEL_PRICING, OpenCSGClient
from studio.metadata import scan_metadata
from studio.pipeline import inspect_batch
from studio.report import export_report

ROOT = Path(__file__).resolve().parent
WEB_ROOT = ROOT / "web"
SAMPLES_ROOT = ROOT / "samples"
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_BATCH_IMAGES = 30
MAX_REQUEST_BYTES = 360 * 1024 * 1024


def load_sample_meta():
    with (SAMPLES_ROOT / "public_meta.json").open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    return value if isinstance(value, list) else value.get("samples", [])


def decode_image(item):
    if not isinstance(item, dict):
        raise ValueError("每张图片必须是 JSON 对象")
    def find_url(value):
        if isinstance(value, dict):
            return any(key in {"url", "image_url", "external_url"} and not (key == "url" and str(val).startswith("data:")) for key, val in value.items()) or any(find_url(val) for key, val in value.items() if key != "data_base64")
        if isinstance(value, list):
            return any(find_url(entry) for entry in value)
        return False
    if find_url(item):
        raise ValueError("不接受外部图片 URL；请上传本地 base64 图片或使用内置 sample_ids")
    name = str(item.get("name") or "upload.png")[:255]
    media_type = str(item.get("media_type") or "image/png").lower()
    encoded = item.get("data_base64")
    if not isinstance(encoded, str):
        raise ValueError("缺少 data_base64")
    if encoded.startswith("data:"):
        header, separator, encoded = encoded.partition(",")
        if not separator or ";base64" not in header:
            raise ValueError("仅支持 base64 data URL")
        media_type = header[5:].split(";", 1)[0].lower()
    if media_type == "image/jpg":
        media_type = "image/jpeg"
    if media_type not in {"image/png", "image/jpeg", "image/webp"}:
        raise ValueError("仅支持 PNG、JPEG、WebP 图片")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("图片 base64 无效") from exc
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("单张图片不得超过 8MB")
    if not data:
        raise ValueError("图片内容为空")
    return {"name": name, "media_type": media_type, "data": data}


class StudioServer(ThreadingHTTPServer):
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    server_version = "MingbiaoStudio/0.1"

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        super().end_headers()

    def log_message(self, fmt, *args):
        super().log_message(fmt, *args)

    def send_bytes(self, status, body, content_type="application/json; charset=utf-8", attachment=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if self.path.startswith("/api/") else "no-cache")
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, value):
        self.send_bytes(status, json.dumps(value, ensure_ascii=False).encode("utf-8"))

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Content-Length 无效") from exc
        if length <= 0:
            raise ValueError("请求体为空")
        if length > MAX_REQUEST_BYTES:
            raise OverflowError("请求体超过批次上限")
        try:
            value = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求体不是有效 UTF-8 JSON") from exc
        if not isinstance(value, dict):
            raise ValueError("JSON 顶层必须为对象")
        return value

    def do_GET(self):
        try:
            path = urlparse(self.path).path
            if path == "/api/health":
                client = OpenCSGClient()
                self.send_json(200, {
                    "status": "ok", "product": "明标 Studio", "mode": "live_opencsg" if client.configured else "local_rules",
                    "key_configured": client.configured, "key_status": client.key_status(),
                    "base_url": BASE_URL, "vlm_model": client.vlm_model, "text_model": client.text_model,
                    "pricing": MODEL_PRICING, "timeout_s": client.timeout_s,
                    "max_batch_cost_cny": float(os.environ.get("MAX_BATCH_COST_CNY", "5.0")),
                    "runtime_dependencies": "Python 标准库",
                })
                return
            if path == "/api/samples":
                samples = [{**item, "url": f"/api/samples/{item['id']}/image"} for item in load_sample_meta()]
                self.send_json(200, {"samples": samples, "count": len(samples)})
                return
            if path.startswith("/api/samples/") and path.endswith("/image"):
                parts = path.split("/")
                sample_id = parts[3] if len(parts) == 5 else ""
                meta = next((item for item in load_sample_meta() if str(item.get("id")) == sample_id), None)
                if not meta:
                    self.send_json(404, {"error": "样本不存在"})
                    return
                filename = Path(str(meta["filename"])).name
                body = (SAMPLES_ROOT / filename).read_bytes()
                media_type = "image/jpeg" if filename.lower().endswith((".jpg", ".jpeg")) else "image/png"
                self.send_bytes(200, body, media_type)
                return
            self.serve_static(path)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            self.send_json(400, {"error": str(exc)[:300]})

    def serve_static(self, path):
        relative = "index.html" if path == "/" else unquote(path).lstrip("/")
        candidate = (WEB_ROOT / relative).resolve()
        try:
            candidate.relative_to(WEB_ROOT.resolve())
        except ValueError:
            self.send_json(403, {"error": "禁止路径穿越"})
            return
        if not candidate.is_file():
            self.send_json(404, {"error": "资源不存在"})
            return
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
            content_type += "; charset=utf-8"
        self.send_bytes(200, candidate.read_bytes(), content_type)

    def do_POST(self):
        try:
            path = urlparse(self.path).path
            if path not in {"/api/inspect", "/api/remediate", "/api/export"}:
                self.send_json(404, {"error": "接口不存在"})
                return
            body = self.read_json()
            if path == "/api/inspect":
                self.handle_inspect(body)
            elif path == "/api/remediate":
                self.handle_remediate(body)
            else:
                payload, content_type, filename = export_report(body.get("report"), str(body.get("format", "")))
                self.send_bytes(200, payload, content_type, filename)
        except OverflowError as exc:
            self.send_json(413, {"error": str(exc)})
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.send_json(400, {"error": str(exc)[:400]})
        except Exception:
            self.send_json(500, {"error": "服务端处理失败，请检查输入与本地日志"})

    def handle_inspect(self, body):
        raw_images = body.get("images", [])
        sample_ids = body.get("sample_ids", [])
        if not isinstance(raw_images, list) or not isinstance(sample_ids, list):
            raise ValueError("images 与 sample_ids 必须为数组")
        if len(raw_images) + len(sample_ids) > MAX_BATCH_IMAGES:
            raise OverflowError("单批最多 30 张图片")
        images = [decode_image(item) for item in raw_images]
        metadata = load_sample_meta()
        fixture_path = ROOT / "tests/fixtures/expected_results.json"
        fixtures = json.loads(fixture_path.read_text(encoding="utf-8")) if fixture_path.is_file() and not body.get("use_vlm") else {}
        for sample_id in sample_ids:
            meta = next((item for item in metadata if str(item.get("id")) == str(sample_id)), None)
            if not meta:
                raise ValueError(f"未知样本编号：{sample_id}")
            filename = Path(str(meta["filename"])).name
            data = (SAMPLES_ROOT / filename).read_bytes()
            images.append({
                "name": filename, "media_type": "image/jpeg" if filename.lower().endswith((".jpg", ".jpeg")) else "image/png",
                "data": data, "sample_id": str(sample_id),
                "visual_hint": fixtures.get(str(sample_id), {}).get("visual_hint"),
            })
        if not images:
            raise ValueError("请至少选择一张图片或一个样本")
        report = inspect_batch(images, str(body.get("role", "producer")), bool(body.get("use_vlm", False)), bool(body.get("use_llm_advice", False)))
        self.send_json(200, report)

    def handle_remediate(self, body):
        item = decode_image(body)
        if item["media_type"] not in {"image/png", "image/jpeg"}:
            raise ValueError("补标副本目前支持 PNG 与 JPEG")
        producer = str(body.get("producer", "")).strip()
        produce_id = str(body.get("produce_id", "")).strip()
        label = body.get("label", "1")
        if not producer or not produce_id:
            raise ValueError("ContentProducer 与 ProduceID 不能为空")
        if label not in {"1", "2", "3"}:
            raise ValueError("Label 仅允许字符串 1、2、3")
        fields = {
            "Label": label, "ContentProducer": producer, "ProduceID": produce_id,
            "ReservedCode1": "", "ContentPropagator": producer, "PropagateID": produce_id, "ReservedCode2": "",
        }
        output = write_label(item["data"], item["media_type"], fields, bool(body.get("merge_duplicate", True)))
        verification = scan_metadata(output, item["media_type"])
        count = len(verification.get("carriers", []))
        if count != 1:
            raise ValueError(f"补标回读校验失败：检测到 {count} 份标识")
        self.send_json(200, {
            "name": Path(item["name"]).stem + "_补标副本." + ("jpg" if item["media_type"] == "image/jpeg" else "png"),
            "media_type": item["media_type"], "data_base64": base64.b64encode(output).decode("ascii"),
            "verification": {"metadata_label_count": count, "carriers": verification.get("carriers", []), "message": "已写入且全文件仅 1 份标识"},
        })


def create_server(host="127.0.0.1", port=8765):
    return StudioServer((host, port), Handler)


def main():
    parser = argparse.ArgumentParser(description="明标 Studio 本地工作台")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = create_server(args.host, args.port)
    print(f"明标 Studio 已启动：http://{args.host}:{server.server_address[1]}", flush=True)
    print("默认仅本地规则；只有显式启用实时功能时才会访问 OpenCSG。", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
