import csv
import html
import io
import json


def safe_cell(value):
    if value is None:
        text = ""
    elif isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def report_json(report):
    return json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")


def report_csv(report):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["文件名", "SHA-256", "总体状态", "分析模式", "宽", "高", "最短边", "最低字高px", "隐式标识份数", "显式字高占比", "关键问题", "条款依据", "整改建议", "建议来源", "Prompt Tokens", "Completion Tokens", "成本CNY", "耗时ms"])
    for item in report.get("images", []):
        issues = item.get("issues", [])
        calls = item.get("model_calls", [])
        ratio = item.get("visual_check", {}).get("font_height_ratio")
        writer.writerow([safe_cell(value) for value in [
            item.get("file_name"), item.get("sha256"), item.get("overall_status"), item.get("analysis_mode"),
            item.get("width"), item.get("height"), item.get("shortest_side"), item.get("min_required_font_px"),
            item.get("metadata_label_count"), "" if ratio is None else f"{ratio:.4%}",
            "；".join(str(i.get("title", "")) for i in issues),
            "；".join(str(i.get("standard_ref", "")) for i in issues),
            item.get("remediation_advice"), item.get("advice_source"),
            sum(c.get("prompt_tokens", 0) for c in calls), sum(c.get("completion_tokens", 0) for c in calls),
            sum(c.get("cost_cny", 0) for c in calls), item.get("elapsed_ms"),
        ]])
    return ("\ufeff" + output.getvalue()).encode("utf-8")


def _e(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def report_html(report):
    cards = []
    for item in report.get("images", []):
        issues = "".join(
            f"<li><strong>{_e(i.get('rule_id'))}</strong> · {_e(i.get('standard_ref'))}<br>{_e(i.get('title'))}：{_e(i.get('detail'))}</li>"
            for i in item.get("issues", [])
        ) or "<li>未发现规则问题</li>"
        advice = item.get("remediation_advice", {})
        calls = "".join(
            f"<tr><td>{_e(c.get('model'))}</td><td>{_e(c.get('request_id'))}</td><td>{_e(c.get('prompt_tokens'))}</td><td>{_e(c.get('completion_tokens'))}</td><td>¥{_e(c.get('cost_cny'))}</td><td>{_e(c.get('latency_ms'))} ms</td></tr>"
            for c in item.get("model_calls", [])
        )
        cards.append(f"""<section class="image-report">
<h2>{_e(item.get('file_name'))} <span class="status {_e(item.get('overall_status'))}">{_e(item.get('overall_status'))}</span></h2>
<p>SHA-256：<code>{_e(item.get('sha256'))}</code><br>分析模式：{_e(item.get('analysis_mode'))} · 尺寸：{_e(item.get('width'))}×{_e(item.get('height'))} · 隐式标识：{_e(item.get('metadata_label_count'))} 份</p>
<h3>规则结论</h3><ul>{issues}</ul>
<h3>整改建议（{_e(item.get('advice_source'))}）</h3><pre>{_e(json.dumps(advice, ensure_ascii=False, indent=2))}</pre>
<h3>脱敏模型调用</h3><table><thead><tr><th>模型</th><th>请求 ID</th><th>输入 Token</th><th>输出 Token</th><th>成本</th><th>耗时</th></tr></thead><tbody>{calls or '<tr><td colspan="6">无模型调用</td></tr>'}</tbody></table>
</section>""")
    summary = _e(json.dumps(report.get("summary", {}), ensure_ascii=False, indent=2))
    raw = _e(json.dumps(report, ensure_ascii=False, indent=2))
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>明标 Studio 合规台账</title>
<style>body{{font-family:"Microsoft YaHei",sans-serif;max-width:1080px;margin:32px auto;color:#17233c;line-height:1.6}}h1{{color:#132d2a}}.image-report{{border-top:2px solid #dce5e3;padding-top:20px;margin-top:30px}}pre{{white-space:pre-wrap;background:#f4f7f6;padding:14px;border-radius:8px}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #dce5e3;padding:7px;text-align:left}}code{{word-break:break-all}}.status{{font-size:13px;padding:3px 8px;border-radius:10px;background:#eee}}.pass{{background:#d9f4e8}}.fail{{background:#fee2e2}}.warn{{background:#fff0c2}}@media print{{body{{margin:10mm}}.image-report{{break-inside:avoid}}}}</style></head>
<body><h1>明标 Studio · AIGC 发布合规台账</h1><p>规则版本：{_e(report.get('ruleset_version'))}<br>生成时间：{_e(report.get('generated_at'))}<br>判定口径：{_e(report.get('rule_notes'))}</p><h2>批次汇总</h2><pre>{summary}</pre>{''.join(cards)}<h2>原始 JSON</h2><pre>{raw}</pre></body></html>""".encode("utf-8")


def export_report(report, fmt):
    if fmt == "csv":
        return report_csv(report), "text/csv; charset=utf-8", "mingbiao-report.csv"
    if fmt == "html":
        return report_html(report), "text/html; charset=utf-8", "mingbiao-report.html"
    if fmt == "json":
        return report_json(report), "application/json; charset=utf-8", "mingbiao-report.json"
    raise ValueError("format 仅支持 csv、html、json")
