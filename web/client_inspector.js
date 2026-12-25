(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  } else {
    root.ClientInspector = api;
  }
}(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";

  var PNG_SIGNATURE = [137, 80, 78, 71, 13, 10, 26, 10];
  var XMP_IDENTIFIER = "http://ns.adobe.com/xap/1.0/\x00";
  var LABEL_KEYS = [
    "Label", "ContentProducer", "ProduceID", "ContentPropagator",
    "PropagateID", "ReservedCode1", "ReservedCode2"
  ];
  var crcTable = null;

  function makeResult(format) {
    return {
      format: format,
      width: null,
      height: null,
      carriers: [],
      issues: [],
      metadata_label_count: 0,
      metadata_labels: []
    };
  }

  function addIssue(result, ruleID, standardRef, severity, title, detail) {
    result.issues.push({
      rule_id: ruleID,
      standard_ref: standardRef,
      severity: severity,
      title: title,
      detail: detail
    });
  }

  function matchesAt(bytes, expected, offset) {
    if (offset + expected.length > bytes.length) return false;
    for (var i = 0; i < expected.length; i += 1) {
      if (bytes[offset + i] !== expected[i]) return false;
    }
    return true;
  }

  function readU32(bytes, offset) {
    return ((bytes[offset] * 0x1000000) +
      ((bytes[offset + 1] << 16) | (bytes[offset + 2] << 8) | bytes[offset + 3])) >>> 0;
  }

  function readU16(bytes, offset) {
    return (bytes[offset] << 8) | bytes[offset + 1];
  }

  function decodeASCII(bytes, start, end) {
    var text = "";
    for (var i = start; i < end; i += 1) text += String.fromCharCode(bytes[i]);
    return text;
  }

  function decodeUTF8(bytes, start, end) {
    var view = bytes.subarray(start, end);
    if (typeof TextDecoder !== "undefined") {
      return new TextDecoder("utf-8", { fatal: false }).decode(view);
    }
    var encoded = "";
    for (var i = 0; i < view.length; i += 1) {
      encoded += "%" + ("0" + view[i].toString(16)).slice(-2);
    }
    try {
      return decodeURIComponent(encoded);
    } catch (error) {
      return decodeASCII(bytes, start, end);
    }
  }

  function decodePNGText(bytes, start, end) {
    if (typeof TextDecoder !== "undefined") {
      try {
        return new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(start, end));
      } catch (error) {
        return decodeASCII(bytes, start, end);
      }
    }
    return decodeUTF8(bytes, start, end);
  }

  function preview(text) {
    return text.length > 240 ? text.slice(0, 240) + "…" : text;
  }

  function decodeXML(value) {
    return value.replace(/&(#x[0-9a-f]+|#[0-9]+|amp|lt|gt|quot|apos);/gi, function (whole, entity) {
      var lower = entity.toLowerCase();
      var named = { amp: "&", lt: "<", gt: ">", quot: "\"", apos: "'" };
      if (Object.prototype.hasOwnProperty.call(named, lower)) return named[lower];
      var codePoint = lower.slice(0, 2) === "#x" ?
        parseInt(lower.slice(2), 16) : parseInt(lower.slice(1), 10);
      if (!isFinite(codePoint) || codePoint < 0 || codePoint > 0x10FFFF) return whole;
      if (typeof String.fromCodePoint === "function") return String.fromCodePoint(codePoint);
      return String.fromCharCode(codePoint);
    });
  }

  function normalizeLabel(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      throw new Error("AIGC 标识必须是 JSON 对象");
    }
    var fields = Object.prototype.hasOwnProperty.call(value, "AIGC") ? value.AIGC : value;
    if (!fields || typeof fields !== "object" || Array.isArray(fields)) {
      throw new Error("外层 AIGC 字段必须是 JSON 对象");
    }
    var recognized = false;
    for (var i = 0; i < LABEL_KEYS.length; i += 1) {
      if (Object.prototype.hasOwnProperty.call(fields, LABEL_KEYS[i])) {
        recognized = true;
        break;
      }
    }
    if (!recognized) throw new Error("JSON 中未找到 AIGC 标识字段");
    return fields;
  }

  function parseJSONLabel(raw) {
    var text = raw.replace(/^\uFEFF/, "").trim();
    if (!text) throw new Error("AIGC 标识内容为空");
    return normalizeLabel(JSON.parse(text));
  }

  function extractXMPValues(xml) {
    var withoutComments = xml.replace(/<!--[\s\S]*?(?:-->|$)/g, "");
    var elementPattern = /<TC260:AIGC\b[^>]*>([\s\S]*?)<\/TC260:AIGC\s*>/gi;
    var attributePattern = /\bTC260:AIGC\s*=\s*(["'])([\s\S]*?)\1/gi;
    var values = [];
    var match;
    while ((match = elementPattern.exec(withoutComments)) !== null) {
      values.push({ index: match.index, raw: match[1] });
    }
    while ((match = attributePattern.exec(withoutComments)) !== null) {
      values.push({ index: match.index, raw: match[2] });
    }
    values.sort(function (left, right) { return left.index - right.index; });
    return values.map(function (value) { return value.raw; });
  }

  function validateLabel(fields, location, result) {
    for (var i = 0; i < LABEL_KEYS.length; i += 1) {
      var key = LABEL_KEYS[i];
      if (!Object.prototype.hasOwnProperty.call(fields, key) || typeof fields[key] !== "string") {
        addIssue(result, "GB-E-field-type", "GB 45438—2025 附录 E", "ERROR",
          "隐式标识字段类型错误", location + " 的 " + key + " 必须是字符串");
      }
    }
    if (typeof fields.Label === "string" && ["1", "2", "3"].indexOf(fields.Label) === -1) {
      addIssue(result, "GB-E-label-value", "GB 45438—2025 附录 E", "ERROR",
        "Label 取值无效", location + " 的 Label 仅允许为 1、2 或 3");
    }
    var required = ["ContentProducer", "ProduceID", "ContentPropagator", "PropagateID"];
    for (var j = 0; j < required.length; j += 1) {
      if (typeof fields[required[j]] === "string" && fields[required[j]] === "") {
        addIssue(result, "GB-E-required-empty", "GB 45438—2025 附录 E", "ERROR",
          "隐式标识必填字段为空", location + " 的 " + required[j] + " 不能为空");
      }
    }
    var serialized;
    try { serialized = JSON.stringify(fields); } catch (error) { serialized = ""; }
    if (/[^\x00-\x7F]/.test(serialized)) {
      addIssue(result, "GB-E-non-ascii", "GB 45438—2025 附录 E", "WARN",
        "隐式标识含非 ASCII 字符", location + " 可能存在跨软件编码兼容问题");
    }
  }

  function carrierRecord(location, profile, raw, fields, parseError) {
    return {
      location: location,
      profile: profile,
      raw_preview: preview(raw || ""),
      label_fields: fields || null,
      parse_error: parseError || null
    };
  }

  function addJSONCarrier(result, location, profile, raw) {
    try {
      var fields = parseJSONLabel(raw);
      result.carriers.push(carrierRecord(location, profile, raw, fields, null));
      result.metadata_labels.push(fields);
      validateLabel(fields, location, result);
    } catch (error) {
      var message = error && error.message ? error.message : String(error);
      result.carriers.push(carrierRecord(location, profile, raw, null, message));
      addIssue(result, "METADATA-PARSE", "TC260-PG-20259A", "ERROR",
        "隐式标识解析失败", location + ": " + message);
    }
  }

  function addXMPCarrier(result, location, xml) {
    var values = extractXMPValues(xml);
    for (var i = 0; i < values.length; i += 1) {
      var occurrence = values.length > 1 ? location + "#" + (i + 1) : location;
      try {
        var fields = parseJSONLabel(decodeXML(values[i]));
        result.carriers.push(carrierRecord(occurrence, "TC260-PG-20259A", xml, fields, null));
        result.metadata_labels.push(fields);
        validateLabel(fields, occurrence, result);
      } catch (error) {
        var message = error && error.message ? error.message : String(error);
        result.carriers.push(carrierRecord(occurrence, "TC260-PG-20259A", xml, null, message));
        addIssue(result, "METADATA-PARSE", "TC260-PG-20259A", "ERROR",
          "XMP 隐式标识解析失败", occurrence + ": " + message);
      }
    }
  }

  function getCRCTable() {
    if (crcTable) return crcTable;
    crcTable = new Uint32Array(256);
    for (var n = 0; n < 256; n += 1) {
      var value = n;
      for (var k = 0; k < 8; k += 1) {
        value = (value & 1) ? (0xEDB88320 ^ (value >>> 1)) : (value >>> 1);
      }
      crcTable[n] = value >>> 0;
    }
    return crcTable;
  }

  function crc32(bytes, start, end) {
    var table = getCRCTable();
    var crc = 0xFFFFFFFF;
    for (var i = start; i < end; i += 1) {
      crc = table[(crc ^ bytes[i]) & 0xFF] ^ (crc >>> 8);
    }
    return (crc ^ 0xFFFFFFFF) >>> 0;
  }

  function parseITXt(bytes, start, end) {
    var keywordEnd = start;
    while (keywordEnd < end && bytes[keywordEnd] !== 0) keywordEnd += 1;
    if (keywordEnd >= end) return { keyword: null, error: "iTXt 缺少关键字终止符" };
    var keyword = decodeASCII(bytes, start, keywordEnd);
    var cursor = keywordEnd + 1;
    if (cursor + 2 > end) return { keyword: keyword, error: "iTXt 缺少压缩标志" };
    var compressionFlag = bytes[cursor];
    cursor += 2;
    while (cursor < end && bytes[cursor] !== 0) cursor += 1;
    cursor += 1;
    while (cursor < end && bytes[cursor] !== 0) cursor += 1;
    cursor += 1;
    if (cursor > end) return { keyword: keyword, error: "iTXt 语言或译名字段不完整" };
    return {
      keyword: keyword,
      compressionFlag: compressionFlag,
      textStart: cursor,
      error: null
    };
  }

  function inspectPNG(bytes) {
    var result = makeResult("PNG");
    var offset = 8;
    while (offset < bytes.length) {
      if (offset + 12 > bytes.length) {
        addIssue(result, "PNG-TRUNCATED", "PNG specification", "ERROR",
          "PNG chunk 不完整", "文件末尾存在截断的 chunk");
        break;
      }
      var length = readU32(bytes, offset);
      var dataStart = offset + 8;
      var dataEnd = dataStart + length;
      var next = dataEnd + 4;
      if (dataEnd < dataStart || next > bytes.length) {
        addIssue(result, "PNG-TRUNCATED", "PNG specification", "ERROR",
          "PNG chunk 长度越界", "位于字节 " + offset + " 的 chunk 已截断");
        break;
      }
      var type = decodeASCII(bytes, offset + 4, offset + 8);
      var expectedCRC = readU32(bytes, dataEnd);
      var actualCRC = crc32(bytes, offset + 4, dataEnd);
      if (expectedCRC !== actualCRC) {
        addIssue(result, "PNG-CRC", "PNG specification", "WARN",
          "PNG chunk CRC 校验失败", type + " 位于字节 " + offset + "；仍继续扫描元数据");
      }

      if (type === "IHDR" && length >= 8) {
        result.width = readU32(bytes, dataStart);
        result.height = readU32(bytes, dataStart + 4);
      } else if (type === "iTXt") {
        var itxt = parseITXt(bytes, dataStart, dataEnd);
        if (itxt.keyword === "XML:com.adobe.xmp") {
          var location = "png:iTXt:XMP";
          if (itxt.error) {
            result.carriers.push(carrierRecord(location, "TC260-PG-20259A", "", null, itxt.error));
            addIssue(result, "METADATA-PARSE", "TC260-PG-20259A", "ERROR",
              "iTXt XMP 结构不完整", itxt.error);
          } else if (itxt.compressionFlag === 1) {
            var warning = "压缩 iTXt XMP 需要 inflate；同步浏览器解析器未解压此载体";
            result.carriers.push(carrierRecord(location, "TC260-PG-20259A", "", null, warning));
            addIssue(result, "PNG-XMP-COMPRESSED", "TC260-PG-20259A", "WARN",
              "暂不支持压缩 XMP", warning);
          } else if (itxt.compressionFlag === 0) {
            addXMPCarrier(result, location, decodeUTF8(bytes, itxt.textStart, dataEnd));
          } else {
            var flagError = "未知 iTXt compression_flag: " + itxt.compressionFlag;
            result.carriers.push(carrierRecord(location, "TC260-PG-20259A", "", null, flagError));
            addIssue(result, "METADATA-PARSE", "TC260-PG-20259A", "ERROR",
              "iTXt 压缩标志无效", flagError);
          }
        }
      } else if (type === "tEXt") {
        var separator = dataStart;
        while (separator < dataEnd && bytes[separator] !== 0) separator += 1;
        if (separator < dataEnd && decodeASCII(bytes, dataStart, separator) === "AIGC") {
          addJSONCarrier(result, "png:tEXt:AIGC", "GB 45438—2025 附录 E",
            decodePNGText(bytes, separator + 1, dataEnd));
        }
      }
      offset = next;
      if (type === "IEND") break;
    }
    return finish(result);
  }

  function isSOF(marker) {
    return [0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF].indexOf(marker) !== -1;
  }

  function isStandalone(marker) {
    return marker === 0x01 || (marker >= 0xD0 && marker <= 0xD9);
  }

  function looksLikeCOMAIGC(text) {
    var trimmed = text.trim();
    return /^AIGC\s*[:=]/i.test(trimmed) ||
      /^\{\s*"AIGC"\s*:/.test(trimmed) ||
      (/^\{/.test(trimmed) && /"Label"\s*:/.test(trimmed) && /"ProduceID"\s*:/.test(trimmed));
  }

  function inspectJPEG(bytes) {
    var result = makeResult("JPEG");
    var offset = 2;
    while (offset < bytes.length) {
      if (bytes[offset] !== 0xFF) {
        addIssue(result, "JPEG-MARKER", "JPEG specification", "ERROR",
          "JPEG marker 结构异常", "在字节 " + offset + " 处未找到 marker；停止扫描");
        break;
      }
      while (offset < bytes.length && bytes[offset] === 0xFF) offset += 1;
      if (offset >= bytes.length) break;
      var marker = bytes[offset];
      offset += 1;
      if (marker === 0xD9 || marker === 0xDA) break;
      if (isStandalone(marker)) continue;
      if (offset + 2 > bytes.length) {
        addIssue(result, "JPEG-TRUNCATED", "JPEG specification", "ERROR",
          "JPEG 段长度缺失", "marker FF" + marker.toString(16).toUpperCase() +  " 后长度不完整");
        break;
      }
      var segmentLength = readU16(bytes, offset);
      var dataStart = offset + 2;
      var dataEnd = offset + segmentLength;
      if (segmentLength < 2 || dataEnd > bytes.length) {
        addIssue(result, "JPEG-TRUNCATED", "JPEG specification", "ERROR",
          "JPEG 段已截断", "marker FF" + marker.toString(16).toUpperCase() + " 长度越界");
        break;
      }

      if (isSOF(marker)) {
        if (dataEnd - dataStart >= 5) {
          result.height = readU16(bytes, dataStart + 1);
          result.width = readU16(bytes, dataStart + 3);
        }
      } else if (marker === 0xE1) {
        var identifierLength = XMP_IDENTIFIER.length;
        if (matchesAt(bytes, XMP_IDENTIFIER.split("").map(function (character) {
          return character.charCodeAt(0);
        }), dataStart)) {
          addXMPCarrier(result, "jpeg:APP1:XMP",
            decodeUTF8(bytes, dataStart + identifierLength, dataEnd));
        }
      } else if (marker === 0xFE) {
        var comment = decodeUTF8(bytes, dataStart, dataEnd).replace(/^\uFEFF/, "");
        if (looksLikeCOMAIGC(comment)) {
          comment = comment.trim().replace(/^AIGC\s*[:=]\s*/i, "");
          addJSONCarrier(result, "jpeg:COM:AIGC", "GB 45438—2025 附录 E", comment);
        }
      }
      offset = dataEnd;
    }
    return finish(result);
  }

  function finish(result) {
    result.metadata_label_count = result.metadata_labels.length;
    if (result.metadata_label_count > 1) {
      addIssue(result, "GB-6.1c-duplicate", "GB 45438—2025 §6.1(c)", "ERROR",
        "存在重复隐式标识", "同一文件扫描到 " + result.metadata_label_count + " 份标识，标准只允许 1 份");
    } else if (result.metadata_label_count === 0) {
      addIssue(result, "GB-6.1-missing", "GB 45438—2025 §6.1", "WARN",
        "未检测到隐式标识", "声明为 AI 生成或合成的图片应补加文件元数据隐式标识");
    }
    return result;
  }

  function inspectImage(bytes) {
    if (!(bytes instanceof Uint8Array)) {
      throw new TypeError("inspectImage(bytes) 需要 Uint8Array");
    }
    if (matchesAt(bytes, PNG_SIGNATURE, 0)) return inspectPNG(bytes);
    if (bytes.length >= 2 && bytes[0] === 0xFF && bytes[1] === 0xD8) return inspectJPEG(bytes);
    var result = makeResult("unknown");
    addIssue(result, "FORMAT-UNSUPPORTED", "TC260-PG-20259A", "ERROR",
      "不支持的图片格式", "本地同步解析器仅支持真实 PNG 与 JPEG 二进制");
    return result;
  }

  return { inspectImage: inspectImage };
}));
