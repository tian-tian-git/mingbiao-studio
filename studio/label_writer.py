"""Non-destructive AIGC XMP writers for PNG and JPEG."""

from __future__ import annotations

import html
import json
import struct
import zlib

from .metadata import (
    TC260_NAMESPACE,
    XMP_IDENTIFIER,
    _decode_bytes,
    _exif_usercomments,
    _extract_xmp_aigc,
    _itxt_parts,
    _png_chunks,
)


def _json_text(fields):
    if not isinstance(fields, dict):
        raise TypeError("fields 必须是 dict")
    return json.dumps(fields, ensure_ascii=False, separators=(",", ":"))


def _update_xmp(text, fields):
    raw_json = _json_text(fields)
    extracted = _extract_xmp_aigc(text)
    if extracted:
        kind, _, match = extracted[0]
        if kind == "element":
            replacement = html.escape(raw_json, quote=False)
            group = 1
        else:
            replacement = html.escape(raw_json, quote=True)
            group = 2
        start, end = match.span(group)
        return text[:start] + replacement + text[end:]

    description = (
        f'<rdf:Description xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        f'xmlns:TC260="{TC260_NAMESPACE}"><TC260:AIGC>'
        + html.escape(raw_json, quote=False)
        + "</TC260:AIGC></rdf:Description>"
    )
    if "</rdf:RDF>" in text:
        return text.replace("</rdf:RDF>", description + "</rdf:RDF>", 1)
    if "</x:xmpmeta>" in text:
        return text.replace("</x:xmpmeta>", description + "</x:xmpmeta>", 1)
    if text.strip():
        return text + description
    return _new_xmp(fields)


def _new_xmp(fields):
    raw_json = html.escape(_json_text(fields), quote=False)
    return (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/" '
        'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        f'xmlns:TC260="{TC260_NAMESPACE}">'
        '<rdf:RDF><rdf:Description><TC260:AIGC>'
        + raw_json
        + "</TC260:AIGC></rdf:Description></rdf:RDF></x:xmpmeta>"
    )


def _png_chunk(kind, payload):
    crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def _updated_itxt_payload(payload, fields):
    parts = _itxt_parts(payload)
    if parts is None or parts["keyword"] != "XML:com.adobe.xmp":
        raise ValueError("不是可更新的 XMP iTXt chunk")
    text_payload = parts["text"]
    if parts["compression_flag"] == 1:
        if parts["compression_method"] != 0:
            raise ValueError("不支持该 iTXt 压缩方法")
        try:
            text_payload = zlib.decompress(text_payload)
        except zlib.error as exc:
            raise ValueError(f"现有 iTXt XMP 解压失败：{exc}") from exc
    elif parts["compression_flag"] != 0:
        raise ValueError("iTXt compression_flag 只能为 0 或 1")
    updated = _update_xmp(_decode_bytes(text_payload), fields).encode("utf-8")
    if parts["compression_flag"] == 1:
        updated = zlib.compress(updated)
    return (
        b"XML:com.adobe.xmp\x00"
        + bytes((parts["compression_flag"], parts["compression_method"]))
        + parts["language"]
        + b"\x00"
        + parts["translated"]
        + b"\x00"
        + updated
    )


def _new_itxt_chunk(fields):
    payload = (
        b"XML:com.adobe.xmp\x00\x00\x00\x00\x00"
        + _new_xmp(fields).encode("utf-8")
    )
    return _png_chunk(b"iTXt", payload)


def _has_xmp_aigc(payload):
    parts = _itxt_parts(payload)
    if not parts or parts["keyword"] != "XML:com.adobe.xmp":
        return False
    text_payload = parts["text"]
    if parts["compression_flag"] == 1:
        if parts["compression_method"] != 0:
            return False
        try:
            text_payload = zlib.decompress(text_payload)
        except zlib.error:
            return False
    return bool(_extract_xmp_aigc(_decode_bytes(text_payload)))


def _write_png(data, fields, merge_duplicate):
    chunks, _ = _png_chunks(data)
    usable_xmp = []
    for chunk in chunks:
        if chunk["type"] != b"iTXt":
            continue
        parts = _itxt_parts(chunk["payload"])
        if not parts or parts["keyword"] != "XML:com.adobe.xmp":
            continue
        try:
            _updated_itxt_payload(chunk["payload"], fields)
        except ValueError:
            continue
        usable_xmp.append(chunk["index"])
    selected = usable_xmp[0] if usable_xmp else None
    selected_set = set(usable_xmp[1:])

    output = [data[:8]]
    inserted = False
    consumed_through = 8
    for chunk in chunks:
        index = chunk["index"]
        kind = chunk["type"]
        payload = chunk["payload"]
        consumed_through = max(consumed_through, chunk["end"])
        if selected is None and not inserted and kind in (b"IDAT", b"IEND"):
            output.append(_new_itxt_chunk(fields))
            inserted = True

        if index == selected:
            output.append(_png_chunk(kind, _updated_itxt_payload(payload, fields)))
            continue
        if merge_duplicate and index in selected_set and _has_xmp_aigc(payload):
            continue
        if merge_duplicate and kind == b"tEXt" and payload.startswith(b"AIGC\x00"):
            continue
        if merge_duplicate and kind == b"iTXt":
            parts = _itxt_parts(payload)
            if parts and parts["keyword"] == "AIGC":
                continue
        output.append(data[chunk["start"] : chunk["end"]])

    if selected is None and not inserted:
        output.append(_new_itxt_chunk(fields))
    output.append(data[consumed_through:])
    return b"".join(output)


