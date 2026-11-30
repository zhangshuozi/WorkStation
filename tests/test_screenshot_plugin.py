import argparse
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/screenshot-problems/skills/make-paper/scripts/paper.py"
spec = importlib.util.spec_from_file_location("screenshot_paper", SCRIPT)
paper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(paper)


class ScreenshotPaperTests(unittest.TestCase):
    def params(self, company, mode=None):
        args = argparse.Namespace(company=company, index=1, date="2026-11-29",
                                  level=None, track=None, mode=mode, scope=None)
        return paper.profile(args)

    def test_history_routes(self):
        for source, mode, level in [("华为 OD", "leetcode", "0"), ("华为校招非AI", "acm", "2"),
                                    ("华为AI", "choice", "skill"), ("华为手撕", "acm", "0"),
                                    ("其他企业", "choice", "0")]:
            with self.subTest(source=source):
                p = self.params(source, "choice" if mode == "choice" else None)
                self.assertEqual((p["solution_mode"], p["rewrite_level"]), (mode, level))

    def test_ambiguous_huawei(self):
        with self.assertRaisesRegex(ValueError, "区分"):
            self.params("华为")

    def test_draft_uses_only_model_key_and_preserves_image(self):
        import requests
        with tempfile.TemporaryDirectory() as d:
            job = Path(d)
            (job/"input").mkdir()
            (job/"input/01.png").write_bytes(b"test")
            paper.save_json(job/"task.json", {"params": {"split_note": "只看第二题"}})
            args = argparse.Namespace(ask_key=False, model="gpt-5")
            result = Mock(status_code=200)
            result.json.return_value = {"choices": [{"finish_reason": "stop", "message": {"content": "草稿"}}]}
            with patch.object(requests, "post", return_value=result) as post:
                with patch.dict(os.environ, OPENAI_API_KEY="cfk_test"):
                    with self.assertRaises(ValueError):
                        paper.vision(job, args)
                post.assert_not_called()
                with patch.dict(os.environ, OPENAI_API_KEY="unit-test"):
                    paper.vision(job, args)
            payload = post.call_args.kwargs["json"]
            self.assertIn("只看第二题", payload["messages"][0]["content"][0]["text"])
            self.assertEqual(payload["messages"][0]["content"][-1]["image_url"]["url"], "data:image/png;base64,dGVzdA==")
            self.assertEqual(paper.read(job/"视觉草稿.md").strip(), "草稿")
            self.assertNotIn("unit-test", json.dumps(payload))

    def test_order_must_cover_all_images(self):
        with tempfile.TemporaryDirectory() as d:
            job = Path(d)
            (job/"problem").mkdir()
            paper.save_json(job/"problem/转录顺序.json", {"order": ["01.png","01.png"]})
            with self.assertRaisesRegex(ValueError, "每个文件"):
                paper.lock(job, {"images": {"01.png":"a","02.png":"b"}})

    def test_choice_editorial_answer_must_match(self):
        with tempfile.TemporaryDirectory() as d:
            prob = Path(d)
            md = "**1、结果？**\n{{ select(1) }}\n\n- 甲\n- 乙"
            q = {"no":1,"stem":"结果？","options":["甲","乙"],"type":"single","answer":["B"],
                 "solution":"逐项核对。","score":6}
            paper.write(prob/"题面.md", md)
            paper.write(prob/"题解.md", "## T1\n答案：A.甲\n解析：逐项核对。")
            paper.save_json(prob/"选择题.json", {"questions":[q],"statement":md,"count":1,"total_score":6})
            self.assertFalse(paper.check_choice(prob)["ok"])
            paper.write(prob/"题解.md", "## T1\n答案：B.乙\n解析：逐项核对。")
            self.assertTrue(paper.check_choice(prob)["ok"])
