# 明标 Studio

面向中小电商、MCN 与内容团队的 AI 图片发布合规体检工作台。后端运行时只使用 Python 标准库；前端无框架、无 CDN；样本图片、静态报告与 9 页 PDF 均随项目本地交付。

## 一键启动

```bash
python server.py
```

打开 `http://127.0.0.1:8765`。默认是 **本地规则引擎**，不会访问公网。点击“载入 12 个典型样例”即可演示。

如需 OpenCSG 实时模式，先在启动服务的终端环境中配置密钥，再启动服务并在页面显式打开对应开关：

```bash
# Windows PowerShell 示例：仅在当前进程环境设置，勿写入仓库
$env:OPENCSG_API_KEY="你的密钥"
python server.py
```

可选环境变量：`OPENCSG_VLM_MODEL`（默认 `qwen3.7-plus`）、`OPENCSG_TEXT_MODEL`（默认 `deepseek-v4.1-flash-1214`）、`OPENCSG_TIMEOUT_S`（默认 25）、`MAX_BATCH_COST_CNY`（默认 5.0）。网页不接收或持久保存 Key。

也可部署 `web/` 为静态网站：健康检查失败后进入静态演示模式，读取 `demo_report.json` / `demo_report.js`；用户新拖入的 PNG/JPEG 会由 `client_inspector.js` 真正扫描，而非回放预置答案。直接双击 HTML 时通过 `demo_report.js` 展示样例。

## 已实现的检查边界

- PNG：IHDR、CRC32、iTXt XMP（含 zlib）、tEXt AIGC；JPEG：APP1 XMP、COM、EXIF UserComment（II/MM）；WebP：XMP chunk。
- 附录 E 七字段、Label 1/2/3、角色一致性、非 ASCII 兼容警告、同文件多载体重复检查。
- 显式提示文案要素、真实像素字高与边/角位置；最短边 5% 使用 `>= 0.05 - 1e-9` 边界。边/角操作化为文字框中心进入任一 25% 边界带，这不是标准原文中的数值阈值。
- 只有显式点击“生成补标副本”才写入 PNG/JPEG；保留其他元数据与 JPEG SOS 后字节，只有开启重复合并才合并 AIGC 载体。没有去水印、去标识、清元数据功能。
- CSV（UTF-8 BOM、公式注入防护）、独立 HTML（输出转义）、JSON 台账；记录 SHA-256、条款、Token、成本、耗时和脱敏请求 ID。

## OpenCSG 接入与成本

网关：`https://opencsg.com/aigateway/v1/chat/completions`，仅实时开关开启且服务端已配置 Key 时调用。429/5xx 最多重试 2 次；401 不重试；预算阈值触发后停止后续模型请求并明确标记本地降级。离线报告始终是 `analysis_mode=local_rules`，`model_calls=[]`。

| 模型 | 输入 | 输出 |
| --- | ---: | ---: |
| qwen3.7-plus | ¥4.4 / 百万 Token | ¥17.6 / 百万 Token |
| deepseek-v4.1-flash-1214 | ¥1.1 / 百万 Token | ¥4.4 / 百万 Token |

估算示例：每图 VLM 输入 1200、输出 200 Token，则单图 `1200×4.4/1e6 + 200×17.6/1e6 = ¥0.0088`，100 张为 ¥0.88。若每 5 张合并一次整改请求，每组输入 1500、输出 600 Token，20 组为 ¥0.0858，100 张合计 **¥0.9658**；20 元约可处理 2070 张（约 2000 张量级）。若每图单独整改（输入 500、输出 250 Token），100 张合计 ¥1.045，20 元约 1913 张。这些只是假设测算，实际以响应 `usage` 精确计费，图片 Token 随分辨率和网关算法变化。

`tools/refresh_models.py` 是用户显式核对模型目录时才运行的联网脚本；开发和测试不会运行它。

## 验证

```bash
python samples/generate_samples.py
python -m unittest discover -s tests -v
python tools/build_static_snapshot.py
python tools/build_deck.py
```

测试使用内存二进制夹具与 mock transport，全程不访问公网。`tests/fixtures/expected_results.json` 是独立测试答案及样例视觉框夹具，不在公开样本元数据或前端静态目录中；静态快照会明确标记 `offline_fixture`，不将其冒充 VLM。

## 已知边界

- 本地规则模式不做 OCR；没有 VLM 可用框时，显式提示只给出“需人工复核”，不硬判字高失败。12 个样例的离线视觉框仅用于演示确定性几何计算。
- 浏览器同步解析器聚焦 PNG/JPEG 的 tEXt、iTXt XMP、APP1 XMP 与 COM；完整 EXIF/WebP/CRC/zlib 覆盖由 Python 后端负责。压缩 iTXt 在不支持同步解压的浏览器中会给出警告，建议用后端复核。
- 字高按检测文字框高度核算，不等于字体设计字身；复杂排版、旋转文字和多框文字需人工复核。
- 本工具不替代法律意见，不验证目标平台全部社区规范；当前不处理视频，后续可通过抽帧扩展。
- 补标支持 PNG/JPEG；WebP 当前只读。原始图片只在实时功能显式开启时发送给 OpenCSG，请勿上传未经授权的个人或商业敏感素材。

## 许可与生成式 AI 披露

代码与原创几何样本见 `LICENSE` 和 `THIRD_PARTY_NOTICES.md`。生成式 AI 用于代码草稿、12 张演示海报的程序化素材生成辅助、VLM 显式提示定位与整改文案；所有合规数值判定由本地确定性代码完成，模型不得推翻规则结论。
