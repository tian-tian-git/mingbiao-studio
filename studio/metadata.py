"""Deterministic AIGC metadata scanning using only the Python standard library."""

from __future__ import annotations

import html
import json
import re
import struct
import zlib

TC260_NAMESPACE = "http://www.tc260.org.cn/ns/AIGC/1.0/"
XMP_IDENTIFIER = b"http://ns.adobe.com/xap/1.0/\x00"
EXPECTED_FIELDS = (
    "Label",
    "ContentProducer",
    "ProduceID",
    "ReservedCode1",
    "ContentPropagator",
    "PropagateID",
    "ReservedCode2",
)
REQUIRED_NON_EMPTY = (
    "ContentProducer",
    "ProduceID",
    "ContentPropagator",
    "PropagateID",
)
_PREVIEW_LIMIT = 512
_XMP_ELEMENT_RE = re.compile(
    r"<TC260:AIGC\b[^>]*>(.*?)</TC260:AIGC\s*>", re.DOTALL
)
_XMP_ATTRIBUTE_RE = re.compile(
    r"\bTC260:AIGC\s*=\s*([\"'])(.*?)\1", re.DOTALL
)
_SOF_MARKERS = {
    0xC0,
    0xC1,
    0xC2,
    0xC3,
    0xC5,
    0xC6,
    0xC7,
    0xC9,
    0xCA,
    0xCB,
    0xCD,
    0xCE,
    0xCF,
}


def _issue(rule_id, standard_ref, severity, title, detail):
    return {
        "rule_id": rule_id,
        "standard_ref": standard_ref,
        "severity": severity,
        "title": title,
        "detail": detail,
    }


def validate_aigc_fields(fields, role="producer"):
    """Validate the seven GB 45438 Appendix E fields.

    The function never raises for malformed field values; every violation is
    returned as a structured issue so callers can present all findings at once.
    """

    issues = []
    standard_ref = "GB 45438—2025 附录 E"
    if role not in ("producer", "propagator"):
        issues.append(
            _issue(
                "GB-E-role",
                standard_ref,
                "ERROR",
                "未知的写入角色",
                "role 必须为 producer 或 propagator。",
            )
        )
    if not isinstance(fields, dict):
        return issues + [
            _issue(
                "GB-E-object",
                standard_ref,
                "ERROR",
                "AIGC 字段必须是对象",
                "预期为包含 7 个标准键的 JSON object。",
            )
        ]

    for key in fields:
        if not isinstance(key, str):
            issues.append(
                _issue(
                    "GB-E-extension-key",
                    standard_ref,
                    "ERROR",
                    "扩展字段名无效",
                    "扩展字段名必须是字符串且包含 AIGC。",
                )
            )
        elif key not in EXPECTED_FIELDS and "aigc" not in key.lower():
            issues.append(
                _issue(
                    "GB-E-extension-key",
                    standard_ref,
                    "ERROR",
                    "扩展字段名缺少 AIGC 标识",
                    f"扩展字段 {key!r} 的名称或关键字须包含 AIGC。",
                )
            )

    for key in EXPECTED_FIELDS:
        if key not in fields:
            issues.append(
                _issue(
                    "GB-E-field-missing",
                    standard_ref,
                    "ERROR",
                    "缺少必备字段",
                    f"缺少字段 {key}；附录 E 的 7 个键必须齐全。",
                )
            )
        elif not isinstance(fields[key], str):
            issues.append(
                _issue(
                    "GB-E-field-type",
                    standard_ref,
                    "ERROR",
                    "字段值必须是字符串",
                    f"{key} 的实际类型为 {type(fields[key]).__name__}，必须为 string。",
                )
            )

    label = fields.get("Label")
    if isinstance(label, str) and label not in ("1", "2", "3"):
        issues.append(
            _issue(
                "GB-E-label-value",
                standard_ref,
                "ERROR",
                "Label 取值无效",
                f"Label={label!r}；只允许 '1'（属于）、'2'（可能）、'3'（疑似）。",
            )
        )

    for key in REQUIRED_NON_EMPTY:
        value = fields.get(key)
        if isinstance(value, str) and not value.strip():
            issues.append(
                _issue(
                    "GB-E-required-empty",
                    standard_ref + " / §6.1",
                    "ERROR",
                    "必填字段为空",
                    f"{key} 不得为空字符串或仅含空白。",
                )
            )

    if role == "producer":
        comparable = [fields.get(key) for key in REQUIRED_NON_EMPTY]
        if all(isinstance(value, str) and value.strip() for value in comparable):
            mismatches = []
            if fields["ContentPropagator"] != fields["ContentProducer"]:
                mismatches.append("ContentPropagator 必须等于 ContentProducer")
            if fields["PropagateID"] != fields["ProduceID"]:
                mismatches.append("PropagateID 必须等于 ProduceID")
            if mismatches:
                issues.append(
                    _issue(
                        "GB-E-producer-consistency",
                        standard_ref + " 注 1",
                        "ERROR",
                        "制作方首次写入的传播要素不一致",
                        "；".join(mismatches) + "。",
                    )
                )

    for key in EXPECTED_FIELDS:
        value = fields.get(key)
        if isinstance(value, str) and any(ord(char) > 127 for char in value):
            issues.append(
                _issue(
                    "GB-E-non-ascii",
                    standard_ref,
                    "WARN",
                    "字段含非 ASCII 字符",
                    f"{key} 含非 ASCII 字符，跨平台交换时可能发生编码兼容问题。",
                )
            )
    return issues


