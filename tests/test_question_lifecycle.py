import contextlib
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from test_screenshot_plugin import paper, ROOT, SCRIPT
import history
import publish
import review
import xhs


@contextlib.contextmanager
def fake_gateway(handler):
    class RpcHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            result = handler(request["method"], request["params"], self.headers["X-Api-Key"])
            response = json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(response)

    with ThreadingHTTPServer(("127.0.0.1", 0), RpcHandler) as server:
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            with patch.dict(os.environ, OJ_MCP_URL=f"http://127.0.0.1:{server.server_port}/mcp"):
                yield
        finally:
            server.shutdown()
            worker.join()


def tool_result(value, error=False):
    return {"isError": error, "content": [{"type": "text", "text": json.dumps(value)}]}


class QuestionLifecycleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = self.root / "question"
        image = self.root / "example.png"
        self.image = image
        image.write_bytes(b"local fixture")
        self.cli("prepare", "--company", "华为OD", "--date", "2026-10-01", str(image))

    def cli(self, command, *args, ok=True):
        env = {**os.environ, "PROBLEM_STUDIO_ROOT": str(self.root / "absent"),
               "PROBLEM_MATERIALS_ROOT": str(self.root / "absent"), "PYTHONUTF8": "1"}
        result = subprocess.run([sys.executable, str(SCRIPT), command, "--job", str(self.job), *args],
                                env=env, capture_output=True, encoding="utf-8", timeout=120)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout.strip() if ok else result.stderr.strip()

    def populate_example(self):
        files = ROOT / "examples/upload-demo/02-OJ题包/待上传产物/problem"
        shutil.copytree(files, self.job / "problem", dirs_exist_ok=True)
        for name in ("compile.sh", "execute.sh"):
            shutil.copyfile(self.job / "ref/核心代码模式模板" / name, self.job / "problem/data" / name)
        paper.save_json(self.job / "problem/转录顺序.json", {"order": ["01.png"]})
        # This historical demonstration predates original-mode checking. Use its
        # finished statement as the transcription fixture for this lifecycle test.
        shutil.copyfile(self.job / "problem/编程题面_原题.md", self.job / "problem/题面.md")
        self.cli("lock")

    def test_checkpoints_restore_and_original_comparison(self):
        self.populate_example()
        checkpoint = self.cli("checkpoint", "--note", "before edit")
        face = self.job / "problem/编程题面_原题.md"
        baseline = face.read_bytes()
        paper.write(face, paper.read(face) + "\n新增规则。")
        self.assertIn("锁定原稿内容不一致", self.cli("finish", ok=False))
        self.assertFalse((self.job / "题包.zip").exists())
        target = self.root / "restored"
        self.cli("restore", "--checkpoint", checkpoint, "--out", str(target))
        self.assertEqual((target / "problem/编程题面_原题.md").read_bytes(), baseline)
        self.assertFalse((target / "题包.zip").exists())
        self.assertIn('"result": "failed"', self.cli("history"))
        self.cli("reopen")
        self.assertFalse((self.job / "原稿.sha256").exists())
        self.assertFalse((self.job / "校验.json").exists())

    def test_changed_image_is_rejected(self):
        self.populate_example()
        (self.job / "input/01.png").write_bytes(b"changed")
        self.assertIn("截图已改变", self.cli("finish", ok=False))

    def test_programming_upload_resume_and_readback(self):
        self.populate_example()
        self.cli("finish")
        receipt = self.job / "上传回执.json"
        params, files, _ = publish.checked(self.job)
        self.assertEqual(params["rewrite_level"], "0")
        state = {"statement": None, "solution": [], "testdata": {}, "visible": False,
                 "alg_tag": "滑动窗口,计数", "tag": ["滑动窗口", "计数"]}
        counts = {"create": 0, "solution": 0, "data": 0, "unhide": 0}

        def handler(method, payload, key):
            self.assertEqual(key, "cfk_local_fixture")
            if method == "tools/list":
                return {"tools": [{"name": name} for name in (
                    "oj_get_problem", "oj_create_problem", "oj_upload_problem_solution",
                    "oj_upload_problem_testdata", "oj_list_problem_ids", "oj_update_problem",
                    "oj_download_problem_zip")]}
            name, args = payload["name"], payload["arguments"]
            if name == "oj_list_problem_ids":
                return tool_result({"pids": ["P0001", "P0002"] if state["visible"] else ["P0001"]})
            self.assertEqual(args["pid"], "P0002")
            if name == "oj_download_problem_zip":
                blob = io.BytesIO()
                with zipfile.ZipFile(blob, "w") as archive:
                    archive.writestr("problem_info.yaml", f"alg_tag: {state['alg_tag']}\nai_alg_tags:\n  - 滑动窗口\n")
                    archive.writestr("problem.yaml", "tag:\n" + "".join(f"  - {tag}\n" for tag in state["tag"]))
                return tool_result({"base64": base64.b64encode(blob.getvalue()).decode("ascii")})
            if name == "oj_get_problem":
                view = args["view"]
                if view == "statement" and state["statement"] is None:
                    return tool_result({"status": 200, "details": {"message": "P0002 in system not found"}}, True)
                return tool_result({"files" if view == "testdata" else "data": state[view]})
            if name == "oj_create_problem":
                self.assertTrue(args["hidden"])
                self.assertEqual(args["tag"], ["滑动窗口", "计数"])
                self.assertTrue(args["content"].startswith("# 题目内容\n"))
                counts["create"] += 1
                state["statement"] = args["content"]
            if name == "oj_upload_problem_solution":
                counts["solution"] += 1
                state["solution"].append({"content": args["solution"]})
            if name == "oj_upload_problem_testdata":
                counts["data"] += 1
                if counts["data"] == 1:
                    first = next(iter(args["files"]))
                    state["testdata"][first] = args["files"][first]
                    return tool_result({"status": 503, "message": "temporary"}, True)
                self.assertTrue(state["testdata"].keys().isdisjoint(args["files"]))
                state["testdata"].update(args["files"])
            if name == "oj_update_problem":
                if "tag" in args:
                    self.assertEqual(args["tag"], ["滑动窗口"])
                    self.assertEqual(args["alg_tag"], "滑动窗口")
                    state["alg_tag"], state["tag"] = args["alg_tag"], args["tag"]
                else:
                    self.assertIs(args["hidden"], False)
                    counts["unhide"] += 1
                    state["visible"] = counts["unhide"] > 1
            return tool_result({"ok": True})

        with fake_gateway(handler):
            with self.assertRaisesRegex(publish.gateway.ToolError, "temporary"):
                publish.publish(self.job, "cfk_local_fixture")
            self.assertEqual(json.loads(paper.read(receipt))["phase"], "solution")
            with self.assertRaisesRegex(ValueError, "公开题号清单"):
                publish.publish(self.job, "cfk_local_fixture")
            self.assertFalse(json.loads(paper.read(receipt)).get("public", False))
            result = publish.publish(self.job, "cfk_local_fixture")
            self.assertEqual(result["phase"], "verified")
            self.assertTrue(result["public"])
            self.assertEqual(result["ai_tags"], "aligned")
            self.assertEqual(result["url"], "https://codefun2000.com/p/P0002")
            self.assertEqual(result["readback"]["testdata_files"],
                             sum(name.startswith("data/") and name != "data/README.md" for name in files))
            self.assertEqual(publish.publish(self.job, "cfk_local_fixture")["phase"], "verified")
        self.assertEqual(counts, {"create": 1, "solution": 1, "data": 2, "unhide": 2})
        self.assertNotIn("cfk_local_fixture", paper.read(self.job / history.LOG))
        self.assertIn("待核对", paper.read(self.job / review.REPORT))
        target = self.root / "xhs"
        with self.assertRaisesRegex(ValueError, "先确认"):
            xhs.generate([self.job], target)
        issue = {"location": "截图第 1 页，样例", "reason": "图片裁切", "difference": "末尾空格看不清",
                 "improvement": "补发完整样例截图", "resolution": "未处理"}
        review.save(self.job, {"status": "pending", "comparison": "已看题干和样例首行",
                              "images": ["01.png"], "issues": [issue]})
        self.assertIn("图片裁切", paper.read(self.job / review.REPORT))
        self.assertIn("补发完整样例截图", paper.read(self.job / review.REPORT))
        review.save(self.job, {"status": "confirmed", "comparison": "补图后重核题干和样例",
                              "images": ["01.png"], "issues": [dict(issue, resolution="已解决")],
                              "confirmation": "测试用户确认一致"})
        self.assertIn(review.XHS_PROMPT, paper.read(self.job / review.REPORT))
        xhs.generate([self.job], target)
        from PIL import Image
        with zipfile.ZipFile(target / "素材包.zip") as archive:
            self.assertTrue({"文案.md", "01_主站截图.png", "03_题目内容_1.jpg", "06_题解.jpg",
                             "生成报告.json"}.issubset(archive.namelist()))
            copy = archive.read("文案.md").decode().replace("\r\n", "\n")
            self.assertTrue(copy.startswith("10月1日华为OD机考一道题分享|题目+解析\n\n"))
            self.assertIn("第1️⃣题-(100分)-最长稳定监控时段（滑动窗口,计数）：", copy)
            self.assertIn("更新最大长度。\n\n🔖", copy)
            self.assertNotIn(result["url"], copy)
            report = json.loads(archive.read("生成报告.json"))
            self.assertEqual(report["text"], copy)
            self.assertEqual(report["image_sources"]["03_题目内容_1.jpg"]["url"], result["url"])
        with Image.open(target / "03_题目内容_1.jpg") as screenshot:
            self.assertEqual(screenshot.width, 1080)
            screenshot.verify()
        paper.write(self.job / "problem/题解.md", "edited after validation")
        with self.assertRaisesRegex(ValueError, "打包后有改动"):
            publish.checked(self.job)

    def test_unchecked_archive_is_rejected(self):
        (self.job / "题包.zip").write_bytes(b"changed")
        paper.save_json(self.job / "校验.json", {"ok": True, "archive_sha256": "wrong"})
        with self.assertRaisesRegex(ValueError, "不匹配"):
            publish.checked(self.job)

    def test_choice_upload_checks_bank_content_and_score(self):
        self.job = self.root / "choice"
        self.cli("prepare", "--company", "华为AI", "--mode", "choice",
                 "--date", "2026-10-01", str(self.image))
        problem = self.job / "problem"
        statement = "**1、结果？**\n{{ select(1) }}\n\n- 甲\n- 乙"
        paper.write(problem / "题面.md", statement)
        paper.write(problem / "原卷题面.md", statement)
        paper.save_json(problem / "转录顺序.json", {"order": ["01.png"]})
        paper.write(problem / "题解.md", "## T1\n答案：B.乙\n解析：逐项核对。")
        question = {"no": 1, "stem": "结果？", "options": ["甲", "乙"], "type": "single",
                    "answer": ["B"], "solution": "逐项核对。", "score": 6,
                    "tag1": "机器学习", "tag2": "模型评估"}
        paper.save_json(problem / "选择题.json",
                        {"questions": [question], "statement": statement, "count": 1, "total_score": 6})
        self.cli("lock")
        self.cli("finish")
        state = {"statement": "已存在的隐藏题面", "solution": [], "plan": [],
                 "question": None, "score": 6, "visible": False, "updates": 0}

        def handler(method, payload, key):
            if method == "tools/list":
                return {"tools": [{"name": name} for name in (
                    "oj_create_problem", "oj_get_problem", "oj_update_problem", "oj_publish_choice_paper",
                    "oj_get_choice_question", "oj_upload_problem_solution", "oj_list_problem_ids",
                    "oj_get_choice_banks", "oj_get_problems_with_solutions")]}
            name, args = payload["name"], payload["arguments"]
            if name == "oj_get_choice_question":
                self.assertEqual(args, {"bankSlug": "local-bank", "qid": 42})
                return tool_result({"ok": True, "question": state["question"]})
            if name == "oj_list_problem_ids":
                self.assertFalse(args["includeHidden"])
                return tool_result({"pids": ["P99"] if state["visible"] else []})
            if name == "oj_get_choice_banks":
                self.assertEqual(args, {"bankSlug": "local-bank", "includeQuestions": False})
                return tool_result({"bank": {"tag1List": [{"name": "机器学习基础"}],
                                             "topicsMap": {"机器学习基础": ["模型评估"]}}})
            if name == "oj_get_problems_with_solutions":
                self.assertEqual(args["pids"], ["P99"])
                return tool_result({"data": [{"pid": "P99", "content": state["statement"]}]})
            self.assertEqual(args["pid"], "P99")
            if name == "oj_get_problem":
                if args["view"] == "testdata":
                    return tool_result({"files": {"config.yaml": f"questions:\n  - qid: 42\n    # bank item\n    score: {state['score']}\n"}})
                if args["view"] == "statement":
                    return tool_result({"data": ""})
                return tool_result({"data": state[args["view"]]})
            if name in ("oj_create_problem", "oj_update_problem"):
                self.assertEqual(name, "oj_update_problem")
                if "content" in args:
                    self.assertNotIn("hidden", args)
                    self.assertEqual(args["title"], "第1题-选择题")
                    self.assertEqual(args["difficulty"], 5)
                    self.assertEqual(args["tag"], ["选择题"])
                    state["updates"] += 1
                    state["statement"] = args["content"]
                else:
                    self.assertIs(args["hidden"], False)
                    state["visible"] = True
            elif name == "oj_publish_choice_paper":
                self.assertEqual(args["bankSlug"], "local-bank")
                self.assertEqual(args["scores"], {"single": 6, "multi": 12})
                self.assertEqual(args["questions"][0]["tag1"], "机器学习基础")
                self.assertEqual(args["questions"][0]["tag2"], "模型评估")
                state["plan"].append((args["batchKey"], args.get("dryRun", False)))
                if not args.get("dryRun"):
                    state["question"] = args["questions"][0]
            elif name == "oj_upload_problem_solution":
                state["solution"].append({"content": args["solution"]})
            return tool_result({"ok": True})

        with fake_gateway(handler), patch.dict(os.environ, CF_API_KEY="cfk_local_fixture"):
            run = subprocess.run([sys.executable, str(SCRIPT.with_name("publish.py")), "--job",
                                  str(self.job), "--target-url", "https://codefun2000.com/p/P99",
                                  "--bank", "local-bank"],
                                 env={**os.environ, "PYTHONUTF8": "1"}, capture_output=True,
                                 encoding="utf-8", timeout=20)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            receipt = json.loads(paper.read(self.job / "上传回执.json"))
            self.assertEqual(receipt["readback"]["questions"], 1)
            self.assertTrue(receipt["public"])
            self.assertEqual(receipt["url"], "https://codefun2000.com/p/P99")
            self.assertGreaterEqual(state["updates"], 1)
            self.assertIn("待核对", paper.read(self.job / review.REPORT))
            self.assertEqual(state["plan"], [(receipt["batch"], True), (receipt["batch"], False)])
            state["score"] = 5
            with self.assertRaisesRegex(ValueError, "分值回读不符"):
                publish.publish(self.job, "cfk_local_fixture", "P99", "local-bank")
            self.assertEqual(json.loads(paper.read(self.job / "上传回执.json"))["phase"], "readback")
