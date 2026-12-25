import html
import json
import struct
import unittest
import zlib

from studio.label_writer import write_label
from studio.metadata import scan_metadata, validate_aigc_fields


def valid_fields(**changes):
    fields = {
        "Label": "1",
        "ContentProducer": "producer-001",
        "ProduceID": "produce-001",
        "ReservedCode1": "",
        "ContentPropagator": "producer-001",
        "PropagateID": "produce-001",
        "ReservedCode2": "",
    }
    fields.update(changes)
    return fields


def outer_json(fields=None):
    return json.dumps(
        {"AIGC": fields or valid_fields()}, ensure_ascii=False, separators=(",", ":")
    )


def xmp_element(fields=None, extra=""):
    value = html.escape(
        json.dumps(fields or valid_fields(), separators=(",", ":")), quote=False
    )
    return (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/" '
        'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        'xmlns:TC260="http://www.tc260.org.cn/ns/AIGC/1.0/">'
        f'<rdf:RDF><rdf:Description {extra}><TC260:AIGC>{value}</TC260:AIGC>'
        "</rdf:Description></rdf:RDF></x:xmpmeta>"
    ).encode("utf-8")


def xmp_attribute(fields=None):
    value = html.escape(
        json.dumps(fields or valid_fields(), separators=(",", ":")), quote=True
    )
    return (
        '<x:xmpmeta xmlns:TC260="http://www.tc260.org.cn/ns/AIGC/1.0/">'
        f'<rdf:Description TC260:AIGC="{value}"/></x:xmpmeta>'
    ).encode("utf-8")


def png_chunk(kind, payload, bad_crc=False):
    crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
    if bad_crc:
        crc ^= 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def itxt(text, compressed=False, keyword="XML:com.adobe.xmp"):
    if isinstance(text, str):
        text = text.encode("utf-8")
    flag = int(compressed)
    if compressed:
        text = zlib.compress(text)
    return (
        keyword.encode("latin-1")
        + b"\x00"
        + bytes((flag, 0))
        + b"en\x00Translated\x00"
        + text
    )


