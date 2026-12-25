(() => {
  "use strict";
  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => [...document.querySelectorAll(selector)];
  const state = { backend: false, health: null, samples: [], items: [], report: null, filter: "all", selected: null };
  const statusNames = { pass: "通过", warn: "警告", fail: "不通过" };
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
  const toast = (message) => { const el = $("#toast"); el.textContent = message; el.hidden = false; clearTimeout(toast.timer); toast.timer = setTimeout(() => { el.hidden = true; }, 3600); };

  async function request(path, options = {}) {
    const response = await fetch(path, options);
    if (!response.ok) {
      let message = `HTTP ${response.status}`;
      try { message = (await response.json()).error || message; } catch (_) { /* 非 JSON 错误 */ }
      throw new Error(message);
    }
    return response;
  }

  async function detectBackend() {
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 2500);
      const response = await request("/api/health", { signal: controller.signal });
      clearTimeout(timer);
      state.health = await response.json();
      state.backend = true;
      const live = state.health.key_configured;
      setMode(live ? "live" : "local", live ? "OpenCSG 实时模型可用" : "本地规则引擎");
      $("#modelLabel").textContent = live ? `${state.health.vlm_model} · ${state.health.text_model}` : "服务端未配置 Key · 不会调用模型";
      $("#budgetValue").textContent = `¥${Number(state.health.max_batch_cost_cny).toFixed(2)}`;
      const samples = await (await request("/api/samples")).json();
      state.samples = samples.samples;
    } catch (_) {
      state.backend = false;
      $("#staticBanner").hidden = false;
      setMode("local", "浏览器本地规则模式");
      $("#modelLabel").textContent = "静态演示 · 无网络模型调用";
      if (!window.MINGBIAO_DEMO) {
        try { window.MINGBIAO_DEMO = await (await fetch("demo_report.json")).json(); } catch (_) { /* 用户仍可上传 */ }
      }
    }
  }

  function setMode(kind, text) {
    const badge = $("#modeBadge");
    badge.className = `mode-badge ${kind}`;
    badge.querySelector("span").textContent = text;
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
      reader.onerror = () => reject(new Error("无法读取本地文件"));
      reader.readAsDataURL(file);
    });
  }

  async function addFiles(files) {
    const accepted = [...files].filter((file) => ["image/png", "image/jpeg"].includes(file.type));
    if (accepted.length !== files.length) toast("已跳过非 PNG/JPEG 文件");
    if (state.items.length + accepted.length > 30) { toast("单批最多 30 张图片"); return; }
    for (const file of accepted) {
      if (file.size > 8 * 1024 * 1024) { toast(`${file.name} 超过 8MB，已跳过`); continue; }
      try {
        const data = await fileToBase64(file);
        state.items.push({ name: file.name, media_type: file.type, data_base64: data, url: URL.createObjectURL(file), kind: "upload" });
        if (!state.backend && window.ClientInspector) {
          const binary = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
          const local = window.ClientInspector.inspectImage(binary);
          toast(`${file.name}：浏览器实时检出 ${local.metadata_label_count} 份隐式标识`);
        }
      } catch (error) { toast(error.message); }
    }
    updateSelection();
  }

  function updateSelection() {
    $("#selectionInfo").textContent = state.items.length ? `已选择 ${state.items.length} 张素材` : "尚未选择素材";
    $("#inspectBtn").disabled = !state.items.length;
  }

  async function loadSamples() {
    if (state.backend) {
      state.items = state.samples.map((sample) => ({ ...sample, name: sample.filename, media_type: sample.filename.endsWith(".jpg") ? "image/jpeg" : "image/png", sample_id: String(sample.id), kind: "sample" }));
      updateSelection();
      await runInspection();
    } else {
      if (!window.MINGBIAO_DEMO) { toast("静态快照尚未生成，仍可拖入图片进行本地检查"); return; }
      state.report = window.MINGBIAO_DEMO;
      state.items = state.report.images.map((image) => ({ name: image.file_name, sample_id: image.sample_id, media_type: image.media_type, kind: "demo" }));
      state.report.images.forEach((image) => { image._preview = null; });
      updateSelection();
      renderReport();
      toast("已载入真实离线流水线生成的 12 样例快照");
    }
  }

  async function runInspection() {
    if (!state.items.length) return;
    const button = $("#inspectBtn");
    button.disabled = true; button.textContent = "正在执行确定性体检…";
    try {
      if (state.backend) {
        const payload = {
          sample_ids: state.items.filter((item) => item.sample_id).map((item) => item.sample_id),
          images: state.items.filter((item) => !item.sample_id).map((item) => ({ name: item.name, media_type: item.media_type, data_base64: item.data_base64 })),
          role: $("#roleSelect").value, use_vlm: $("#vlmToggle").checked, use_llm_advice: $("#adviceToggle").checked,
        };
        const response = await request("/api/inspect", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        state.report = await response.json();
      } else {
        const uploads = state.items.filter((item) => item.data_base64);
        state.report = uploads.length ? await buildBrowserReport(uploads) : window.MINGBIAO_DEMO;
      }
      const byName = new Map(state.items.map((item) => [item.name, item]));
      state.report.images.forEach((image) => { image._preview = byName.get(image.file_name)?.url || null; });
      setMode(state.report.analysis_mode === "live_opencsg" ? "live" : "local", state.report.analysis_mode === "live_opencsg" ? "OpenCSG 实时模型" : state.backend ? "本地规则引擎" : "浏览器本地规则模式");
      renderReport();
    } catch (error) { toast(`体检失败：${error.message}`); }
    finally { button.disabled = false; button.innerHTML = "开始合规体检 <b>→</b>"; }
  }

  function browserFieldsIssues(fields, role) {
    const issues = [];
    const keys = ["Label", "ContentProducer", "ProduceID", "ReservedCode1", "ContentPropagator", "PropagateID", "ReservedCode2"];
    keys.forEach((key) => { if (typeof fields[key] !== "string") issues.push({ rule_id: "GB-E-field-type", standard_ref: "GB 45438—2025 附录 E", severity: "error", title: `${key} 必须为字符串`, detail: "浏览器本地字段校验" }); });
    if (!["1", "2", "3"].includes(fields.Label)) issues.push({ rule_id: "GB-E-label-value", standard_ref: "GB 45438—2025 附录 E", severity: "error", title: "Label 取值无效", detail: "仅允许字符串 1、2、3" });
    ["ContentProducer", "ProduceID", "ContentPropagator", "PropagateID"].forEach((key) => { if (fields[key] === "") issues.push({ rule_id: "GB-E-required", standard_ref: "GB 45438—2025 附录 E", severity: "error", title: `${key} 不能为空`, detail: "制作与传播必填要素" }); });
    if (role === "producer" && (fields.ContentProducer !== fields.ContentPropagator || fields.ProduceID !== fields.PropagateID)) issues.push({ rule_id: "GB-E-role-consistency", standard_ref: "GB 45438—2025 附录 E 注1", severity: "error", title: "制作方首次写入角色不一致", detail: "传播方要素应与制作方一致" });
    return issues;
  }

  async function buildBrowserReport(items) {
    const started = performance.now();
    const results = [];
    for (const item of items) {
      const binary = Uint8Array.from(atob(item.data_base64), (c) => c.charCodeAt(0));
      const scanned = window.ClientInspector.inspectImage(binary);
      const issues = [...(scanned.issues || [])];
      if (!scanned.metadata_label_count) issues.push({ rule_id: "GB-6.1-missing", standard_ref: "GB 45438—2025 §6.1", severity: "error", title: "缺少文件元数据隐式标识", detail: "浏览器本地实时扫描未发现 AIGC 标识" });
      if (scanned.metadata_label_count > 1) issues.push({ rule_id: "GB-6.1c-duplicate", standard_ref: "GB 45438—2025 §6.1(c)", severity: "error", title: "文件元数据隐式标识重复", detail: `共 ${scanned.metadata_label_count} 份，应仅保留 1 份` });
      scanned.metadata_labels.forEach((entry) => issues.push(...browserFieldsIssues(entry.fields || entry.label_fields || {}, $("#roleSelect").value)));
      issues.push({ rule_id: "GB-5.2-visual-review", standard_ref: "GB 45438—2025 §5.2", severity: "warning", title: "显式提示需人工复核", detail: "静态浏览器模式未调用视觉模型，不硬判字高或位置" });
      let sha256 = "当前浏览器不支持 Web Crypto";
      if (crypto.subtle) { const digest = await crypto.subtle.digest("SHA-256", binary); sha256 = [...new Uint8Array(digest)].map((v) => v.toString(16).padStart(2, "0")).join(""); }
      results.push({
        file_name: item.name, sha256, media_type: item.media_type, width: scanned.width, height: scanned.height,
        shortest_side: Math.min(scanned.width, scanned.height), min_required_font_px: Math.min(scanned.width, scanned.height) * .05,
        metadata_label_count: scanned.metadata_label_count, metadata_labels: scanned.metadata_labels, metadata_carriers: scanned.carriers,
        visual_check: { visual_label_present: null, bbox: null, font_height_ratio: null, source: "browser_local" }, issues,
        overall_status: issues.some((i) => i.severity === "error") ? "fail" : "warn", suggested_text_label: "人工智能生成内容",
        remediation_advice: { steps: ["补写一份附录 E 隐式标识", "人工确认边/角显式提示文字高度至少为最短边 5%"], release_statement: "本素材包含人工智能生成或合成内容，发布前请核对显式与隐式标识。" },
        advice_source: "browser_local", analysis_mode: "local_rules", model_calls: [], elapsed_ms: 0, _preview: item.url,
      });
    }
    const failed = results.filter((r) => r.overall_status === "fail").length;
    const passed = results.filter((r) => r.overall_status === "pass").length;
    return { product: "明标 Studio", generated_at: new Date().toISOString(), analysis_mode: "local_rules", ruleset_version: "浏览器本地规则/v1", rule_notes: "元数据实时本地扫描；无 VLM 时显式提示仅提示人工复核。", images: results, model_call_log: [], summary: { total: results.length, fail: failed, pass: passed, warn: results.length - failed - passed, pass_rate: results.length ? passed / results.length : 0, metadata_missing_or_abnormal: results.filter((r) => r.metadata_label_count !== 1).length, visual_noncompliant: results.length, duplicate_metadata: results.filter((r) => r.metadata_label_count > 1).length, total_tokens: 0, cost_cny: 0, average_elapsed_ms: (performance.now() - started) / Math.max(1, results.length) } };
  }

  function renderReport() {
    const report = state.report;
    if (!report) return;
    const s = report.summary;
    $("#kpiPass").textContent = `${Math.round((s.pass_rate || 0) * 100)}%`;
    $("#kpiPassSub").textContent = `${s.pass || 0} 通过 · ${s.warn || 0} 警告 · ${s.fail || 0} 不通过`;
    $("#kpiMetadata").textContent = s.metadata_missing_or_abnormal ?? 0;
    $("#kpiVisual").textContent = s.visual_noncompliant ?? 0;
    $("#kpiDuplicate").textContent = s.duplicate_metadata ?? 0;
    $("#kpiCost").textContent = `¥${Number(s.cost_cny || 0).toFixed(4)}`;
    $("#kpiTokens").textContent = `${Number(s.total_tokens || 0).toLocaleString()} Token`;
    $("#kpiTime").textContent = `${Number(s.average_elapsed_ms || 0).toFixed(1)} ms`;
    $("#emptyState").hidden = true;
    $$("[data-export]").forEach((button) => { button.disabled = false; });
    renderCards();
  }

  function renderCards() {
    const grid = $("#resultGrid"); grid.innerHTML = "";
    const images = (state.report?.images || []).filter((image) => state.filter === "all" || image.overall_status === state.filter);
    $("#resultCount").textContent = `${images.length} / ${state.report?.images.length || 0} 张素材`;
    images.forEach((image) => {
      const index = state.report.images.indexOf(image);
      const card = document.createElement("article"); card.className = "result-card"; card.tabIndex = 0;
      card.innerHTML = `<div class="preview"><canvas width="600" height="360"></canvas><span class="status-badge ${esc(image.overall_status)}">${esc(statusNames[image.overall_status] || image.overall_status)}</span></div><div class="card-body"><div class="file-name" title="${esc(image.file_name)}">${esc(image.file_name)}</div><div class="card-meta"><span class="mini-tag">隐式 ${esc(image.metadata_label_count)} 份</span><span class="mini-tag">${esc(image.analysis_mode === "live_opencsg" ? "OpenCSG" : image.visual_check?.source === "offline_fixture" ? "离线几何夹具" : "本地规则")}</span><span class="mini-tag">${esc(image.width)}×${esc(image.height)}</span></div><ul class="issue-list">${image.issues.slice(0, 3).map((i) => `<li>${esc(i.title)}</li>`).join("") || "<li>未发现规则问题</li>"}</ul></div>`;
      card.addEventListener("click", () => openDrawer(index));
      card.addEventListener("keydown", (event) => { if (event.key === "Enter") openDrawer(index); });
      grid.appendChild(card); drawPreview(card.querySelector("canvas"), image);
    });
  }

  function drawPreview(canvas, image) {
    const ctx = canvas.getContext("2d");
    const paint = (img) => {
      ctx.fillStyle = "#e9eef1"; ctx.fillRect(0, 0, canvas.width, canvas.height);
      let scale = 1, ox = 0, oy = 0;
      if (img) {
        scale = Math.min(canvas.width / img.width, canvas.height / img.height);
        ox = (canvas.width - img.width * scale) / 2; oy = (canvas.height - img.height * scale) / 2;
        ctx.imageSmoothingQuality = "high"; ctx.drawImage(img, ox, oy, img.width * scale, img.height * scale);
      } else {
        scale = Math.min(canvas.width / image.width, canvas.height / image.height);
        ox = (canvas.width - image.width * scale) / 2; oy = (canvas.height - image.height * scale) / 2;
        const gradient = ctx.createLinearGradient(0, 0, canvas.width, canvas.height); gradient.addColorStop(0, "#e8f2ee"); gradient.addColorStop(1, "#d7e2e8"); ctx.fillStyle = gradient; ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = "#70837f"; ctx.font = "22px Microsoft YaHei"; ctx.textAlign = "center"; ctx.fillText("静态样例 · 报告快照", canvas.width / 2, canvas.height / 2);
      }
      const bbox = image.visual_check?.bbox;
      if (bbox) {
        const x = ox + bbox[0] * scale, y = oy + bbox[1] * scale, w = (bbox[2] - bbox[0]) * scale, h = (bbox[3] - bbox[1]) * scale;
        const ratio = image.visual_check.font_height_ratio;
        ctx.strokeStyle = ratio >= .05 && image.visual_check.is_at_edge ? "#20bd8b" : "#ef5d5d"; ctx.lineWidth = 4; ctx.strokeRect(x, y, w, h);
        const label = `${(ratio * 100).toFixed(1)}% ${ratio >= .05 ? "(≥5%)" : "(<5%)"}`;
        ctx.font = "bold 18px Microsoft YaHei"; const tw = ctx.measureText(label).width + 16; ctx.fillStyle = "rgba(19,31,47,.88)"; ctx.fillRect(x, Math.max(0, y - 28), tw, 26); ctx.fillStyle = "#fff"; ctx.textAlign = "left"; ctx.fillText(label, x + 8, Math.max(18, y - 9));
      } else { ctx.fillStyle = "rgba(20,34,52,.75)"; ctx.fillRect(0, canvas.height - 34, canvas.width, 34); ctx.fillStyle = "#fff"; ctx.font = "16px Microsoft YaHei"; ctx.textAlign = "center"; ctx.fillText("未获得显式提示框 · 需人工复核", canvas.width / 2, canvas.height - 11); }
    };
    if (image._preview) { const img = new Image(); img.onload = () => paint(img); img.onerror = () => paint(null); img.src = image._preview; } else paint(null);
  }

  function openDrawer(index) {
    const image = state.report.images[index]; state.selected = index;
    $("#drawerTitle").textContent = image.file_name;
    const fields = image.metadata_labels.map((label) => `<h4>${esc(label.location)}</h4><table class="detail-table">${Object.entries(label.fields || {}).map(([key, value]) => `<tr><th>${esc(key)}</th><td>${esc(value)}</td></tr>`).join("")}</table>`).join("") || "<p>未解析到附录 E 字段。</p>";
    const carriers = image.metadata_carriers.map((carrier) => `<tr><th>${esc(carrier.location)}</th><td>${esc(carrier.profile)}<br>${esc(carrier.parse_error || carrier.raw_preview || "")}</td></tr>`).join("");
    const issues = image.issues.map((i) => `<div class="issue-detail ${esc(i.severity)}"><strong>${esc(i.title)}</strong><div class="rule-ref">${esc(i.rule_id)} · ${esc(i.standard_ref)}</div><p>${esc(i.detail)}</p></div>`).join("") || "<p>未发现规则问题。</p>";
    const advice = image.remediation_advice || {};
    const steps = Array.isArray(advice.steps) ? `<ol>${advice.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>` : `<p>${esc(advice)}</p>`;
    const calls = image.model_calls.map((c) => `<tr><th>${esc(c.model)}</th><td>${esc(c.request_id)}<br>${c.prompt_tokens} + ${c.completion_tokens} Token · ¥${c.cost_cny}<br>${c.latency_ms} ms · ${esc(c.endpoint_host)}</td></tr>`).join("");
    const visual = image.visual_check || {};
    $("#drawerContent").innerHTML = `<section class="detail-section"><h3>判定摘要</h3><p><span class="mini-tag">${esc(statusNames[image.overall_status])}</span> <span class="mini-tag">${esc(image.analysis_mode)}</span></p><table class="detail-table"><tr><th>SHA-256</th><td>${esc(image.sha256)}</td></tr><tr><th>真实像素</th><td>${image.width}×${image.height}，最短边 ${image.shortest_side}px</td></tr><tr><th>最低字高</th><td>${image.min_required_font_px}px</td></tr><tr><th>坐标制式 / 字高</th><td>${esc(visual.coordinate_system || "未获得")} / ${visual.font_height_px == null ? "不硬判" : `${visual.font_height_px}px (${(visual.font_height_ratio * 100).toFixed(3)}%)`}</td></tr></table></section><section class="detail-section"><h3>附录 E 七字段</h3>${fields}</section><section class="detail-section"><h3>全部隐式标识载体</h3><table class="detail-table">${carriers || "<tr><td>无</td></tr>"}</table></section><section class="detail-section"><h3>完整问题与条款</h3>${issues}</section><section class="detail-section"><h3>整改建议 · ${esc(image.advice_source)}</h3><div class="advice-box">${steps}<strong>发布声明</strong><p id="releaseStatement">${esc(advice.release_statement || "")}</p></div><button class="copy-button" data-copy="${esc(image.suggested_text_label)}">复制标准显式提示</button><button class="copy-button" data-copy="${esc(advice.release_statement || "")}">复制发布声明</button></section><section class="detail-section"><h3>脱敏模型调用</h3><table class="detail-table">${calls || "<tr><td>无模型调用；本地结果未伪装为实时模型。</td></tr>"}</table></section>${state.backend ? `<section class="detail-section"><h3>生成补标副本</h3><p>仅在您显式操作时写入；不会提供删除或清除标识功能。重复项仅在合并开启时合并为一份。</p><div class="remediate-form"><label>ContentProducer<input id="producerInput" placeholder="填你的平台/主体编码" value="DEMO-PRODUCER"></label><label>ProduceID<input id="produceIdInput" value="${crypto.randomUUID ? crypto.randomUUID() : String(Date.now())}"></label><button id="remediateBtn" class="button primary">生成并下载补标副本</button><div id="verification" class="verification"></div></div></section>` : ""}`;
    $("#detailDrawer").hidden = false; $("#drawerBackdrop").hidden = false;
    $$(".copy-button").forEach((button) => button.addEventListener("click", async () => { try { await navigator.clipboard.writeText(button.dataset.copy); toast("已复制"); } catch (_) { toast("浏览器未允许剪贴板访问，请手动复制"); } }));
    if ($("#remediateBtn")) $("#remediateBtn").addEventListener("click", () => remediate(image));
  }

  async function remediate(image) {
    const item = state.items.find((entry) => entry.name === image.file_name);
    try {
      let data = item?.data_base64;
      if (!data && item?.url) { const blob = await (await request(item.url)).blob(); data = await fileToBase64(blob); }
      if (!data) throw new Error("无法读取原图");
      const response = await request("/api/remediate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: image.file_name, media_type: image.media_type, data_base64: data, producer: $("#producerInput").value, produce_id: $("#produceIdInput").value, label: "1", merge_duplicate: true }) });
      const result = await response.json();
      downloadBase64(result.data_base64, result.media_type, result.name);
      $("#verification").textContent = `回读成功：${result.verification.message}`;
    } catch (error) { toast(`补标失败：${error.message}`); }
  }

  function closeDrawer() { $("#detailDrawer").hidden = true; $("#drawerBackdrop").hidden = true; }
  function downloadBase64(data, type, name) { const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0)); downloadBlob(new Blob([bytes], { type }), name); }
  function downloadBlob(blob, name) { const url = URL.createObjectURL(blob); const link = document.createElement("a"); link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
  const safeCsv = (value) => { let text = typeof value === "object" ? JSON.stringify(value) : String(value ?? ""); if (/^[=+\-@]/.test(text)) text = "'" + text; return `"${text.replace(/"/g, '""')}"`; };

  async function exportReport(format) {
    if (!state.report) return;
    try {
      if (state.backend) {
        const response = await request("/api/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ report: state.report, format }) });
        downloadBlob(await response.blob(), `mingbiao-report.${format}`);
      } else {
        let content, type;
        if (format === "json") { content = JSON.stringify(state.report, null, 2); type = "application/json"; }
        else if (format === "csv") { content = "\ufeff" + ["文件名,状态,隐式标识份数,分析模式,SHA-256", ...state.report.images.map((i) => [i.file_name, i.overall_status, i.metadata_label_count, i.analysis_mode, i.sha256].map(safeCsv).join(","))].join("\r\n"); type = "text/csv"; }
        else { content = `<!doctype html><meta charset="utf-8"><title>明标 Studio 报告</title><style>body{font-family:sans-serif;max-width:960px;margin:30px auto}pre{white-space:pre-wrap}</style><h1>明标 Studio 本地报告</h1><pre>${esc(JSON.stringify(state.report, null, 2))}</pre>`; type = "text/html"; }
        downloadBlob(new Blob([content], { type: `${type};charset=utf-8` }), `mingbiao-report.${format}`);
      }
    } catch (error) { toast(`导出失败：${error.message}`); }
  }

  $("#uploadBtn").addEventListener("click", () => $("#fileInput").click());
  $("#fileInput").addEventListener("change", (event) => addFiles(event.target.files));
  $("#dropZone").addEventListener("dragover", (event) => { event.preventDefault(); event.currentTarget.classList.add("dragging"); });
  $("#dropZone").addEventListener("dragleave", (event) => event.currentTarget.classList.remove("dragging"));
  $("#dropZone").addEventListener("drop", (event) => { event.preventDefault(); event.currentTarget.classList.remove("dragging"); addFiles(event.dataTransfer.files); });
  $("#dropZone").addEventListener("keydown", (event) => { if (event.key === "Enter") $("#fileInput").click(); });
  $("#loadSamplesBtn").addEventListener("click", loadSamples); $("#emptySampleBtn").addEventListener("click", loadSamples);
  $("#inspectBtn").addEventListener("click", runInspection);
  $$("[data-filter]").forEach((button) => button.addEventListener("click", () => { state.filter = button.dataset.filter; $$("[data-filter]").forEach((b) => b.classList.toggle("active", b === button)); renderCards(); }));
  $$("[data-export]").forEach((button) => button.addEventListener("click", () => exportReport(button.dataset.export)));
  $("#closeDrawer").addEventListener("click", closeDrawer); $("#drawerBackdrop").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeDrawer(); });
  $("#settingsBtn").addEventListener("click", () => { $("#vlmModelText").value = state.health?.vlm_model || "qwen3.7-plus（静态模式未连接）"; $("#textModelText").value = state.health?.text_model || "deepseek-v4.1-flash-1214（静态模式未连接）"; $("#settingsDialog").showModal(); });
  detectBackend().then(() => { if (location.hash === "#demo") loadSamples(); });
})();
