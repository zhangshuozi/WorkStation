import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "plugins/screenshot-problems/skills/make-paper/scripts"))
import wechat
import wechat_content as content


class WechatTests(unittest.TestCase):
    def test_switcher_code_and_language_sections(self):
        raw = ("## 思路\n先计数\n## 代码实现\n### Python\n多余说明\n### C\n多余说明\n"
               "#code-switcher\n```python\nprint('PC端刷题')\n```\n```c\nreturn 2;\n```")
        out = content.python_solution(content._clean_solution(raw), "题一")
        self.assertIn("先计数", out)
        self.assertIn("print('PC端刷题')", out)
        self.assertNotIn("return 2", out)
        self.assertNotIn("多余说明", out)
        with self.assertRaisesRegex(ValueError, "Python"):
            content.python_solution("缺实现", "题一")

    def test_sample_heading_inside_code(self):
        raw = "## 样例 1\n```\n## 样例 2\n```\n## 样例 2\n删除此节\n"
        out = content.keep_first_sample(raw)
        self.assertIn("```\n## 样例 2\n```", out)
        self.assertNotIn("删除此节", out)

    def test_choice_limits_and_scores(self):
        items = [{"n": n, "stem": f"问题{n}", "options": ["选项"]} for n in range(1, 21)]
        ai = content._render_choices(items)
        self.assertEqual(ai.count("##### "), 10)
        self.assertEqual(content._render_choices(items, "选择题", None).count("##### "), 20)
        self.assertEqual(content._score_suffix(content.default_nodes("hw_ai")[-2], False), "(300分)")

    def test_copy_gate_and_changed_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / wechat.MD).write_text("初稿", "utf-8")
            info = {"title": "标题", "brief": "简介", "footer": {}, "theme": "ink", "warnings": []}
            with patch.object(wechat, "render", side_effect=lambda md, *args: md):
                wechat.paint(out, info)
                with patch.object(sys, "argv", ["wechat", "copy", "--out", tmp]):
                    with self.assertRaisesRegex(ValueError, "先核对"):
                        wechat.main()
                info["checked"] = [1]
                wechat.record(out, info)
                (out / wechat.MD).write_text("手改稿", "utf-8")
                with patch.object(sys, "argv", ["wechat", "copy", "--out", tmp]):
                    with self.assertRaisesRegex(ValueError, "已修改"):
                        wechat.main()
                wechat.paint(out, info)
                self.assertEqual(wechat.read(out / wechat.META)["checked"], [])

    def test_mixed_dates_rejected_before_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for n in (1, 2):
                job = root / str(n)
                job.mkdir()
                (job / "task.json").write_text(json.dumps({"params": {
                    "company": "华为OD", "exam_date": f"2026-12-0{n}", "index": n}}), "utf-8")
            with patch.object(sys, "argv", ["wechat", "generate", "--group", tmp, "--out", str(root/"out")]):
                with self.assertRaisesRegex(ValueError, "不能合并"):
                    wechat.main()
            self.assertFalse((root/"out").exists())