def make_png(extra_chunks, width=64, height=48):
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunks = [png_chunk(b"IHDR", ihdr)]
    for item in extra_chunks:
        if isinstance(item, tuple) and len(item) == 3:
            chunks.append(png_chunk(item[0], item[1], item[2]))
        else:
            chunks.append(png_chunk(item[0], item[1]))
    chunks.append(png_chunk(b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunks)


def jpeg_segment(marker, payload):
    return b"\xff" + bytes((marker,)) + struct.pack(">H", len(payload) + 2) + payload


def xmp_app1(xmp):
    return jpeg_segment(0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + xmp)


def make_jpeg(segments, width=80, height=60, entropy=b"\x11\xff\x00\x22\xff\xd9"):
    sof = jpeg_segment(0xC0, b"\x08" + struct.pack(">HH", height, width) + b"\x00")
    sos = jpeg_segment(0xDA, b"\x00") + entropy
    return b"\xff\xd8" + b"".join(segments) + sof + sos


def exif_usercomment(value, byte_order="II", use_pointer=False, inline=False):
    endian = "<" if byte_order == "II" else ">"
    header = byte_order.encode("ascii") + struct.pack(endian + "HI", 42, 8)
    if use_pointer:
        ifd0 = struct.pack(endian + "H", 1)
        ifd0 += struct.pack(endian + "HHI4s", 0x8769, 4, 1, struct.pack(endian + "I", 26))
        ifd0 += struct.pack(endian + "I", 0)
        count_size = 4 if inline else len(value)
        exif_ifd = struct.pack(endian + "H", 1)
        if inline:
            exif_ifd += struct.pack(endian + "HHI4s", 0x9286, 7, count_size, value.ljust(4, b"\x00"))
            exif_ifd += struct.pack(endian + "I", 0)
            tail = b""
        else:
            exif_ifd += struct.pack(endian + "HHI", 0x9286, 7, count_size)
            exif_ifd += struct.pack(endian + "I", 44)
            exif_ifd += struct.pack(endian + "I", 0)
            tail = value
        tiff = header + ifd0 + exif_ifd + tail
    else:
        count_size = 4 if inline else len(value)
        ifd0 = struct.pack(endian + "H", 1)
        if inline:
            ifd0 += struct.pack(endian + "HHI4s", 0x9286, 7, count_size, value.ljust(4, b"\x00"))
        else:
            ifd0 += struct.pack(endian + "HHI", 0x9286, 7, count_size)
            ifd0 += struct.pack(endian + "I", 26)
        ifd0 += struct.pack(endian + "I", 0)
        tiff = header + ifd0 + (b"" if inline else value)
    return jpeg_segment(0xE1, b"Exif\x00\x00" + tiff)


def webp_chunk(kind, payload):
    return kind + struct.pack("<I", len(payload)) + payload + (b"\x00" if len(payload) % 2 else b"")


def make_webp(xmp, width=321, height=241):
    vp8x = b"\x00\x00\x00\x00" + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    body = b"WEBP" + webp_chunk(b"VP8X", vp8x) + webp_chunk(b"XMP ", xmp)
    return b"RIFF" + struct.pack("<I", len(body)) + body


class ValidationTests(unittest.TestCase):
    def test_all_label_values_are_accepted(self):
        for label in ("1", "2", "3"):
            with self.subTest(label=label):
                self.assertEqual(validate_aigc_fields(valid_fields(Label=label)), [])

    def test_invalid_label_zero(self):
        issues = validate_aigc_fields(valid_fields(Label="0"))
        self.assertIn("GB-E-label-value", {issue["rule_id"] for issue in issues})
        self.assertTrue(all(issue["severity"] in ("ERROR", "WARN") for issue in issues))

    def test_non_string_label_and_fields(self):
        issues = validate_aigc_fields(valid_fields(Label=1, ReservedCode1=None))
        rules = [issue["rule_id"] for issue in issues]
        self.assertEqual(rules.count("GB-E-field-type"), 2)
        self.assertNotIn("GB-E-label-value", rules)

    def test_missing_seven_keys(self):
        issues = validate_aigc_fields({"Label": "1"})
        missing = [issue for issue in issues if issue["rule_id"] == "GB-E-field-missing"]
        self.assertEqual(len(missing), 6)

    def test_required_empty_but_reserved_may_be_empty(self):
        issues = validate_aigc_fields(valid_fields(ProduceID="  "))
        self.assertEqual([issue["rule_id"] for issue in issues], ["GB-E-required-empty"])

    def test_producer_consistency(self):
        issues = validate_aigc_fields(
            valid_fields(ContentPropagator="other", PropagateID="other-id")
        )
        self.assertIn("GB-E-producer-consistency", {issue["rule_id"] for issue in issues})
        self.assertIn("注 1", issues[0]["standard_ref"])

    def test_propagator_may_differ_from_producer(self):
        fields = valid_fields(ContentPropagator="forwarder", PropagateID="forward-id")
        self.assertEqual(validate_aigc_fields(fields, role="propagator"), [])

    def test_propagator_still_requires_nonempty_values(self):
        fields = valid_fields(ContentPropagator="")
        issues = validate_aigc_fields(fields, role="propagator")
        self.assertIn("GB-E-required-empty", {issue["rule_id"] for issue in issues})

    def test_non_ascii_warn(self):
        issues = validate_aigc_fields(valid_fields(ContentProducer="制作方", ContentPropagator="制作方"))
        warnings = [issue for issue in issues if issue["rule_id"] == "GB-E-non-ascii"]
        self.assertEqual(len(warnings), 2)
        self.assertTrue(all(issue["severity"] == "WARN" for issue in warnings))

    def test_extension_key_must_contain_aigc(self):
        issues = validate_aigc_fields(valid_fields(extra="x", AIGCExtension="ok"))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["rule_id"], "GB-E-extension-key")

    def test_non_object_and_bad_role_are_reported(self):
        self.assertEqual(validate_aigc_fields(None)[0]["rule_id"], "GB-E-object")
        issues = validate_aigc_fields(valid_fields(), role="unknown")
        self.assertIn("GB-E-role", {issue["rule_id"] for issue in issues})


