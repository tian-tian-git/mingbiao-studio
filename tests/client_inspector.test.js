"use strict";

var assert = require("assert");
var ClientInspector = require("../web/client_inspector.js");
var inspectImage = ClientInspector.inspectImage;

function concat(parts) {
  var arrays = parts.map(function (part) {
    return part instanceof Uint8Array ? part : Uint8Array.from(part);
  });
  var length = arrays.reduce(function (sum, part) { return sum + part.length; }, 0);
  var output = new Uint8Array(length);
  var offset = 0;
  arrays.forEach(function (part) {
    output.set(part, offset);
    offset += part.length;
  });
  return output;
}

function ascii(text) {
  return Uint8Array.from(text.split("").map(function (character) {
    return character.charCodeAt(0);
  }));
}

function utf8(text) {
  return new Uint8Array(Buffer.from(text, "utf8"));
}

function u32(value) {
  return Uint8Array.from([
    Math.floor(value / 0x1000000) & 0xFF,
    (value >>> 16) & 0xFF,
    (value >>> 8) & 0xFF,
    value & 0xFF
  ]);
}

function u16(value) {
  return Uint8Array.from([(value >>> 8) & 0xFF, value & 0xFF]);
}

function crc32(bytes) {
  var crc = 0xFFFFFFFF;
  for (var i = 0; i < bytes.length; i += 1) {
    crc ^= bytes[i];
    for (var bit = 0; bit < 8; bit += 1) {
      crc = (crc & 1) ? (0xEDB88320 ^ (crc >>> 1)) : (crc >>> 1);
    }
  }
  return (crc ^ 0xFFFFFFFF) >>> 0;
}

function pngChunk(type, data) {
  var typeBytes = ascii(type);
  var body = concat([typeBytes, data]);
  return concat([u32(data.length), body, u32(crc32(body))]);
}

function makePNG(width, height, metadataChunks) {
  var ihdr = concat([u32(width), u32(height), [8, 2, 0, 0, 0]]);
  return concat([
    [137, 80, 78, 71, 13, 10, 26, 10],
    pngChunk("IHDR", ihdr),
    concat(metadataChunks || []),
    pngChunk("IDAT", new Uint8Array(0)),
    pngChunk("IEND", new Uint8Array(0))
  ]);
}

function textChunk(label) {
  return pngChunk("tEXt", concat([
    ascii("AIGC"), [0], utf8(JSON.stringify({ AIGC: label }))
  ]));
}

function itxtChunk(xml, compressionFlag) {
  return pngChunk("iTXt", concat([
    ascii("XML:com.adobe.xmp"),
    [0, compressionFlag || 0, 0, 0, 0],
    utf8(xml)
  ]));
}

function jpegSegment(marker, data) {
  return concat([[0xFF, marker], u16(data.length + 2), data]);
}

function sof(width, height) {
  return jpegSegment(0xC0, concat([
    [8], u16(height), u16(width), [1, 1, 0x11, 0]
  ]));
}

function app1XMP(xml) {
  return jpegSegment(0xE1, concat([
    ascii("http://ns.adobe.com/xap/1.0/"), [0], utf8(xml)
  ]));
}

function makeJPEG(width, height, beforeSOS, afterSOS) {
  return concat([
    [0xFF, 0xD8],
    concat(beforeSOS || []),
    sof(width, height),
    jpegSegment(0xDA, [1, 1, 0, 0, 63, 0]),
    concat(afterSOS || []),
    [0xFF, 0xD9]
  ]);
}

function label(overrides) {
  var value = {
    Label: "1",
    ContentProducer: "producer-001",
    ProduceID: "produce-001",
    ContentPropagator: "producer-001",
    PropagateID: "produce-001",
    ReservedCode1: "",
    ReservedCode2: ""
  };
  Object.keys(overrides || {}).forEach(function (key) { value[key] = overrides[key]; });
  return value;
}

