import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from studio.pipeline import inspect_batch


def main():
    metadata = json.loads((ROOT / "samples/public_meta.json").read_text(encoding="utf-8"))
    samples = metadata if isinstance(metadata, list) else metadata.get("samples", [])
    expected_path = ROOT / "tests/fixtures/expected_results.json"
    expected = json.loads(expected_path.read_text(encoding="utf-8")) if expected_path.exists() else {}
    images = []
    for item in samples:
        sample_id = str(item["id"])
        expectation = expected.get(sample_id, {}) if isinstance(expected, dict) else {}
        if not isinstance(expectation, dict):
            expectation = {}
        filename = item["filename"]
        images.append({
            "name": filename,
            "data": (ROOT / "samples" / filename).read_bytes(),
            "media_type": "image/jpeg" if filename.lower().endswith((".jpg", ".jpeg")) else "image/png",
            "sample_id": sample_id,
            "visual_hint": expectation.get("visual_hint") or expectation.get("visual"),
        })
    report = inspect_batch(images, use_vlm=False, use_llm_advice=False)
    report["snapshot_note"] = "此快照由真实本地规则流水线生成；样例视觉框来自独立离线测试夹具，仅用于演示几何计算，不代表调用过视觉模型。新上传图片由浏览器本地解析器实时检查。"
    target = ROOT / "web/demo_report.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "web/demo_report.js").write_text("window.MINGBIAO_DEMO = " + json.dumps(report, ensure_ascii=False) + ";\n", encoding="utf-8")
    print(f"已生成 {target.relative_to(ROOT)}：{len(report['images'])} 张，本地规则模式。")


if __name__ == "__main__":
    main()
