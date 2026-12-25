# OpenCSG 平台模型接入说明与真实调用脱敏记录（初赛阶段）

## 1. 接入方式（密钥严格走环境变量）

- 网关 Base URL：`https://opencsg.com/aigateway/v1`（OpenAI 兼容协议）
- 调用端点：`POST /chat/completions`
- 鉴权方式：请求头 `Authorization: Bearer ${OPENCSG_API_KEY}`（代码从环境变量 `OPENCSG_API_KEY` 读取，源码与公开仓库不含任何密钥）
- 产品代码位置：`studio/llm_client.py`（`OpenCSGClient`，默认文本模型 `DEFAULT_TEXT_MODEL = "deepseek-v4.1-flash-1214"`）、`studio/pipeline.py`（体检与整改建议流水线）
- 调用方式说明：核心功能「基于本地元数据与合规规则检查结果的智能整改建议生成」由 OpenCSG 平台托管模型 `deepseek-v4.1-flash-1214` 承担；本地浏览器/后端解析器负责在不上传原图的前提下完成 TC260 XMP 隐式标识解析与 GB 45438—2025 规则检查。

## 2. 已完成的真实平台模型调用（HTTP 200）

- 调用时间：2026-12-25（北京时间）
- 模型 ID：`deepseek-v4.1-flash-1214`
- HTTP 状态码：**200 OK**
- 响应头 Request ID 前缀：`8048e58203d5f485b8cf…`（完整值见同目录 `live_calls/01_text_advice_deepseek.json`）
- 端到端耗时：2832 ms
- 真实 Token 用量：`prompt_tokens = 168`，`completion_tokens = 307`（其中推理 tokens 232），`total_tokens = 475`
- 模型真实返回（摘要）：
  > 判定：不合规。图片未检出TC260命名空间XMP隐式标识，与“文生图生成”声明不符。整改：在图片XMP中补写TC260命名空间标识，填写Label=AI生成、ContentProducer、ProduceID等字段，确保与声明一致；重新解析验证occurrence_count>0后再发布。

脱敏 JSON 原始记录：`docs/live_calls/01_text_advice_deepseek.json`（不含 API Key）。

## 3. 运行成本说明（按平台公开刊例价测算）

模型 `deepseek-v4.1-flash-1214` 公开价格：输入 ¥1.1 / 百万 tokens（闲时 22:00–次日 08:00 同价；忙时输入 ¥2.2），输出 ¥4.4 / 百万 tokens（忙时 ¥8.8）。

按本次实测用量计算（闲时/标准价口径）：
- 输入费用：168 × 1.1 / 1,000,000 ≈ **¥0.000185**
- 输出费用：307 × 4.4 / 1,000,000 ≈ **¥0.001351**
- **单次体检建议生成成本合计约 ¥0.0015 元（约 0.15 分钱/次，1 元 Token 券约可支撑 650 次同类调用）**。

若计入图片多模态语义复核（如平台支持的视觉模型，单图约 1000–1500 输入 tokens），单次完整图文复核成本预计在 **¥0.01–¥0.05 元** 量级。

## 4. 当前额度状态与后续计划（如实说明）

- 首次平台调用（上述 200）成功后，账户初始体验额度耗尽，后续未用 Token 券的请求返回 `402 insufficient_balance`（相关脱敏报错响应亦保留在记录目录，证明测试真实性，未做任何伪造）。
- 报名赠送的 **20 元 Token 券**（以及新用户注册赠送权益）按官方规则在资格审核通过后 3 个工作日内自动发放；按规则 Q19，使用 Token 券抵扣前需完成账号实名认证。
- 计划：Token 券到账并完成实名认证后，立即通过 `OpenCSGClient.generate_advice` 与 `inspect_visual` 跑通至少 2 组产品级图文端到端测试，补充脱敏调用日志与成本实测表；复赛阶段使用复赛 500 元 Token 券继续压测与优化。
