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
        raw = ("## 思路\n先计数\n## 代码实现\n### Python\n需要 NumPy\n### C\n多余说明\n"
               "#code-switcher\n```python\nprint('PC端刷题')\n```\n```c\nreturn 2;\n```")
        out = content.python_solution(content._clean_solution(raw), "题一")
        self.assertIn("先计数", out)
        self.assertIn("需要 NumPy", out)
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

    def test_mock_group_uses_paper_numbers_and_saved_tags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = root / "第3题"
            prob = job / "problem"
            prob.mkdir(parents=True)
            params = dict(company="华为", huawei_track="ai", exam_date="2026-01-01",
                          source="mock", index=3, pid="P42")
            (job / "task.json").write_text(json.dumps({"params": params}), "utf-8")
            (root / "线上素材.json").write_text(json.dumps([{"pid": "p42", "alg_tag": "计数"}]), "utf-8")
            (prob / "标题.txt").write_text("标题：第3题-测试\n难度：3\n算法标签：枚举", "utf-8")
            (prob / "题面.md").write_text("## 说明\n必要条件\n## 样例1\n```\na\nb\n```", "utf-8")
            (prob / "题解.md").write_text("```python\nprint(1)\n```", "utf-8")
            args = wechat.argparse.Namespace(job=[], group=root, config=None, out=root/"稿", theme="ink")
            with patch.object(wechat, "render", side_effect=lambda md, *args: md):
                info = wechat.generate(args)
            md = (args.out / wechat.MD).read_text("utf-8")
            self.assertIn("模拟赛", info["title"])
            self.assertIn("模拟赛", md)
            self.assertEqual(info["rows"], [dict(no=3, name="测试", tag="计数")])
            self.assertIn("alg_tag", info["warnings"][0])
            for text in ("# 第3题-测试", "未收录选择卷", "必要条件", "a\nb"):
                self.assertIn(text, md)

    def test_editorial_anchor_requires_one_match(self):
        edits = [{"before": "原题", "after": "原题（编者注）"}]
        self.assertEqual(wechat.apply_edits("原题", edits), "原题（编者注）")
        for text in ("变更", "原题、原题"):
            with self.assertRaisesRegex(ValueError, "锚点"):
                wechat.apply_edits(text, edits)

    def test_package_pid_mismatch(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("problem_info.yaml", "alg_tag: test")
            archive.writestr("problem.yaml", "pid: P42")
        with self.assertRaisesRegex(ValueError, "P42.*P24"):
            wechat.archive_tags(buf, "P24")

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
