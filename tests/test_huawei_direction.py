import sys
import unittest
from copy import deepcopy
from pathlib import Path

scripts = Path(__file__).resolve().parents[1] / "plugins/screenshot-problems/skills/make-paper/scripts"
sys.path.insert(0, str(scripts))
import huawei_direction as sync


class DirectionTest(unittest.TestCase):
    def setUp(self):
        self.main, self.target = sync.chapter_names("2026-12-04", "nonai")
        self.banks = {"hw": [{"_id": 3, "title": self.main, "pids": ["P3", "P1", "P2"]}],
                      "hwkf": [{"_id": 9, "title": "历史章节", "pids": ["P9"]}]}
        self.public = ["P2"]
        self.writes = 0

    def call(self, tool, body, key):
        slug = body["psid"]
        if tool == "oj_get_problem_set":
            return {"abbreviation": slug, "dag": deepcopy(self.banks[slug])}
        self.assertEqual((tool, slug), ("oj_update_problem_set", "hwkf"))
        self.writes += 1
        self.banks[slug] = deepcopy(body["fields"]["dag"])

    def run_sync(self, pid):
        return sync.sync_direction(self.call, lambda *_: self.public, "", "nonai",
                                   "2026-12-04", self.main, pid)

    def test_publish_order_and_retry(self):
        before = deepcopy(self.banks)
        self.assertEqual(self.run_sync("P2")["pids"], ["P2"])
        self.public.extend(["P1", "P3"])
        self.assertEqual(self.run_sync("P1")["position"], 2)
        self.assertEqual(self.run_sync("P3")["pids"], ["P3", "P1", "P2"])
        self.assertEqual(self.writes, 2)
        self.assertEqual(self.banks["hwkf"][1:], before["hwkf"])
        self.assertEqual(self.banks["hw"], before["hw"])

    def test_conflicts_preserve_existing_data(self):
        for node in ({"title": self.target, "pids": ["P8"]}, {"title": "另场", "pids": ["P2"]}):
            with self.subTest(node=node):
                self.banks["hwkf"] = [node]
                with self.assertRaises(ValueError):
                    self.run_sync("P2")
        self.assertEqual(self.writes, 0)

    def test_official_and_mock_are_distinct(self):
        self.assertEqual(self.target, "2026年12月4日")
        self.assertEqual(sync.chapter_names("2026-12-04", "ai", "2026年12月4日-AI方向模拟赛")[1],
                         "2026年12月4日模拟")
        with self.assertRaises(ValueError):
            sync.chapter_names("2026-12-04", "ai", self.main)
    def test_retry_after_write_response_is_lost(self):
        actual_call = self.call

        def interrupted(tool, body, key):
            result = actual_call(tool, body, key)
            if tool == "oj_update_problem_set":
                raise TimeoutError("写入后连接中断")
            return result

        self.call = interrupted
        with self.assertRaises(TimeoutError):
            self.run_sync("P2")
        self.call = actual_call
        self.assertEqual(self.run_sync("P2")["pids"], ["P2"])
        self.assertEqual(self.writes, 1)