class PngScanTests(unittest.TestCase):
    def test_uncompressed_itxt_xmp_element(self):
        data = make_png([(b"iTXt", itxt(xmp_element())), (b"IDAT", b"image")])
        result = scan_metadata(data)
        self.assertEqual(result["format"], "png")
        self.assertEqual((result["width"], result["height"]), (64, 48))
        self.assertEqual(len(result["carriers"]), 1)
        self.assertEqual(result["carriers"][0]["label_fields"], valid_fields())
        self.assertIsNone(result["carriers"][0]["parse_error"])

    def test_compressed_itxt_xmp(self):
        data = make_png([(b"iTXt", itxt(xmp_element(), compressed=True)), (b"IDAT", b"x")])
        result = scan_metadata(data, "image/png")
        self.assertEqual(len(result["carriers"]), 1)
        self.assertEqual(result["carriers"][0]["label_fields"]["ProduceID"], "produce-001")

    def test_xmp_attribute_and_xml_entities(self):
        data = make_png([(b"iTXt", itxt(xmp_attribute())), (b"IDAT", b"x")])
        carrier = scan_metadata(data)["carriers"][0]
        self.assertIn("attribute", carrier["profile"])
        self.assertEqual(carrier["label_fields"], valid_fields())

    def test_text_outer_aigc(self):
        data = make_png([(b"tEXt", b"AIGC\x00" + outer_json().encode()), (b"IDAT", b"x")])
        carrier = scan_metadata(data)["carriers"][0]
        self.assertIn("tEXt", carrier["location"])
        self.assertEqual(carrier["label_fields"]["Label"], "1")

    def test_bad_crc_warns_without_interrupting(self):
        data = make_png(
            [
                (b"vpAg", b"bad", True),
                (b"iTXt", itxt(xmp_element())),
                (b"IDAT", b"x"),
            ]
        )
        result = scan_metadata(data)
        self.assertEqual(len(result["carriers"]), 1)
        self.assertIn("PNG-chunk-crc", {issue["rule_id"] for issue in result["issues"]})
        self.assertEqual(next(issue for issue in result["issues"] if issue["rule_id"] == "PNG-chunk-crc")["severity"], "WARN")

    def test_xmp_before_between_and_after_idat(self):
        layouts = [
            [(b"iTXt", itxt(xmp_element())), (b"IDAT", b"a"), (b"IDAT", b"b")],
            [(b"IDAT", b"a"), (b"iTXt", itxt(xmp_element())), (b"IDAT", b"b")],
            [(b"IDAT", b"a"), (b"IDAT", b"b"), (b"iTXt", itxt(xmp_element()))],
        ]
        for chunks in layouts:
            with self.subTest(chunks=[chunk[0] for chunk in chunks]):
                self.assertEqual(len(scan_metadata(make_png(chunks))["carriers"]), 1)

    def test_duplicate_xmp_and_text_is_error(self):
        data = make_png(
            [
                (b"iTXt", itxt(xmp_element())),
                (b"tEXt", b"AIGC\x00" + outer_json().encode()),
                (b"IDAT", b"x"),
            ]
        )
        result = scan_metadata(data)
        self.assertEqual(len(result["carriers"]), 2)
        issue = next(issue for issue in result["issues"] if issue["rule_id"] == "GB-6.1c-duplicate")
        self.assertEqual(issue["severity"], "ERROR")

    def test_unrelated_xmp_and_text_are_not_carriers(self):
        data = make_png(
            [
                (b"iTXt", itxt("<x:xmpmeta><dc:title>plain</dc:title></x:xmpmeta>")),
                (b"tEXt", b"Description\x00ordinary text"),
                (b"IDAT", b"x"),
            ]
        )
        result = scan_metadata(data)
        self.assertEqual(result["carriers"], [])
        self.assertIn("GB-6.1-missing", {issue["rule_id"] for issue in result["issues"]})

    def test_broken_compressed_xmp_warns_without_inventing_carrier(self):
        broken = b"XML:com.adobe.xmp\x00\x01\x00\x00\x00not-zlib"
        result = scan_metadata(make_png([(b"iTXt", broken), (b"IDAT", b"x")]))
        self.assertEqual(result["carriers"], [])
        issue = next(issue for issue in result["issues"] if issue["rule_id"] == "PNG-iTXt-decompress")
        self.assertEqual(issue["severity"], "WARN")
        self.assertIn("无法确认", issue["detail"])

    def test_malformed_aigc_json_has_parse_error(self):
        malformed = b'<TC260:AIGC>{"Label":</TC260:AIGC>'
        result = scan_metadata(make_png([(b"iTXt", itxt(malformed)), (b"IDAT", b"x")]))
        carrier = result["carriers"][0]
        self.assertIsNone(carrier["label_fields"])
        self.assertIsInstance(carrier["parse_error"], str)
        self.assertIn("TC260-AIGC-parse", {issue["rule_id"] for issue in result["issues"]})

    def test_raw_preview_is_truncated(self):
        fields = valid_fields(ReservedCode2="x" * 800)
        result = scan_metadata(make_png([(b"iTXt", itxt(xmp_element(fields))), (b"IDAT", b"x")]))
        self.assertEqual(len(result["carriers"][0]["raw_preview"]), 513)
        self.assertTrue(result["carriers"][0]["raw_preview"].endswith("…"))


