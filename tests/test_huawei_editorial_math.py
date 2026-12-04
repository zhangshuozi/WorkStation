import sys
import unittest
from pathlib import Path
from unittest.mock import patch

scripts = Path(__file__).resolve().parents[1] / "plugins/screenshot-problems/skills/make-paper/scripts"
sys.path.insert(0, str(scripts))
import publish
from authoring.huawei_math import math_issue


class HuaweiEditorialMathTest(unittest.TestCase):
    def test_missing_delimiters_from_scheduler(self):
        for formula in ("r = ceil(u / q)", "ceil(S / R)", "O(U+q)", r"\frac{S}{p}"):
            with self.subTest(formula=formula):
                self.assertIn("第 3 行", math_issue("## 解题思路\n\n" + formula))

    def test_valid_markdown_and_literal_code(self):
        self.assertFalse(math_issue(
            "用 $r=\\lceil u/q\\rceil$ 表示轮数。\n$$\nR=\\max(L,r)\n$$\n"
            "文本 `ceil(x)`、[示例](https://example.org/?x=1) 和 \\$5。\n"
            "```python\nx = ceil(n / 2)\n# O(n)\n```\n"))
        self.assertFalse(math_issue("先按时长排序，再依次调度。"))

    def test_unclosed_math(self):
        for text in ("时间为 $n。", "时间为 $$\nn+1\n"):
            self.assertIn("定界符", math_issue(text))

    def test_publish_rechecks_payload(self):
        task = {"company": "华为", "exam_date": "2026-12-04", "solution_mode": "acm"}
        files = {"题解.md": "## 解题思路\n\nr = ceil(u / q)\n## 代码实现\n#code-switcher\n"}
        with patch.object(publish, "checked", return_value=(task, files, "hash")), \
             patch.object(publish.oj_format, "publication", return_value={"content": "题面"}):
            with self.assertRaisesRegex(ValueError, "第 3 行"):
                publish.publish(Path("."), "test")