def _jpeg_segments(data):
    segments = []
    offset = 2
    while offset < len(data):
        start = offset
        if data[offset] != 0xFF:
            raise ValueError(f"JPEG 偏移 {offset} 处缺少 marker")
        while offset < len(data) and data[offset] == 0xFF:
            offset += 1
        if offset >= len(data):
            raise ValueError("JPEG marker 不完整")
        marker = data[offset]
        offset += 1
        if marker == 0xD9:
            segments.append(
                {
                    "marker": marker,
                    "start": start,
                    "end": offset,
                    "payload_start": offset,
                    "payload_end": offset,
                }
            )
            break
        if marker == 0x00 or 0xD0 <= marker <= 0xD7 or marker == 0x01:
            segments.append(
                {
                    "marker": marker,
                    "start": start,
                    "end": offset,
                    "payload_start": offset,
                    "payload_end": offset,
                }
            )
            continue
        if offset + 2 > len(data):
            raise ValueError("JPEG segment 长度字段不完整")
        length = int.from_bytes(data[offset : offset + 2], "big")
        if length < 2:
            raise ValueError("JPEG segment 长度小于 2")
        end = offset + length
        if end > len(data):
            raise ValueError("JPEG segment 超出文件末尾")
        segment = {
            "marker": marker,
            "start": start,
            "end": end,
            "payload_start": offset + 2,
            "payload_end": end,
        }
        if marker == 0xDA:
            segment["end"] = len(data)
            segments.append(segment)
            break
        segments.append(segment)
        offset = end
    return segments


def _jpeg_xmp_payload(segment, data):
    if segment["marker"] != 0xE1:
        return None
    payload = data[segment["payload_start"] : segment["payload_end"]]
    if payload.startswith(XMP_IDENTIFIER):
        return payload[len(XMP_IDENTIFIER) :]
    return None


def _app1_segment(xmp_text):
    payload = XMP_IDENTIFIER + xmp_text.encode("utf-8")
    if len(payload) + 2 > 0xFFFF:
        raise ValueError("XMP APP1 超过 JPEG segment 最大长度")
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def _write_jpeg(data, fields, merge_duplicate):
    segments = _jpeg_segments(data)
    xmp_indices = [
        index
        for index, segment in enumerate(segments)
        if _jpeg_xmp_payload(segment, data) is not None
    ]
    selected = xmp_indices[0] if xmp_indices else None
    if selected is None:
        insert_at = 1 if segments and segments[0]["marker"] == 0xE0 else 0
    else:
        insert_at = None

    output = [data[:2]]
    for index, segment in enumerate(segments):
        if index == insert_at:
            output.append(_app1_segment(_new_xmp(fields)))
        raw = data[segment["start"] : segment["end"]]
        xmp_payload = _jpeg_xmp_payload(segment, data)
        if index == selected:
            text = _update_xmp(_decode_bytes(xmp_payload), fields)
            output.append(_app1_segment(text))
            continue
        if merge_duplicate and xmp_payload is not None:
            if _extract_xmp_aigc(_decode_bytes(xmp_payload)):
                continue
        if merge_duplicate and segment["marker"] == 0xFE:
            comment = data[segment["payload_start"] : segment["payload_end"]]
            if b"AIGC" in comment:
                continue
        if merge_duplicate and segment["marker"] == 0xE1:
            payload = data[segment["payload_start"] : segment["payload_end"]]
            if payload.startswith(b"Exif\x00\x00"):
                mutable = bytearray(raw)
                changed = False
                for item in _exif_usercomments(payload):
                    if "AIGC" not in item["text"]:
                        continue
                    tag_offset = (
                        segment["payload_start"]
                        - segment["start"]
                        + item["entry_offset"]
                    )
                    mutable[tag_offset : tag_offset + 2] = b"\x00\x00"
                    changed = True
                if changed:
                    raw = bytes(mutable)
        output.append(raw)
    if not segments and insert_at == 0:
        output.append(_app1_segment(_new_xmp(fields)))
    return b"".join(output)


def write_label(data, media_type, fields, merge_duplicate=False):
    """Write one TC260 AIGC XMP value while retaining unrelated bytes.

    With ``merge_duplicate=False`` (the default), existing non-XMP AIGC
    carriers and additional XMP carriers are deliberately retained. Setting
    ``merge_duplicate=True`` consolidates recognized carriers into one XMP.
    """

    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data 必须是 bytes-like object")
    data = bytes(data)
    normalized = (media_type or "").split(";", 1)[0].strip().lower()
    if normalized in ("image/png", "png") or data.startswith(b"\x89PNG\r\n\x1a\n"):
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("PNG 文件签名无效")
        return _write_png(data, fields, merge_duplicate)
    if normalized in ("image/jpeg", "image/jpg", "jpeg", "jpg") or data.startswith(b"\xff\xd8"):
        if not data.startswith(b"\xff\xd8"):
            raise ValueError("JPEG SOI 签名无效")
        return _write_jpeg(data, fields, merge_duplicate)
    raise ValueError("write_label 仅支持 PNG 和 JPEG")
