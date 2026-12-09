"""Fixtures from the OJ workbench output contracts, runnable offline."""
import hashlib
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from test_screenshot_plugin import paper
import oj_format
import xhs_copy
import xhs


class WorkbenchParityTests(TestCase):
    def test_programming_upload_normalizes_workbench_header_and_metadata(self):
        files = {"标题.txt": "标题 ：  果园库存管理 \n难度： 5\n算法标签：数组，计数\n",
                 "编程题面_原题.md": "\n<!-- 来源备注 -->\n# 标题只写在标题文件\n\n"
                                       "# 题目内容\n\n样例输入中的空格须保留。\n```text\n  1  \n```\n"}
        params = {"company": "华为OD", "solution_mode": "leetcode", "rewrite_level": "0", "index": "3"}
        body = oj_format.publication(files, params)
        self.assertEqual(body, {"title": "果园库存管理（200分）", "difficulty": 5,
                               "tag": ["数组", "计数"], "alg_tag": "数组,计数",
                               "content": "# 题目内容\n\n样例输入中的空格须保留。\n```text\n  1  \n```\n"})

    def test_xhs_full_copy_contract(self):
        rows = [{"index": index, "mode": "leetcode", "date": "2026-11-29", "tags": "计数",
                 "title": title, "idea": "先统计频数，再按题目要求计算结果。"}
                for index, title in enumerate(("果园库存管理", "书架位置调整", "路线规划问题"), 1)]
        rows[1]["tags"] = "排序、优先队列"
        expected = (
            "11月29日华为OD机考三道题分享|题目+解析\n\n"
            "🚨现在OD考试改革了，每周三和日晚上20:00~22:30一次机考，没有原题，每次都是新题～\n\n"
            "🔔代码模式改为力扣那种核心代码模式，不再需要自己处理输入输出\n\n"
            "第1️⃣题-(100分)-果园库存管理（计数）：先统计频数，再按题目要求计算结果。\n\n"
            "第2️⃣题-(100分)-书架位置调整（排序,优先队列）：先统计频数，再按题目要求计算结果。\n\n"
            "第3️⃣题-(200分)-路线规划问题（计数）：先统计频数，再按题目要求计算结果。\n\n"
            "🔖#算法 #华为机考 #华为OD #笔试 #华为面试 #面经 #面试题 #编程\n"
        )
        self.assertEqual(xhs_copy.document(rows), expected)

    def test_original_mode_compares_sample_whitespace(self):
        original = "# 题名\n\n## 样例\n### 样例 1\n```text\n  1  \n```\n"
        equivalent = "## 样例1\n```text\n  1  \n```\n"
        changed = equivalent.replace("  1  ", "  1")
        self.assertEqual(paper.original_content(original), paper.original_content(equivalent))
        self.assertNotEqual(paper.original_content(original), paper.original_content(changed))

    def test_xhs_copy_preserves_relations_and_long_clauses(self):
        self.assertEqual(xhs_copy.clean(r"$a\leq b$ 且 $b\geq c$"), "a≤ b 且 b≥ c")
        sentence = "检查队列中的状态" * 30 + "直到所有任务完成"
        self.assertEqual(xhs_copy.clean(sentence), sentence)

    def test_xhs_retry_rejects_stale_document_source_and_missing_images(self):
        rows = [dict(index=1, pid="P0001", date="2026-11-30", mode="leetcode",
                     title="样例题", tags="计数", idea="按计数求和。", url="https://codefun2000.com/p/P0001",
                     statement="原题面", statement_file="编程题面_原题.md", solution="原题解")]
        evidence = {"public": ["P0001"], "hidden": [False]}
        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            for image in ("01_主站截图.png", "03_题目内容_1.jpg", "06_题解.jpg"):
                (target / image).write_bytes(b"fixture")
            paper.save_json(target / "公开回查.json", evidence)
            digest = hashlib.sha256(b"fixture").hexdigest()
            captures = {name: {"entry": xhs.HWOD, "pid": row["pid"], "url": row["url"],
                               "tab": "题解区" if source == "题解.md" else "题目内容",
                               "original_sha256": digest, "image_sha256": digest}
                        for name, row, source in xhs.picture_sources(rows)}
            xhs.seal_bundle(target, rows, [], captures)
            xhs.render_materials(rows, target, public_check=evidence, reuse=True)
            updated = [dict(rows[0], statement="更新后的题面")]
            with self.assertRaisesRegex(ValueError, "来源不一致"):
                xhs.render_materials(updated, target, public_check=evidence, reuse=True)
            copy = target / "文案.md"
            good = copy.read_bytes()
            copy.write_text("旧文案", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "文案或题目来源不一致"):
                xhs.render_materials(rows, target, public_check=evidence, reuse=True)
            copy.write_bytes(good)
            (target / "06_题解.jpg").unlink()
            with self.assertRaisesRegex(ValueError, "缺少可核验"):
                xhs.render_materials(rows, target, public_check=evidence, reuse=True)

    def test_xhs_public_check_requires_detail_and_public_listing(self):
        with patch.object(xhs.publish, "call", return_value={"data": [{"pid": "P0001", "hidden": False}]}), \
                patch.object(xhs.publish, "problem_ids", return_value=[]):
            with self.assertRaisesRegex(ValueError, "公开回查"):
                xhs.require_public("fixture", ["P0001"])
        with patch.object(xhs.publish, "call", return_value={"data": [{"pid": "P0001", "hidden": True}]}), \
                patch.object(xhs.publish, "problem_ids", return_value=["P0001"]):
            with self.assertRaisesRegex(ValueError, "公开回查"):
                xhs.require_public("fixture", ["P0001"])

    def test_public_check_rejects_numeric_hidden_and_duplicate_details(self):
        row = {"pid": "P0001", "hidden": False}
        for details in ([dict(row, hidden=0)], [dict(row, hidden=True), row]):
            with self.subTest(details=details), patch.object(xhs.publish, "call", return_value={"data": details}), patch.object(xhs.publish, "problem_ids", return_value=["P0001"]):
                with self.assertRaisesRegex(ValueError, "公开回查"):
                    xhs.require_public("fixture", ["P0001"])