function xmlEscapeJSON(value) {
  return JSON.stringify(value).replace(/&/g, "&amp;").replace(/"/g, "&quot;");
}

var tests = [];
function test(name, fn) { tests.push({ name: name, fn: fn }); }

test("exports a synchronous inspectImage function", function () {
  assert.strictEqual(typeof inspectImage, "function");
  assert.throws(function () { inspectImage([]); }, /Uint8Array/);
});

test("parses real PNG tEXt AIGC and IHDR dimensions", function () {
  var expected = label({ ProduceID: "png-text-1", PropagateID: "png-text-1" });
  var bytes = makePNG(640, 480, [textChunk(expected)]);
  var result = inspectImage(bytes);
  assert.strictEqual(result.format, "PNG");
  assert.strictEqual(result.width, 640);
  assert.strictEqual(result.height, 480);
  assert.strictEqual(result.metadata_label_count, 1);
  assert.deepStrictEqual(result.metadata_labels[0], expected);
  assert.strictEqual(result.carriers[0].location, "png:tEXt:AIGC");
  assert.strictEqual(result.carriers[0].parse_error, null);
});

test("parses uncompressed PNG iTXt TC260:AIGC element and XML entities", function () {
  var expected = label({ Label: "2", ProduceID: "png-itxt-2", PropagateID: "png-itxt-2" });
  var xml = "<x:xmpmeta xmlns:x=\"adobe:ns:meta/\"><rdf:RDF " +
    "xmlns:rdf=\"http://www.w3.org/1999/02/22-rdf-syntax-ns#\" " +
    "xmlns:TC260=\"http://www.tc260.org.cn/ns/AIGC/1.0/\">" +
    "<TC260:AIGC>" + xmlEscapeJSON(expected) + "</TC260:AIGC>" +
    "</rdf:RDF></x:xmpmeta>";
  var result = inspectImage(makePNG(320, 200, [itxtChunk(xml, 0)]));
  assert.strictEqual(result.width, 320);
  assert.strictEqual(result.height, 200);
  assert.strictEqual(result.metadata_label_count, 1);
  assert.deepStrictEqual(result.metadata_labels[0], expected);
  assert.strictEqual(result.carriers[0].location, "png:iTXt:XMP");
});

test("parses JPEG APP1 TC260:AIGC attribute and SOF dimensions", function () {
  var expected = label({ Label: "3", ProduceID: "jpeg-app1-3", PropagateID: "jpeg-app1-3" });
  var xml = "<rdf:Description xmlns:rdf=\"http://www.w3.org/1999/02/22-rdf-syntax-ns#\" " +
    "xmlns:TC260=\"http://www.tc260.org.cn/ns/AIGC/1.0/\" " +
    "TC260:AIGC='" + xmlEscapeJSON({ AIGC: expected }) + "'/>";
  var result = inspectImage(makeJPEG(1024, 768, [app1XMP(xml)], []));
  assert.strictEqual(result.format, "JPEG");
  assert.strictEqual(result.width, 1024);
  assert.strictEqual(result.height, 768);
  assert.strictEqual(result.metadata_label_count, 1);
  assert.deepStrictEqual(result.metadata_labels[0], expected);
  assert.strictEqual(result.carriers[0].location, "jpeg:APP1:XMP");
});

test("counts duplicate labels across PNG tEXt and iTXt", function () {
  var first = label({ ProduceID: "duplicate-a", PropagateID: "duplicate-a" });
  var second = label({ ProduceID: "duplicate-b", PropagateID: "duplicate-b" });
  var xml = "<TC260:AIGC>" + JSON.stringify(second) + "</TC260:AIGC>";
  var result = inspectImage(makePNG(64, 32, [textChunk(first), itxtChunk(xml, 0)]));
  assert.strictEqual(result.metadata_label_count, 2);
  assert.strictEqual(result.metadata_labels.length, 2);
  assert.strictEqual(result.carriers.length, 2);
  assert.ok(result.issues.some(function (issue) {
    return issue.rule_id === "GB-6.1c-duplicate" && issue.severity === "ERROR";
  }));
});

test("reads JPEG COM AIGC and ignores all metadata after SOS", function () {
  var expected = label({ ProduceID: "jpeg-com", PropagateID: "jpeg-com" });
  var ignored = label({ ProduceID: "must-not-be-read", PropagateID: "must-not-be-read" });
  var before = jpegSegment(0xFE, utf8(JSON.stringify({ AIGC: expected })));
  var after = jpegSegment(0xFE, utf8(JSON.stringify({ AIGC: ignored })));
  var result = inspectImage(makeJPEG(90, 60, [before], [after]));
  assert.strictEqual(result.metadata_label_count, 1);
  assert.strictEqual(result.carriers[0].location, "jpeg:COM:AIGC");
  assert.deepStrictEqual(result.metadata_labels[0], expected);
  assert.ok(!result.issues.some(function (issue) { return issue.rule_id === "GB-6.1c-duplicate"; }));
});

test("counts every duplicate element inside one XMP carrier", function () {
  var first = label({ ProduceID: "same-xmp-a", PropagateID: "same-xmp-a" });
  var second = label({ ProduceID: "same-xmp-b", PropagateID: "same-xmp-b" });
  var xml = "<TC260:AIGC>" + JSON.stringify(first) + "</TC260:AIGC>" +
    "<TC260:AIGC>" + JSON.stringify(second) + "</TC260:AIGC>";
  var result = inspectImage(makePNG(64, 64, [itxtChunk(xml, 0)]));
  assert.strictEqual(result.metadata_label_count, 2);
  assert.deepStrictEqual(result.metadata_labels, [first, second]);
  assert.strictEqual(result.carriers[0].location, "png:iTXt:XMP#1");
  assert.strictEqual(result.carriers[1].location, "png:iTXt:XMP#2");
  assert.ok(result.issues.some(function (issue) { return issue.rule_id === "GB-6.1c-duplicate"; }));
});

test("ignores XML comments without hiding a real XMP attribute", function () {
  var expected = label({ ProduceID: "real-attribute", PropagateID: "real-attribute" });
  var xml = "<!--<TC260:AIGC>not JSON and not a real node</TC260:AIGC>-->" +
    "<rdf:Description TC260:AIGC='" + xmlEscapeJSON({ AIGC: expected }) + "'/>";
  var result = inspectImage(makePNG(32, 32, [itxtChunk(xml, 0)]));
  assert.strictEqual(result.metadata_label_count, 1);
  assert.deepStrictEqual(result.metadata_labels[0], expected);
  assert.strictEqual(result.carriers.length, 1);
  assert.strictEqual(result.carriers[0].parse_error, null);
});

test("accepts Latin-1 tEXt while preserving valid UTF-8 support", function () {
  var expected = label({ ContentProducer: "café", ContentPropagator: "café" });
  var jsonParts = JSON.stringify({ AIGC: expected }).split("é");
  var data = concat([
    ascii("AIGC"), [0], ascii(jsonParts[0]), [0xE9], ascii(jsonParts[1]),
    [0xE9], ascii(jsonParts[2])
  ]);
  var result = inspectImage(makePNG(32, 32, [pngChunk("tEXt", data)]));
  assert.strictEqual(result.metadata_label_count, 1);
  assert.deepStrictEqual(result.metadata_labels[0], expected);
  assert.ok(result.issues.some(function (issue) { return issue.rule_id === "GB-E-non-ascii"; }));
});

test("reports compressed iTXt XMP explicitly without pretending to parse it", function () {
  var result = inspectImage(makePNG(20, 10, [itxtChunk("not-inflated", 1)]));
  assert.strictEqual(result.metadata_label_count, 0);
  assert.strictEqual(result.carriers.length, 1);
  assert.ok(result.carriers[0].parse_error.indexOf("inflate") !== -1);
  assert.ok(result.issues.some(function (issue) {
    return issue.rule_id === "PNG-XMP-COMPRESSED" && issue.severity === "WARN";
  }));
});

test("warns on a bad PNG CRC but still reads its label", function () {
  var chunk = textChunk(label());
  chunk[chunk.length - 1] ^= 0xFF;
  var result = inspectImage(makePNG(16, 16, [chunk]));
  assert.strictEqual(result.metadata_label_count, 1);
  assert.ok(result.issues.some(function (issue) { return issue.rule_id === "PNG-CRC"; }));
});

var failures = 0;
tests.forEach(function (entry) {
  try {
    entry.fn();
    console.log("ok - " + entry.name);
  } catch (error) {
    failures += 1;
    console.error("not ok - " + entry.name);
    console.error(error && error.stack ? error.stack : error);
  }
});
if (failures) {
  console.error(failures + " of " + tests.length + " tests failed");
  process.exitCode = 1;
} else {
  console.log(tests.length + " client inspector tests passed");
}
