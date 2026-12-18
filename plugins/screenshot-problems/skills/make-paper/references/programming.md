以 task.json 的 params 为准。华为 OD 与校招 AI、非 AI 的编程题默认生成 编程题面_二级.md，从“# 题目内容”开始。二级改写保留规则、数学等价性和业务场景，允许改写句子和重造样例，不换成另一个故事。覆盖已经公开、且不重造测试数据的题面时，样例代码围栏必须与原文逐字节相同，不得重造样例。用户显式指定 level 0 时才生成 编程题面_原题.md，并保留原句、数值和样例。用原题独立推导求解，再与改写逐条比对边界。四级修改仅在任务指定时生成相应级别成稿。

所有成品放 problem/。标题.txt 写“标题：”“难度：”“算法标签：”。华为 OD、校招 AI 和非 AI 编程题默认二级改写题面和标题。即使截图有题名也要重拟发布标题。用户明确指定发布名时照用。其他场景保留已有题名。无题名时按题面拟名。参见[题名规则](title-naming.md)。OD 只写新题名，场次序号决定发布分值。任何公司的题没有题名时，都按 ref/标题命名.md 造一个 4 到 6 个汉字、不超过 8 个汉字的标题，本地标题文件不加题号。华为校招的 --index 填 OJ 卷内位置。AI 选择卷填 1，编程题填 2、3，非 AI 编程题填 1、2、3。截图中的 21、22 等原题号只记入转录记录，不按 PID 或上传顺序编号。题解.md 按 ref/题解模板.md 和对应代码模式的规范撰写，含五种语言的实现与复杂度。华为校招优先使用基础枚举、贪心、搜索、动态规划、图或常用数据结构；需要高级算法时同时说明可用的小规模朴素解。生成规定的一句话.txt、独立造数器 gen.py、data/README.md 及 10 组配对的 .in 和 .out，data/selftest.json 逐条对应发布题面的公开样例。ACM 运行 std.py、std.cpp、Main.java；核心代码题另有 std.js、std.c，将 ref/核心代码模式模板 中的配置、模板、用户壳和脚本按实际函数接口、样例协议适配到 data/，保留编译及执行脚本原字节。

最优化题用小规模穷举对照并构造并列决策及反例；计数题估算最大值并测试语言整数边界。用独立期望运行各语言，再由 finish 复验。报告编译器缺失、超时或分歧，已知错误的题保留为待修订。

## 核心代码题的 v1 数据包

在任务目录运行 `python ref/core_io.py copy-core problem`，同步统一的 compile.sh、execute.sh、config.yaml 和服务端标程。先写好函数版标程，优先 problem/std.py，C++ 可使用 problem/std.cpp。保留 data/user.* 供 IDE 读取。沙箱附加文件只列两份脚本和五份 template.*。C++14 O2 分支必须启用 -O2。修改题目限时、内存或测试点时，保留这七项和五个语言键。

在 problem/gen.py 中从任务的 ref 目录导入共用函数。以函数签名和独立算出的公开样例作为唯一数据源；从 Markdown 抓取的内容不得用来生成或覆盖自测。

```python
from pathlib import Path
import sys

problem = Path(__file__).resolve().parent
sys.path.insert(0, str(problem.parent / "ref"))
from core_io import emit_core_io

emit_core_io(problem / "data", [{"name": "s", "type": "string"}, {"name": "k", "type": "int"}],
             "int", [{"args": ['"ABAB"', "2"], "expected": "4"}])
```

生成 core_io.json 和兼容的 selftest.json。协议 version 为 1，params 按 user.py、user.cc 和 user.java 的函数签名顺序填写 1～16 项，samples 填 1～5 组。args 和 expected 均为字面量字符串。华为 OD 默认 comma-line，字符串参数含英文双引号；每行一个参数的题使用 input_format="lines"。隐藏测例和公开自测沿用同一套序列化规则。

运行 finish，核对五语言和服务端标程的实际输出；上传后逐文件回读 data/core_io.json、data/selftest.json、data/std.py 或对应的 C++ 文件。测试站 IDE 验收时，切换五种模板、参数/文本输入和自定义样例，核对自动预期输出、错误行映射，并检查浏览器响应未下发标程。模拟 MCP 回读只验数据包。已上线老题沿用平台兼容逻辑。

华为校招 AI、非 AI 编程题的「## 代码实现」下一项直接使用 #code-switcher，组件内按语言围栏展示代码。省略独立的语言小标题、逐语言实现说明和 LeetCode Hot 100 复习卡片。保留代码及其中的注释。制卷与上传分别核对最终题解。

华为 AI 与非 AI 编程题的正文推导和复杂度使用成对的行内或独立公式定界符。验收时同时检查制卷源稿和最终上传文本；发布后回读并抽查公式、标题和代码切换器的实际展示。 [12.4 题解修复报告](huawei-editorial-1204.md)

华为校招公开时同时回查总题库和方向题库。AI 编程题及选择题卷同步到 hwai，非 AI 编程题同步到 hwkf；沿用总题库原 PID 和题序。正式场方向库章节使用日期。 [双题库同步规则与 12.4 复盘](huawei-direction-sync.md)

每道新编程题完成题面、测试数据、文字题解和 finish 后，按[手绘原理配图规范](diagrams.md)生成 1680×945 点阵手账线稿 PNG（目检零错字后转 WebP `quality=82`、120～350 KB），经 `oj_upload_problem_attachments` 上传并在题解嵌入 `file://sol_<PID>.webp` 后完成双端验收。
