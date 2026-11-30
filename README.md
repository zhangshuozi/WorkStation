# WorkStation
A WorkStation for codefun

## 上传演示

[逐步查看 GitHub 源码推送和 OJ 题包发布](examples/upload-demo/使用说明.md)，可对照每一步的输入文件、模拟接收结果与回执。要在本机查看示例仓库，下载[完整演示 ZIP](examples/upload-demo/完整本地演示.zip)。

## 截图出题

此仓库提供 Codex 插件「截图出题」的源码、安装清单及回归测试。插件调用已部署的出题工作台生成制作要求、运行标程并校验题包。需要包含 `server/workflows.py`、`server/validator.py` 和转录排版规范的工作台版本，以及其 Python 环境。多语言校验还需要 Python、JDK、GCC/G++ 和 Node.js。

### 安装

在此仓库根目录运行：

```sh
codex plugin marketplace add .
codex plugin add screenshot-problems@problem-studio-local
```

默认工作台路径为用户桌面的 `problem-studio-main`。其他部署请将 `PROBLEM_STUDIO_ROOT` 设为工作台仓库路径；外部模板库可由 `PROBLEM_MATERIALS_ROOT` 指定。

### 使用

在新的 Codex 对话附上图片或目录，输入「用截图出题，华为 OD，按历史标准生成完整题包」。每组产出工作台格式的 ZIP 和本地校验报告。支持 Codex 直接读图，也可通过环境变量 `OPENAI_API_KEY` 或本机隐藏输入启用 OpenAI 视觉草稿。详见[使用流程](plugins/screenshot-problems/skills/make-paper/SKILL.md)和[公司规则](plugins/screenshot-problems/skills/make-paper/references/profiles.md)。

### 测试

使用工作台的 Python 环境，在本仓库根目录执行 `python -m unittest discover -s tests -v`。