def _decode_bytes(payload):
    if payload.startswith((b"\xff\xfe", b"\xfe\xff")):
        return payload.decode("utf-16", errors="replace")
    try:
        return payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        return payload.decode("latin-1", errors="replace")


def _preview(text):
    text = text.strip("\x00 \t\r\n")
    if len(text) > _PREVIEW_LIMIT:
        return text[:_PREVIEW_LIMIT] + "…"
    return text


def _fields_from_object(obj, allow_inner):
    if not isinstance(obj, dict):
        return None, "AIGC JSON 顶层必须是 object。"
    if "AIGC" in obj:
        fields = obj["AIGC"]
        if not isinstance(fields, dict):
            return None, "外层 AIGC 成员必须是 object。"
        return fields, None
    if allow_inner:
        return obj, None
    return None, "JSON 中未找到外层 AIGC 对象。"


def _parse_aigc_json(text, allow_inner=False, allow_embedded=False):
    cleaned = text.strip("\x00 \t\r\n\ufeff")
    try:
        if allow_embedded:
            decoder = json.JSONDecoder()
            last_error = None
            for match in re.finditer(r"\{", cleaned):
                try:
                    obj, _ = decoder.raw_decode(cleaned[match.start() :])
                except (ValueError, json.JSONDecodeError) as exc:
                    last_error = exc
                    continue
                fields, error = _fields_from_object(obj, allow_inner)
                if error is None:
                    return fields, None
                last_error = ValueError(error)
            if last_error is not None:
                raise last_error
            raise ValueError("未找到 JSON object。")
        obj = json.loads(cleaned)
        return _fields_from_object(obj, allow_inner)
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        return None, str(exc)


def _extract_xmp_aigc(text):
    """Return (kind, raw JSON, match) for TC260 elements and attributes."""

    found = []
    for match in _XMP_ELEMENT_RE.finditer(text):
        found.append((match.start(), "element", match.group(1), match))
    for match in _XMP_ATTRIBUTE_RE.finditer(text):
        found.append((match.start(), "attribute", match.group(2), match))
    found.sort(key=lambda item: item[0])
    return [(kind, raw, match) for _, kind, raw, match in found]


def _xmp_carrier(payload, location):
    text = _decode_bytes(payload)
    extracted = _extract_xmp_aigc(text)
    if not extracted:
        return None
    kind, raw, _ = extracted[0]
    fields, error = _parse_aigc_json(
        html.unescape(raw), allow_inner=True, allow_embedded=False
    )
    return {
        "location": location,
        "profile": f"TC260-PG-20259A XMP {kind}",
        "raw_preview": _preview(html.unescape(raw)),
        "label_fields": fields,
        "parse_error": error,
    }


def _outer_json_carrier(payload, location, profile, allow_embedded=False):
    text = _decode_bytes(payload)
    if "AIGC" not in text:
        return None
    fields, error = _parse_aigc_json(
        text, allow_inner=False, allow_embedded=allow_embedded
    )
    return {
        "location": location,
        "profile": profile,
        "raw_preview": _preview(text),
        "label_fields": fields,
        "parse_error": error,
    }