class JpegAndWebpScanTests(unittest.TestCase):
    def test_jpeg_app1_xmp(self):
        result = scan_metadata(make_jpeg([xmp_app1(xmp_element())]), "image/jpeg")
        self.assertEqual(result["format"], "jpeg")
        self.assertEqual((result["width"], result["height"]), (80, 60))
        self.assertEqual(result["carriers"][0]["label_fields"], valid_fields())

    def test_jpeg_com_embedded_outer_json(self):
        com = jpeg_segment(0xFE, b"comment prefix " + outer_json().encode())
        result = scan_metadata(make_jpeg([com]))
        self.assertIn("COM", result["carriers"][0]["location"])
        self.assertEqual(result["carriers"][0]["label_fields"], valid_fields())

    def test_exif_little_endian_ascii_offset(self):
        value = b"ASCII\x00\x00\x00" + outer_json().encode("ascii")
        result = scan_metadata(make_jpeg([exif_usercomment(value, "II")]))
        self.assertEqual(result["carriers"][0]["label_fields"], valid_fields())
        self.assertIn("IFD0", result["carriers"][0]["location"])

    def test_exif_big_endian_exif_ifd_utf16(self):
        value = b"UNICODE\x00\xfe\xff" + outer_json().encode("utf-16-be")
        result = scan_metadata(make_jpeg([exif_usercomment(value, "MM", use_pointer=True)]))
        self.assertEqual(result["carriers"][0]["label_fields"], valid_fields())
        self.assertIn("ExifIFD", result["carriers"][0]["location"])

    def test_exif_inline_usercomment_is_examined(self):
        result = scan_metadata(make_jpeg([exif_usercomment(b"AIGC", inline=True)]))
        self.assertEqual(len(result["carriers"]), 1)
        self.assertEqual(result["carriers"][0]["raw_preview"], "AIGC")
        self.assertIsNotNone(result["carriers"][0]["parse_error"])

    def test_sos_entropy_markers_are_not_scanned(self):
        fake_xmp = xmp_app1(xmp_element())
        result = scan_metadata(make_jpeg([], entropy=b"\x11" + fake_xmp + b"\xff\xd9"))
        self.assertEqual(result["carriers"], [])

    def test_webp_xmp_and_dimensions(self):
        result = scan_metadata(make_webp(xmp_element()), "image/webp")
        self.assertEqual(result["format"], "webp")
        self.assertEqual((result["width"], result["height"]), (321, 241))
        self.assertEqual(result["carriers"][0]["label_fields"], valid_fields())

    def test_unsupported_data_is_structured_result(self):
        result = scan_metadata(b"not an image", "image/gif")
        self.assertEqual(result["format"], "gif")
        self.assertIsNone(result["width"])
        self.assertEqual(result["carriers"], [])
        self.assertTrue(result["issues"])


