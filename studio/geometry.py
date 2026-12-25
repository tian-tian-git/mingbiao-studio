import math

EPSILON = 1e-9


def issue(rule_id, standard_ref, severity, title, detail):
    return {
        "rule_id": rule_id,
        "standard_ref": standard_ref,
        "severity": severity,
        "title": title,
        "detail": detail,
    }


def normalize_bbox(bbox, width, height, coordinate_system=None, field="bbox"):
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("bbox 必须包含四个数值")
    try:
        values = [float(v) for v in bbox]
    except (TypeError, ValueError) as exc:
        raise ValueError("bbox 必须包含四个数值") from exc
    if not all(math.isfinite(v) for v in values):
        raise ValueError("bbox 不能包含非有限数值")
    system = (coordinate_system or "").lower().replace("-", "_")
    aliases = {"norm": "normalized", "relative": "normalized", "1000": "thousand", "permille": "thousand", "px": "pixel"}
    system = aliases.get(system, system)
    if not system:
        if all(0 <= v <= 1 for v in values):
            system = "normalized"
        elif field == "bbox_2d" and all(0 <= v <= 1000 for v in values):
            system = "thousand"
        elif max(values) > width or max(values) > height:
            system = "thousand" if all(0 <= v <= 1000 for v in values) else "pixel"
        else:
            system = "pixel"
    if system not in {"pixel", "thousand", "normalized"}:
        raise ValueError("未知 bbox 坐标制式")
    scale_x = width / 1000.0 if system == "thousand" else width if system == "normalized" else 1.0
    scale_y = height / 1000.0 if system == "thousand" else height if system == "normalized" else 1.0
    x1, y1, x2, y2 = values[0] * scale_x, values[1] * scale_y, values[2] * scale_x, values[3] * scale_y
    x1, x2 = sorted((max(0.0, min(float(width), x1)), max(0.0, min(float(width), x2))))
    y1, y2 = sorted((max(0.0, min(float(height), y1)), max(0.0, min(float(height), y2))))
    if x2 <= x1 or y2 <= y1:
        raise ValueError("bbox 宽高必须大于零")
    return [x1, y1, x2, y2], system


def text_has_required_elements(text):
    value = str(text or "")
    has_ai = "人工智能" in value or "ai" in value.lower()
    has_generation = "生成" in value or "合成" in value
    return has_ai, has_generation


def evaluate_visual(visual, width, height):
    visual = visual if isinstance(visual, dict) else {}
    shortest = min(width, height)
    required = shortest * 0.05
    result = {
        "present": visual.get("present"),
        "visual_label_present": visual.get("present") if isinstance(visual.get("present"), bool) else None,
        "visible_label_text": str(visual.get("visible_label_text") or ""),
        "bbox": None,
        "coordinate_system": None,
        "font_height_px": None,
        "font_height_ratio": None,
        "min_required_font_px": required,
        "is_at_edge": None,
        "background_contrast": visual.get("background_contrast", "unknown"),
        "position_desc": str(visual.get("position_desc") or ""),
        "notes": str(visual.get("notes") or ""),
        "source": visual.get("source", "vlm" if visual else "local_rules"),
        "issues": [],
    }
    bbox = visual.get("bbox", visual.get("bbox_2d"))
    field = "bbox" if "bbox" in visual else "bbox_2d"
    if bbox is None:
        result["issues"].append(issue(
            "GB-5.2-visual-review", "GB 45438—2025 §5.2", "warning",
            "未识别到显式提示，需人工复核",
            "当前模式未获得可用文字框；不硬判字高不合格，请人工确认画面边/角是否有 AI 生成或合成提示。",
        ))
        return result
    try:
        normalized, system = normalize_bbox(bbox, width, height, visual.get("coordinate_system"), field)
    except ValueError as exc:
        result["visual_label_present"] = None
        result["issues"].append(issue(
            "GB-5.2-bbox-invalid", "GB 45438—2025 §5.2", "warning",
            "显式提示框无法解析", f"{exc}；需人工复核，不据此硬判字高。",
        ))
        return result
    x1, y1, x2, y2 = normalized
    box_width, box_height = x2 - x1, y2 - y1
    ratio = box_height / shortest
    center_x, center_y = (x1 + x2) / 2, (y1 + y2) / 2
    at_edge = center_x <= width * 0.25 or center_x >= width * 0.75 or center_y <= height * 0.25 or center_y >= height * 0.75
    has_ai, has_generation = text_has_required_elements(result["visible_label_text"])
    result.update({
        "visual_label_present": True,
        "present": True,
        "bbox": [round(v, 3) for v in normalized],
        "bbox_width_px": round(box_width, 3),
        "bbox_height_px": round(box_height, 3),
        "font_height_px": round(box_height, 3),
        "font_height_ratio": ratio,
        "coordinate_system": system,
        "is_at_edge": at_edge,
        "text_has_ai_element": has_ai,
        "text_has_generation_element": has_generation,
    })
    if not (has_ai and has_generation):
        result["issues"].append(issue(
            "GB-5.1-text-elements", "GB 45438—2025 §5.1 / §5.2", "error",
            "显式提示文案要素不全",
            "文字须同时包含“人工智能”或“AI”（不区分大小写），以及“生成”或“合成”。",
        ))
    if ratio < 0.05 - EPSILON:
        result["issues"].append(issue(
            "GB-5.2-font-height", "GB 45438—2025 §5.2", "error",
            "显式提示字高不足 5%",
            f"实测文字框高 {box_height:.3f}px，占最短边 {ratio:.3%}；要求至少 {required:.3f}px（5%）。",
        ))
    if not at_edge:
        result["issues"].append(issue(
            "GB-5.2-position", "GB 45438—2025 §5.2（操作化口径）", "error",
            "显式提示不在边或角",
            "文字框中心未落入距任一边缘 25% 宽度/高度的边界带；25% 为本工具对“边或角”的操作化阈值。",
        ))
    if result["background_contrast"] == "low":
        result["issues"].append(issue(
            "GB-5.1-contrast", "GB 45438—2025 §5.1", "warning",
            "文字与背景对比度偏低", "模型提示对比度较低，请人工确认字色清晰易辨。",
        ))
    return result