def _png_chunks(data):
    chunks = []
    issues = []
    offset = 8
    index = 0
    while offset + 12 <= len(data):
        start = offset
        length = int.from_bytes(data[offset : offset + 4], "big")
        chunk_type = data[offset + 4 : offset + 8]
        end = offset + 12 + length
        if end > len(data):
            issues.append(
                _issue(
                    "PNG-chunk-truncated",
                    "PNG datastream format",
                    "WARN",
                    "PNG chunk 被截断",
                    f"chunk #{index} 声明 {length} 字节，但文件数据不足。",
                )
            )
            break
        payload = data[offset + 8 : offset + 8 + length]
        stored_crc = int.from_bytes(data[offset + 8 + length : end], "big")
        actual_crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
        crc_ok = stored_crc == actual_crc
        if not crc_ok:
            name = chunk_type.decode("latin-1", errors="replace")
            issues.append(
                _issue(
                    "PNG-chunk-crc",
                    "PNG datastream format",
                    "WARN",
                    "PNG chunk CRC 校验失败",
                    f"chunk #{index} ({name}) CRC 为 0x{stored_crc:08x}，计算值 0x{actual_crc:08x}；继续扫描。",
                )
            )
        chunks.append(
            {
                "index": index,
                "type": chunk_type,
                "payload": payload,
                "start": start,
                "end": end,
                "crc_ok": crc_ok,
            }
        )
        offset = end
        index += 1
        if chunk_type == b"IEND":
            break
    if offset < len(data) and (not chunks or chunks[-1]["type"] != b"IEND"):
        issues.append(
            _issue(
                "PNG-trailing-or-truncated",
                "PNG datastream format",
                "WARN",
                "PNG 尾部结构不完整",
                "存在不足一个完整 chunk 的尾部数据；已保留可解析结果。",
            )
        )
    return chunks, issues


def _itxt_parts(payload):
    try:
        keyword_end = payload.index(0)
        keyword = payload[:keyword_end].decode("latin-1")
        compression_flag = payload[keyword_end + 1]
        compression_method = payload[keyword_end + 2]
        rest = payload[keyword_end + 3 :]
        language_end = rest.index(0)
        language = rest[:language_end]
        rest = rest[language_end + 1 :]
        translated_end = rest.index(0)
        translated = rest[:translated_end]
        text = rest[translated_end + 1 :]
        return {
            "keyword": keyword,
            "compression_flag": compression_flag,
            "compression_method": compression_method,
            "language": language,
            "translated": translated,
            "text": text,
        }
    except (ValueError, IndexError):
        return None


def _scan_png(data):
    width = height = None
    carriers = []
    chunks, issues = _png_chunks(data)
    for chunk in chunks:
        kind = chunk["type"]
        payload = chunk["payload"]
        if kind == b"IHDR" and len(payload) >= 8:
            width, height = struct.unpack(">II", payload[:8])
        elif kind == b"iTXt":
            parts = _itxt_parts(payload)
            if not parts:
                continue
            keyword = parts["keyword"]
            location = f"PNG iTXt[{chunk['index']}] {keyword}"
            if keyword == "XML:com.adobe.xmp":
                text_payload = parts["text"]
                if parts["compression_flag"] == 1:
                    try:
                        if parts["compression_method"] != 0:
                            raise ValueError("不支持的压缩方法")
                        text_payload = zlib.decompress(text_payload)
                    except (zlib.error, ValueError) as exc:
                        issues.append(
                            _issue(
                                "PNG-iTXt-decompress",
                                "TC260-PG-20259A / PNG iTXt",
                                "WARN",
                                "iTXt XMP 解压失败",
                                f"{location}：{exc}；无法确认其中是否存在 AIGC，不计为已识别载体。",
                            )
                        )
                        continue
                carrier = _xmp_carrier(text_payload, location)
                if carrier:
                    carriers.append(carrier)
            elif keyword == "AIGC":
                carrier = _outer_json_carrier(
                    parts["text"], location, "GB 45438—2025 附录 B.2 iTXt"
                )
                if carrier:
                    carriers.append(carrier)
        elif kind == b"tEXt":
            try:
                keyword_end = payload.index(0)
            except ValueError:
                continue
            keyword = payload[:keyword_end].decode("latin-1", errors="replace")
            if keyword == "AIGC":
                carrier = _outer_json_carrier(
                    payload[keyword_end + 1 :],
                    f"PNG tEXt[{chunk['index']}] AIGC",
                    "GB 45438—2025 附录 B.2 tEXt",
                )
                if carrier:
                    carriers.append(carrier)
    return width, height, carriers, issues


def _decode_usercomment(value, byte_order):
    if value.startswith(b"ASCII\x00\x00\x00"):
        return value[8:].decode("ascii", errors="replace")
    utf16_prefixes = (b"UNICODE\x00", b"UTF16\x00\x00\x00", b"UTF-16\x00")
    for prefix in utf16_prefixes:
        if value.startswith(prefix):
            raw = value[len(prefix) :]
            if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                return raw.decode("utf-16", errors="replace")
            encoding = "utf-16-le" if byte_order == "II" else "utf-16-be"
            return raw.decode(encoding, errors="replace")
    if value.startswith((b"\xff\xfe", b"\xfe\xff")):
        return value.decode("utf-16", errors="replace")
    return _decode_bytes(value)


