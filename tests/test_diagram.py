import importlib.util
from pathlib import Path
import tempfile
import unittest

script = Path(__file__).resolve().parents[1] / "plugins/screenshot-problems/skills/make-paper/scripts/diagram.py"
spec = importlib.util.spec_from_file_location("diagram", script)
diagram = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diagram)


class DiagramTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name)
        self.folder = self.job / "diagrams"
        self.folder.mkdir()
        self.assets = {"sol_P21.webp": ("窗口", b"sample", ""),
                       "stmt_P21.webp": ("题意", b"example", "")}

    def test_insert(self):
        for kind, heading in (("sol", "## 解题思路"), ("stmt", "# 题目内容")):
            text = diagram.embed(heading+"\n正文", self.assets, kind)
            self.assertTrue(text.startswith(heading+"\n\n!["))
            self.assertEqual(text.count("file://"), 1)
            self.assertIn(f"file://{kind}_P21.webp", text)
            self.assertEqual(diagram.embed(text, self.assets, kind), text)

    def test_anchor(self):
        images = {"sol_P01_1.webp": ("图一", b"1", "## T1"), "sol_P01_2.webp": ("图二", b"2", "## T2")}
        text = diagram.embed("## T1\n甲\n## T2\n乙", images, "sol")
        self.assertIn("## T2\n\n![图二](file://sol_P01_2.webp)", text)
        with self.assertRaises(ValueError):
            diagram.embed("## T1\n甲", images, "sol")

    def test_upload_and_inventory(self):
        def call(name, **args):
            if name == "oj_list_problem_attachments":
                return {"files": list(self.assets)}
            self.assertTrue(args["overwrite"])
            self.assertEqual(args["files"][0]["base64"], "c2FtcGxl")
            return {"uploadedFiles": list(self.assets), "failedFiles": []}
        self.assertEqual(diagram.sync(call, self.assets, True), diagram.fingerprint(self.assets))
        for bad in ({"uploadedFiles": []}, {"uploadedFiles": list(self.assets), "failedFiles": ["x"]}):
            with self.assertRaises(ValueError):
                diagram.sync(lambda *a, **k: bad, self.assets, True)
        with self.assertRaises(ValueError):
            diagram.sync(lambda *a: {"files": []}, self.assets, False)

    def test_fail_closed(self):
        with self.assertRaises(ValueError):
            diagram.bind(self.job, "digest", "P1")
        with self.assertRaises(ValueError):
            diagram.screens(self.job, "P1", {"sol_P1.webp": "abc"})
        diagram.write(self.folder/"plan.json", [{"kind": "stmt", "caption": "题面图"}])
        with self.assertRaises(ValueError):
            list(diagram.plan(self.job))
