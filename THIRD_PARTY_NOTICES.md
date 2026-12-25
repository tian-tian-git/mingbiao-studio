# 第三方代码与素材说明

- 后端运行时使用 Python 标准库（PSF License），无 pip 运行依赖。
- 前端 HTML/CSS/JavaScript 为本项目代码，不使用第三方前端框架、CDN、图标库或外部素材。
- `samples/generate_samples.py` 仅开发期使用 Pillow（MIT-CMU/HPND 历史许可）绘制原创几何商品插画与渐变海报；交付的是生成后的本地图片，运行时不依赖 Pillow。未复制第三方商品照片、商标或摄影作品。
- `tools/build_deck.py` 仅开发期使用 ReportLab（BSD License）生成 PDF，环境支持时使用 python-pptx（MIT License）生成可编辑演示稿；pypdf（BSD License）仅用于 PDF 自检。
- 中文渲染调用操作系统已有 Microsoft YaHei / SimHei 字体，字体文件不复制、不随项目再分发；PDF 仅按工具能力嵌入所需字体子集。其他平台可替换为有相应再分发许可的 CJK 字体。
- OpenCSG 模型仅通过用户显式实时模式调用，其服务与模型适用各自平台条款；本仓库不包含模型权重、密钥或平台专有素材。