def _exif_usercomments(payload):
    """Return UserComment values and absolute tag-entry offsets in an APP1 payload."""

    if not payload.startswith(b"Exif\x00\x00") or len(payload) < 14:
        return []
    tiff = payload[6:]
    byte_order = tiff[:2].decode("ascii", errors="ignore")
    if byte_order == "II":
        endian = "<"
    elif byte_order == "MM":
        endian = ">"
    else:
        return []

    def u16(offset):
        if offset < 0 or offset + 2 > len(tiff):
            raise ValueError("TIFF u16 out of range")
        return struct.unpack_from(endian + "H", tiff, offset)[0]

    def u32(offset):
        if offset < 0 or offset + 4 > len(tiff):
            raise ValueError("TIFF u32 out of range")
        return struct.unpack_from(endian + "I", tiff, offset)[0]

    try:
        if u16(2) != 42:
            return []
        ifd0 = u32(4)
    except (ValueError, struct.error):
        return []

    type_sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}
    results = []
    visited = set()

    def read_ifd(ifd_offset, path):
        if ifd_offset in visited:
            return None
        visited.add(ifd_offset)
        try:
            count = u16(ifd_offset)
        except (ValueError, struct.error):
            return None
        exif_pointer = None
        for index in range(count):
            entry = ifd_offset + 2 + index * 12
            try:
                tag = u16(entry)
                value_type = u16(entry + 2)
                value_count = u32(entry + 4)
                size = type_sizes.get(value_type, 1) * value_count
                if size <= 4:
                    value_offset = entry + 8
                else:
                    value_offset = u32(entry + 8)
                if value_offset < 0 or value_offset + size > len(tiff):
                    continue
                raw = tiff[value_offset : value_offset + size]
                if tag == 0x8769 and value_count >= 1 and len(raw) >= 4:
                    exif_pointer = struct.unpack_from(endian + "I", raw, 0)[0]
                elif tag == 0x9286:
                    results.append(
                        {
                            "value": raw,
                            "text": _decode_usercomment(raw, byte_order),
                            "location": f"EXIF {path} UserComment[{index}]",
                            "entry_offset": 6 + entry,
                        }
                    )
            except (ValueError, struct.error):
                continue
        return exif_pointer

    pointer = read_ifd(ifd0, "IFD0")
    if pointer is not None:
        read_ifd(pointer, "ExifIFD")
    return results


def _scan_exif(payload, app1_index):
    carriers = []
    for item in _exif_usercomments(payload):
        if "AIGC" not in item["text"]:
            continue
        fields, error = _parse_aigc_json(item["text"], allow_inner=False)
        carriers.append(
            {
                "location": f"JPEG APP1[{app1_index}] {item['location']}",
                "profile": "GB 45438—2025 附录 B.1 EXIF UserComment",
                "raw_preview": _preview(item["text"]),
                "label_fields": fields,
                "parse_error": error,
            }
        )
    return carriers


def _scan_jpeg(data):
    width = height = None
    carriers = []
    issues = []
    offset = 2
    segment_index = 0
    while offset < len(data):
        if data[offset] != 0xFF:
            issues.append(
                _issue(
                    "JPEG-marker-invalid",
                    "JPEG interchange format",
                    "WARN",
                    "JPEG marker 结构异常",
                    f"偏移 {offset} 处不是 0xFF，停止后续元数据扫描。",
                )
            )
            break
        while offset < len(data) and data[offset] == 0xFF:
            offset += 1
        if offset >= len(data):
            break
        marker = data[offset]
        offset += 1
        if marker == 0xD9:
            break
        if marker == 0x00 or 0xD0 <= marker <= 0xD7 or marker == 0x01:
            continue
        if offset + 2 > len(data):
            break
        length = int.from_bytes(data[offset : offset + 2], "big")
        if length < 2:
            issues.append(
                _issue(
                    "JPEG-segment-length",
                    "JPEG interchange format",
                    "WARN",
                    "JPEG segment 长度无效",
                    f"marker 0xFF{marker:02X} 的长度 {length} 小于 2。",
                )
            )
            break
        end = offset + length
        if end > len(data):
            issues.append(
                _issue(
                    "JPEG-segment-truncated",
                    "JPEG interchange format",
                    "WARN",
                    "JPEG segment 被截断",
                    f"marker 0xFF{marker:02X} 超出文件末尾。",
                )
            )
            break
        payload = data[offset + 2 : end]
        if marker in _SOF_MARKERS and len(payload) >= 5:
            height, width = struct.unpack(">HH", payload[1:5])
        elif marker == 0xE1 and payload.startswith(XMP_IDENTIFIER):
            carrier = _xmp_carrier(
                payload[len(XMP_IDENTIFIER) :], f"JPEG APP1[{segment_index}] XMP"
            )
            if carrier:
                carriers.append(carrier)
        elif marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
            carriers.extend(_scan_exif(payload, segment_index))
        elif marker == 0xFE:
            carrier = _outer_json_carrier(
                payload,
                f"JPEG COM[{segment_index}]",
                "GB 45438—2025 附录 B JPEG COM",
                allow_embedded=True,
            )
            if carrier:
                carriers.append(carrier)
        segment_index += 1
        offset = end
        if marker == 0xDA:
            break
    return width, height, carriers, issues


