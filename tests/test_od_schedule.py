"""Exercise the OD release lifecycle against an in-memory OJ."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from test_screenshot_plugin import paper
import od_schedule as flow


class ScheduledDeliveryTests(TestCase):
    def test_schedule_retry_and_reschedule_use_one_plan(self):
        at = datetime.now(flow.BEIJING) + timedelta(days=2)
        plan = dict(kind="problems", planId="test", status="pending", problems=[{"pid": "P0001"}])
        writes = []
        with TemporaryDirectory() as temp:
            root = Path(temp)
            args = SimpleNamespace(action="schedule", job=[root], pid=["P0001"], session="练习场", plan=root/"plan.json")
            paper.save_json(root/"上传回执.json", {"pid": "P0001", "digest": "abc"})
            params = dict(company="华为OD", solution_mode="leetcode", index=1, exam_date="2026-12-02", rewrite_level="0")
            files = {"标题.txt": "标题：样题\n难度：3", "编程题面_原题.md": "# 题目内容\n样题"}
            remote = {"pid": "P0001", "hidden": True, "title": "第1题-样题"}

            def call(name, body, key):
                if name == "oj_get_problem_set":
                    return {"dag": [{"title": args.session, "pids": args.pid}]}
                if name == "oj_get_problems_with_solutions":
                    return {"data": [remote]}
                if name == "oj_create_problem_release_plan" and body.get("dryRun"):
                    return {"dryRun": True}
                if name in {"oj_create_problem_release_plan", "oj_update_release_plan"}:
                    writes.append(name)
                    plan["releaseAt"] = body["releaseAt"]
                else:
                    self.assertEqual(name, "oj_get_release_plan")
                return {"plan": plan}

            with patch.object(flow.publish, "call", side_effect=call), patch.object(flow.publish, "problem_ids", return_value=[]), patch.object(flow.publish, "checked", return_value=(params, files, "abc")):
                with self.assertRaisesRegex(ValueError, "题名回读"):
                    flow.live(args, at, "fixture")
                self.assertEqual(writes, [])
                remote["title"] = "样题（100分）"
                flow.live(args, at, "fixture")
                flow.live(args, at, "fixture")
                args.action = "reschedule"
                later = at + timedelta(minutes=15)
                flow.live(args, later, "fixture")
                self.assertEqual(flow.instant(flow.read(args.plan)["plan"]["releaseAt"]), later)
                self.assertEqual(writes, ["oj_create_problem_release_plan", "oj_update_release_plan"])

    def test_beijing_time_and_target_validation(self):
        due = flow.beijing_time("2026-12-02 23:00")
        self.assertEqual(due, flow.instant("2026-12-02T15:00:00Z"))
        with self.assertRaises(ValueError):
            flow.beijing_time("2026-12-02T23:00:00-08:00")
        with self.assertRaises(ValueError):
            flow.match_plan(dict(kind="problems", planId="a", problems=[dict(pid="P0001")], releaseAt=due.isoformat()), ["P0002"], due)