class LabelWriterTests(unittest.TestCase):
    def test_png_write_preserves_existing_xmp_verbatim_except_aigc(self):
        original_xmp = xmp_element(extra='dc:title="literal-title" TC260:Other="keep"')
        ordinary = png_chunk(b"tEXt", b"Description\x00keep me")
        data = make_png(
            [
                (b"iTXt", itxt(original_xmp)),
                (b"tEXt", b"Description\x00keep me"),
                (b"IDAT", b"pixels"),
            ]
        )
        updated_fields = valid_fields(ProduceID="new-id", PropagateID="new-id")
        written = write_label(data, "image/png", updated_fields)
        self.assertTrue(written.endswith(data[data.rfind(b"\x00\x00\x00\x00IEND") :]))
        chunks_text = written.decode("latin-1")
        self.assertIn('dc:title="literal-title"', chunks_text)
        self.assertIn('TC260:Other="keep"', chunks_text)
        self.assertIn(ordinary, written)
        result = scan_metadata(written)
        self.assertEqual(len(result["carriers"]), 1)
        self.assertEqual(result["carriers"][0]["label_fields"], updated_fields)

    def test_png_write_keeps_compression_language_and_translated_keyword(self):
        data = make_png([(b"iTXt", itxt(xmp_element(), compressed=True)), (b"IDAT", b"x")])
        written = write_label(data, "image/png", valid_fields(Label="2"))
        keyword_offset = written.index(b"XML:com.adobe.xmp")
        compression_flag = written[keyword_offset + len(b"XML:com.adobe.xmp") + 1]
        self.assertEqual(compression_flag, 1)
        self.assertIn(b"en\x00Translated\x00", written)
        result = scan_metadata(written)
        self.assertEqual(result["carriers"][0]["label_fields"]["Label"], "2")

    def test_png_default_does_not_merge_existing_text(self):
        data = make_png([(b"tEXt", b"AIGC\x00" + outer_json().encode()), (b"IDAT", b"x")])
        written = write_label(data, "image/png", valid_fields(), merge_duplicate=False)
        self.assertEqual(len(scan_metadata(written)["carriers"]), 2)

    def test_png_merge_consolidates_and_preserves_unrelated_chunks(self):
        ordinary_text = png_chunk(b"tEXt", b"Description\x00ordinary")
        custom = png_chunk(b"vpAg", b"custom")
        data = make_png(
            [
                (b"iTXt", itxt(xmp_element())),
                (b"tEXt", b"AIGC\x00" + outer_json().encode()),
                (b"IDAT", b"x"),
            ]
        )
        # Add raw chunks after IHDR without changing their bytes.
        insertion = 8 + len(png_chunk(b"IHDR", make_png([])[16:29]))
        data = data[:insertion] + ordinary_text + custom + data[insertion:]
        written = write_label(data, "image/png", valid_fields(), merge_duplicate=True)
        self.assertEqual(len(scan_metadata(written)["carriers"]), 1)
        self.assertIn(ordinary_text, written)
        self.assertIn(custom, written)
        self.assertNotIn(b"AIGC\x00" + outer_json().encode(), written)

    def test_png_merge_two_xmp_carriers(self):
        data = make_png(
            [
                (b"iTXt", itxt(xmp_element())),
                (b"iTXt", itxt(xmp_attribute(valid_fields(Label="2")))),
                (b"IDAT", b"x"),
            ]
        )
        written = write_label(data, "image/png", valid_fields(Label="3"), merge_duplicate=True)
        result = scan_metadata(written)
        self.assertEqual(len(result["carriers"]), 1)
        self.assertEqual(result["carriers"][0]["label_fields"]["Label"], "3")

    def test_jpeg_write_preserves_appn_and_all_sos_bytes(self):
        app0 = jpeg_segment(0xE0, b"JFIF\x00keep")
        dqt = jpeg_segment(0xDB, b"quantization")
        entropy = b"\x00\x11\xff\xe1random\xff\x00\x22\xff\xd9"
        data = make_jpeg([app0, dqt], entropy=entropy)
        written = write_label(data, "image/jpeg", valid_fields())
        self.assertIn(app0, written)
        self.assertIn(dqt, written)
        self.assertEqual(written.split(b"\xff\xda", 1)[1], data.split(b"\xff\xda", 1)[1])
        self.assertEqual(len(scan_metadata(written)["carriers"]), 1)

    def test_jpeg_existing_xmp_other_content_is_verbatim(self):
        original = xmp_element(extra='dc:title="keep-title" TC260:Other="same"')
        data = make_jpeg([xmp_app1(original)])
        written = write_label(data, "image/jpeg", valid_fields(Label="2"))
        self.assertIn(b'dc:title="keep-title"', written)
        self.assertIn(b'TC260:Other="same"', written)
        self.assertEqual(scan_metadata(written)["carriers"][0]["label_fields"]["Label"], "2")

    def test_jpeg_default_keeps_exif_duplicate(self):
        value = b"ASCII\x00\x00\x00" + outer_json().encode("ascii")
        data = make_jpeg([exif_usercomment(value)])
        written = write_label(data, "image/jpeg", valid_fields())
        self.assertEqual(len(scan_metadata(written)["carriers"]), 2)

    def test_jpeg_merge_xmp_com_and_exif_to_one(self):
        value = b"ASCII\x00\x00\x00" + outer_json().encode("ascii")
        exif = exif_usercomment(value, "MM", use_pointer=True)
        com = jpeg_segment(0xFE, outer_json().encode())
        data = make_jpeg([xmp_app1(xmp_element()), exif, com], entropy=b"abc\xff\xd9")
        written = write_label(data, "image/jpeg", valid_fields(Label="3"), merge_duplicate=True)
        result = scan_metadata(written)
        self.assertEqual(len(result["carriers"]), 1)
        self.assertEqual(result["carriers"][0]["label_fields"]["Label"], "3")
        self.assertNotIn(com, written)
        self.assertEqual(written.split(b"\xff\xda", 1)[1], data.split(b"\xff\xda", 1)[1])

    def test_writer_rejects_webp_and_bad_fields(self):
        with self.assertRaises(ValueError):
            write_label(make_webp(xmp_element()), "image/webp", valid_fields())
        with self.assertRaises(TypeError):
            write_label(make_png([(b"IDAT", b"x")]), "image/png", None)


if __name__ == "__main__":
    unittest.main()
