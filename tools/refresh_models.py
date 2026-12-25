import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = "https://opencsg.com/aigateway/v1/models"


def main():
    request = urllib.request.Request(URL, headers={"User-Agent": "MingbiaoStudio/0.1"})
    with urllib.request.urlopen(request, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8"))
    snapshot = {
        "source": URL,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "note": "由用户显式运行 tools/refresh_models.py 时获取；离线测试不会执行网络请求。",
        "api_key_configured": bool(os.environ.get("OPENCSG_API_KEY")),
        "data": payload,
    }
    target = ROOT / "docs/model_catalog_snapshot.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已保存 {target}")


if __name__ == "__main__":
    main()
