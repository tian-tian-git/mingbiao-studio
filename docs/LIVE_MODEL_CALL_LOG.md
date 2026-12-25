# OpenCSG 平台模型接入说明与真实调用脱敏记录（初赛阶段 · 已完成双模型真实联调）

## 1. 接入方式（密钥严格走环境变量，不在仓库暴露）

- 网关 Base URL：`https://opencsg.com/aigateway/v1`（OpenAI 兼容协议）
- 调用端点：`POST /chat/completions`
- 鉴权：请求头 `Authorization: Bearer ${OPENCSG_API_KEY}`（代码从环境变量 `OPENCSG_API_KEY` 读取）
- 产品代码位置：`studio/llm_client.py`（`OpenCSGClient`，默认文本模型 `deepseek-v4.1-flash-1214`，默认多模态视觉模型 `qwen3.7-plus`）、`studio/pipeline.py`（`inspect_image` / `inspect_batch`）、`server.py`（HTTP 接口 `POST /api/inspect`）
- 两条核心平台模型能力：
  1. **图像多模态合规视觉复核**（`qwen3.7-plus`）：识别画面内容、判断是否为 AI 合成风格、检查画面显式文字标识位置与尺寸；
  2. **合规整改建议生成**（`deepseek-v4.1-flash-1214`）：根据本地解析出的 XMP 隐式标识检查结果与视觉复核结果，生成结构化整改步骤与发布声明文案。

## 2. 已完成的真实产品级联调证据（HTTP 200）

### A. 产品批量流水线端到端实测（4 张样本图：PNG/JPEG、有标/缺标样本）
- 调用方式：`studio.pipeline.inspect_batch(images, role="producer", use_vlm=True, use_llm_advice=True)`
- 运行结果模式：**`analysis_mode = "live_opencsg"`**（真实模型在线模式，非本地降级模板）
- 总 Token 消耗：**`prompt_tokens = 6146`，`completion_tokens = 7850`，合计 `13996` tokens**
- 本批次模型调用按刊例价估算总成本：**约 ¥0.1366 元**（4 张图片完整双模型体检，平均每张约 ¥0.0342 元）
- 脱敏原始产品报告 JSON（含逐次 `model_call_log` 的 token 用量与成本字段，无 API Key）：`docs/live_calls/batch_live_opencsg_e2e.json`

### B. 产品 HTTP 服务接口实测（`POST /api/inspect`）
- 测试方式：本地启动产品自带 `server.py`（绑定 127.0.0.1 临时端口，测试完成后已关闭），以 HTTP POST 发送真实体检请求（`sample_ids` 样本调用、`use_vlm=true`、`use_llm_advice=true`）
- 接口返回 HTTP 状态：**200**
- 返回模式：**`live_opencsg`**
- 接口响应 Token 汇总：**{"prompt_tokens": 3206, "completion_tokens": 3935, "total_tokens": 7141}**，成本约 **¥0.0669 元**
- 脱敏接口响应 JSON：`docs/live_calls/http_api_inspect_live.json`

## 3. 成本与运行测算总结

- 实测 4 张图片同时跑“多模态视觉复核（qwen3.7-plus）+ 文本整改建议（deepseek-v4.1-flash-1214）”合计仅消耗约 **¥0.1366 元**。
- 比赛报名与实名福利赠送的免费 Token 券（实名 30 元券 + 报名 20 元券）足以支撑数千次同类离线原型与测试调用，**无需额外充值即可覆盖初赛、复赛开发与演示成本**。
- 后续复赛补充计划：若晋级复赛（1 月 16–17 日线上复赛），将使用复赛赠送的 **500 元 Token 券**扩展测试集至 50 张以上，并补充平台模型调用成功率、P95 延迟与单次成本的完整压测报表（当前产品内置 `BudgetTracker` 硬预算保护，单次批次默认上限 ¥5 自动降级防爆量）。
