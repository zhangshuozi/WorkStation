# CodeFunWorkStation

CodeFun 的截图出题、OJ 发布与 OD 小红书素材插件。

[版本记录](CHANGELOG.md)

## 上传演示

[逐步查看 GitHub 源码推送和 OJ 题包发布](examples/upload-demo/使用说明.md)，可对照每一步的输入文件、模拟接收结果与回执。要在本机查看示例仓库，下载[完整演示 ZIP](examples/upload-demo/完整本地演示.zip)。

## 截图出题

校验器、转录规则和题包模板随 CodeFunWorkStation 安装。在 Python 3.10 或更高版本运行，多语言实测需要 GCC/G++、JDK 和 Node.js。视觉 API 草稿和 OJ 上传需安装 `requests`，可执行 `python -m pip install requests`。

### 安装

Codex 在此仓库根目录运行：

```sh
codex plugin marketplace add .
codex plugin add codefun-workstation@codefun-workstation-local
```

Antigravity 可从 GitHub 安装同一份出题技能。

```sh
agy plugin install https://github.com/zhangshuozi/WorkStation
agy plugin list
```

Windows 上若直接安装返回 `Access is denied`，可从新拉取的干净仓库导出受 Git 管理的文件，再交给 Antigravity 安装。以下 PowerShell 命令在仓库根目录运行。

```powershell
$stage = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
git archive --format=zip --output="$stage.zip" HEAD
Expand-Archive -LiteralPath "$stage.zip" -DestinationPath $stage
agy plugin validate --strict $stage
agy plugin install $stage
agy plugin list
```

两个客户端共用仓库内的 `plugins/screenshot-problems/skills/make-paper`。本地校验可离线运行；生产只读回查通过 OJ MCP，需要可访问的 `OJ_MCP_URL` 和运行进程中的 `CF_API_KEY`。

### 使用

在新的客户端对话选择 CodeFunWorkStation，附上图片或目录，输入「用 CodeFunWorkStation 按华为 OD 历史标准生成完整题包」。每组产出工作台格式的 ZIP 和本地校验报告。支持客户端直接读图，也可通过环境变量 `OPENAI_API_KEY` 或本机隐藏输入启用 OpenAI 视觉草稿。详见[使用流程](plugins/screenshot-problems/skills/make-paper/SKILL.md)和[公司规则](plugins/screenshot-problems/skills/make-paper/references/profiles.md)。

### 审核与回溯

每题保留自己的目录。技能会在转录锁稿后、首次打包前停下来供审核。每次停下时给出题目目录、当前阶段、检查点和继续指令。可在同一目录修改后继续，或从某个检查点恢复到新目录。

从 `plugins/screenshot-problems/skills/make-paper` 运行以下命令。命令中的目录和检查点编号用实际值替换。

| 操作 | 命令 |
|---|---|
| 查看过程日志及检查点编号 | `python scripts/paper.py history --job 题目目录` |
| 修改前保存当前文件 | `python scripts/paper.py checkpoint --job 题目目录 --note "修改前"` |
| 解锁原稿以修正转录 | `python scripts/paper.py reopen --job 题目目录` |
| 从历史版本恢复到新目录 | `python scripts/paper.py restore --job 题目目录 --checkpoint 检查点编号 --out 新题目目录` |
| 重新锁定修正后的转录 | `python scripts/paper.py lock --job 题目目录` |
| 实测校验并重新出包 | `python scripts/paper.py finish --job 题目目录` |

`过程日志.jsonl` 记录各阶段的检查点、成败和上传进度。检查点保留该时点的原图、规则、题目文件和可用校验产物。解锁前自动备份，随后作废当前校验结果和 ZIP。恢复到新目录后，检查锁稿状态，再重新校验出包。已有上传回执的题请保留原目录，以便核对或续传。

### 发布与回读

获得实际上传授权后运行 `python scripts/publish.py --job 题目目录`。用 `CF_API_KEY` 或 `--ask-key` 提供 OJ 密钥。网关使用 `OJ_MCP_URL`，默认走本机 `http://127.0.0.1:8787/mcp`。可用 `--pid` 指定新题题号，省略时查找空闲题号。用户授权更新指定链接时，使用 `--target-url https://codefun2000.com/p/P题号`。选择题集合无法自动唯一确定时传 `--bank`。

编程题发布后回读题面、官方题解及全部测试文件，逐一核对名称和内容。选择卷按配置中的题序和分值核对每道小题的 QID、题型、题干、选项、答案和解析。公开后回查 PID 的 `hidden` 字段和公开题号清单。

上传默认隐藏暂存，省略阶段参数等同于 `--stage-only`。指定华为场次时加 `--chapter "完整章节名"`，用 MCP 归入并回查目标题库章节。重试沿用原任务的 `上传回执.json`。收到定时发布指令后登记对应题型的发布计划并在到点后核对公开状态。收到立即公开指令后，在同一任务运行 `--release`。其余任务保留隐藏状态，等待发布指令。已有公开题按原 PID 维护指定字段。

用户指定只更新已有整题时，使用 `--existing-only` 配合目标链接或 PID。目标题号查不到会停在预检，重试沿用原回执中的限制。仅改一个字段时直接通过对应 MCP 工具更新该字段并回读。

### 上传后复核和 OD 小红书素材

隐藏暂存后可查看 `OJ回读题面.md`。公开验证完成后生成 `上传后核对.md`。Codex 会继续对照原截图、转录和成稿。任何题型遇到模糊、缺页、转录差异或未处理内容，报告会记录位置、原因、差异及改进方法。需要人核对的条目会标为待确认。详见[复核流程和 JSON 字段](plugins/screenshot-problems/skills/make-paper/SKILL.md)。

说「把 12 月 4 日华为 AI 场出公众号」即可按场次生成标题、简介、Markdown 和可粘贴到微信后台的富文本。支持对话改稿、切换四种主题及登记发布进度。[公众号制稿与交付](plugins/screenshot-problems/skills/make-paper/references/wechat.md)

用户确认 OD 题目后，可说「我要出小红书」或指定要生成的场次。文案和图片编号与 OJ 运维台的场次「生成文案」一致。素材包包括可编辑文案、固定封面、保留网站顶栏和页签的实拍题面图、末题题解预览和来源报告。命令为 `python scripts/xhs.py --job 题目目录 --job 另一题目录 --captures 实拍目录/captures.json --out 新素材目录`。截图需安装 `pillow playwright` 和本机 Edge、Chrome 或 Playwright Chromium。

### 测试

安装 `requests pyyaml pillow playwright`，准备编译器和截图浏览器后，在本仓库根目录执行 `python -m unittest discover -s tests -v`。上传回归测试使用本地模拟 MCP 服务，配图测试启动真实本地浏览器。

从 OJ 运维台迁移功能时，用同一份输入对照运维台的实际产物。文案比较全文，ZIP 比较成员、顺序和文件内容，校验比较通过项、警告和失败原因，发布比较 MCP 请求及回读字段。模拟网关须覆盖真实响应的变体和部分失败。任何有意改变的行为都在测试或说明中写明。只测文件存在、尺寸正确或模拟请求成功，无法证明迁移结果一致。

[OJ 运维台功能迁移与验收手册](plugins/screenshot-problems/skills/make-paper/references/migration-verification.md)含对照矩阵、回溯流程和交付模板。