def _scan_webp(data):
    width = height = None
    carriers = []
    issues = []
    offset = 12
    index = 0
    while offset + 8 <= len(data):
        kind = data[offset : offset + 4]
        size = int.from_bytes(data[offset + 4 : offset + 8], "little")
        start = offset + 8
        end = start + size
        if end > len(data):
            issues.append(
                _issue(
                    "WebP-chunk-truncated",
                    "WebP RIFF container",
                    "WARN",
                    "WebP chunk 被截断",
                    f"chunk #{index} ({kind!r}) 超出文件末尾。",
                )
            )
            break
        payload = data[start:end]
        if kind == b"VP8X" and len(payload) >= 10:
            width = 1 + int.from_bytes(payload[4:7], "little")
            height = 1 + int.from_bytes(payload[7:10], "little")
        elif kind == b"VP8 " and len(payload) >= 10 and payload[3:6] == b"\x9d\x01\x2a":
            width = int.from_bytes(payload[6:8], "little") & 0x3FFF
            height = int.from_bytes(payload[8:10], "little") & 0x3FFF
        elif kind == b"VP8L" and len(payload) >= 5 and payload[0] == 0x2F:
            bits = int.from_bytes(payload[1:5], "little")
            width = 1 + (bits & 0x3FFF)
            height = 1 + ((bits >> 14) & 0x3FFF)
        elif kind == b"XMP ":
            carrier = _xmp_carrier(payload, f"WebP XMP [{index}]")
            if carrier:
                carriers.append(carrier)
        offset = end + (size & 1)
        index += 1
    return width, height, carriers, issues


def scan_metadata(data, media_type=None):
    """Scan PNG, JPEG and WebP AIGC carriers without modifying input bytes."""

    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data 必须是 bytes-like object")
    data = bytes(data)
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        image_format = "png"
        width, height, carriers, issues = _scan_png(data)
    elif data.startswith(b"\xff\xd8"):
        image_format = "jpeg"
        width, height, carriers, issues = _scan_jpeg(data)
    elif len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        image_format = "webp"
        width, height, carriers, issues = _scan_webp(data)
    else:
        normalized = (media_type or "").split(";", 1)[0].strip().lower()
        image_format = {
            "image/png": "png",
            "image/jpeg": "jpeg",
            "image/jpg": "jpeg",
            "image/webp": "webp",
        }.get(normalized, normalized.removeprefix("image/") or "unknown")
        width = height = None
        carriers = []
        issues = [
            _issue(
                "container-unsupported",
                "TC260-PG-20259A",
                "WARN",
                "无法识别图片容器",
                "仅支持按真实文件签名解析 PNG、JPEG 和 WebP。",
            )
        ]

    for carrier in carriers:
        if carrier["parse_error"]:
            issues.append(
                _issue(
                    "TC260-AIGC-parse",
                    carrier["profile"],
                    "ERROR",
                    "AIGC 元数据解析失败",
                    f"{carrier['location']}：{carrier['parse_error']}",
                )
            )
    if not carriers:
        issues.append(
            _issue(
                "GB-6.1-missing",
                "GB 45438—2025 §6.1",
                "WARN",
                "未发现文件元数据隐式标识",
                "若该图片声明为 AI 生成/合成，应补加一份文件元数据隐式标识。",
            )
        )
    elif len(carriers) > 1:
        issues.append(
            _issue(
                "GB-6.1c-duplicate",
                "GB 45438—2025 §6.1(c)",
                "ERROR",
                "文件元数据隐式标识重复",
                f"扫描到 {len(carriers)} 份 AIGC 载体；同一文件只能保留 1 份，即使内容相同也算重复。",
            )
        )
    return {
        "format": image_format,
        "width": width,
        "height": height,
        "carriers": carriers,
        "issues": issues,
    }
