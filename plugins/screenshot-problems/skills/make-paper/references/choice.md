保留 problem/原卷题面.md。题面.md 的各题写成“**1、题干**”，下一行 {{ select(1) }} 或 {{ multiselect(1) }}，随后每个选项单独一行，以“- ”开头。按 params.rewrite_level 决定按原卷排版（0）或保留知识点和难度重新设置选项及数据（skill）。逐题独立求解并核对最终选项顺序。

题解.md 每题标题为“## T1”等，随后“答案：C.原选项文字”和“解析：…”。多选的“答案：”后每个正确项另起一行。选择题.json 包含 title、statement（等同题面）、count、total_score、questions 数组；每题含 no、type（single 或 multi）、score、stem、options、answer（字母数组）、solution、tag1、tag2。华为 AI 卷按卷面分值，历史默认单选 6 分、多选 12 分。其他公司缺分值时在发布前补齐。另写标题.txt。交付前用 finish 检查卷面、题解与 JSON 的映射。

华为 AI 卷默认匹配 OJ 的华为校招机考题库 `hw`，通过 `oj_get_choice_banks` 核对集合标识、名称和知识点。用户指定的其他集合可用 `--bank` 选择。

回读时从 OJ 卷面的 `config.yaml` 提取有序的题号和分值。若有 `oj_get_choice_question` 则按题号读题，否则用 `oj_get_choice_banks` 附带题目，再按卷面题号逐项核对题干、选项、答案、解析和分值。回执记录题号及读取工具。匹配或回读失败时暂停流程并保留回执。使用选择题发布计划的网关须在回读通过后按同一批次执行计划，确认计划和卷面公开状态。模拟使用本机测试网关和测试凭据。
