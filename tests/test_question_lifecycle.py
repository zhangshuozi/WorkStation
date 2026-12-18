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
        self.cli("prepare", "--company", "华为OD", "--date", "2026-10-01", "--level", "0", str(image))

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
        from authoring import core_io
        problem = self.job / "problem"
        core_io.copy_core(problem, self.job / "ref/核心代码模式模板")
        core_io.emit_core_io(problem / "data", [{"name": "s", "type": "string"}, {"name": "k", "type": "int"}],
                             "int", [{"args": [json.dumps(word), str(k)], "expected": str(expected)}
                                     for word, k, expected in [("ABAB", 2, 4), ("ABCDE", 1, 2), ("BBBBBCBBBB", 2, 10)]])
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

    def test_nonai_judge_requires_three_confirmed_records(self):
        solution = "\n".join(f"```{lang}\ncode\n```" for lang in ("python", "cpp", "java"))
        state = {"pid": "P99"}
        replies = [{"rid": str(i), "result": {"isAccepted": accepted}} for i, accepted in
                   enumerate((True, False, True, True))]
        replies[1]["result"].update(status={"name": "STATUS_TIME_LIMIT_EXCEEDED"}, firstFailedCase={"id": 7})
        with patch.dict(os.environ, CF_UNAME="local", CF_PASSWORD="local"), patch.object(
                publish.gateway, "call_tool", side_effect=replies) as submit:
            with self.assertRaisesRegex(ValueError, "未通过线上评测"):
                publish.verify_nonai_submissions(self.job, state, solution, "fixture")
            self.assertEqual(state["judge"]["cpp"]["first_failed_case"], 7)
            self.assertEqual(state["judge"]["cpp"]["status"], "STATUS_TIME_LIMIT_EXCEEDED")
            publish.verify_nonai_submissions(self.job, state, solution, "fixture")
            publish.verify_nonai_submissions(self.job, state, solution, "fixture")
            self.assertEqual(submit.call_count, 4)
            self.assertTrue(all(record["accepted"] for record in state["judge"].values()))

    def test_omitted_editorial_language_and_mismatched_selftest(self):
        solution = "\n".join(f"```{lang}\ncode\n```" for lang in ("python", "cpp", "java", "javascript", "c"))
        statement = "## 样例1\n输入\n```text\n2\n```\n输出\n```text\n3\n```"
        data = {"selftest.json": '[{"input":"2","output":"4"}]'}
        with self.assertRaisesRegex(ValueError, "缺少语言"):
            publish.oj_format.check_programming_assets(statement, solution.replace("```cpp", "```"), data)
        with self.assertRaisesRegex(ValueError, "不一致"):
            publish.oj_format.check_programming_assets(statement, solution, data)

    def test_core_samples_must_match_the_final_statement_before_packaging(self):
        self.populate_example()
        self.cli("reopen")
        for filename in ("编程题面_原题.md", "题面.md"):
            face = self.job / "problem" / filename
            content = paper.read(face)
            self.assertIn("\n4\n```", content)
            paper.write(face, content.replace("\n4\n```", "\n5\n```", 1))
        self.cli("lock")
        self.assertIn("样例 1", self.cli("finish", ok=False))
        self.assertFalse((self.job / "题包.zip").exists())

    def test_pending_judge_keeps_rid_and_prevents_duplicate_submission(self):
        source = "```python\nprint(1)\n```"
        error = publish.gateway.ToolError("timeout", details={"rid": "R41"})
        for reply in (error, {"ok": False, "rid": "R41"}):
            state = {"pid": "P99"}
            with self.subTest(reply=type(reply)), patch.dict(os.environ, CF_UNAME="local", CF_PASSWORD="local"), patch.object(
                    publish.gateway, "call_tool", side_effect=[reply]) as submit:
                for _ in range(2):
                    with self.assertRaisesRegex(ValueError, "R41"):
                        publish.verify_nonai_submissions(self.job, state, source, "fixture")
                self.assertEqual(submit.call_count, 1)
                persisted = json.loads(paper.read(self.job / "上传回执.json"))
                self.assertEqual(persisted["judge"]["python"], {"pending": True, "rid": "R41"})

    def test_switcher_rejects_visible_headings_but_preserves_code_comments(self):
        import oj_format

        valid = "### 代码实现\n#code-switcher\n```python\n### 示例注释\n```\n#code-switcher"
        oj_format.check_switcher_content(valid)
        invalid = valid.replace("```python", "### Python\n```python")
        with self.assertRaisesRegex(ValueError, "切换器内"):
            oj_format.check_switcher_content(invalid)
        with self.assertRaisesRegex(ValueError, "语言标记"):
            oj_format.check_switcher_content(valid.replace("```python", "```"))
        with self.assertRaisesRegex(ValueError, "配对"):
            oj_format.check_switcher_content(valid.rsplit("#code-switcher", 1)[0])

    def test_choice_plan_tracks_only_created_qids(self):
        state = {"batch": "test", "pid": "P3", "readback": {"qids": [8, 9]}}
        plan = {"pid": "P3", "batchKey": "test", "qids": [9], "status": "released"}
        with patch.object(publish, "call", return_value={"plan": plan}):
            publish.release_choice_plan(state, [{"qid": 8}, {}], "fixture")
            with self.assertRaisesRegex(ValueError, "发布计划"):
                publish.release_choice_plan(state, [{}, {}], "fixture")

    def test_submit_error_envelope_preserves_rid(self):
        with fake_gateway(lambda *_: tool_result({"ok": False, "rid": "R42"}, True)):
            with self.assertRaises(publish.gateway.ToolError) as caught:
                publish.gateway.call_tool("oj_submit_code", {}, "local")
        self.assertEqual(caught.exception.details["rid"], "R42")

    def test_testdata_overwrite_retries_only_explicit_rate_limit(self):
        limited = publish.gateway.ToolError("rate limit", status=429)
        with patch.object(publish.gateway, "call_tool", side_effect=[limited, {"ok": True}]) as call, \
             patch.object(publish.time, "sleep") as sleep:
            self.assertEqual(publish.call("oj_upload_problem_testdata", {"overwrite": True}, "local"), {"ok": True})
            self.assertEqual(call.call_count, 2)
            sleep.assert_called_once_with(30)
        with patch.object(publish.gateway, "call_tool", side_effect=limited) as call:
            with self.assertRaises(publish.gateway.ToolError):
                publish.call("oj_create_problem", {}, "local")
            self.assertEqual(call.call_count, 1)

    def test_chapter_target_respects_date_and_direction(self):
        title = "2026年10月1日-暑期实习-非AI方向"
        publish.check_chapter_target(title, "2026-10-01", "nonai")
        with self.assertRaisesRegex(ValueError, "日期"):
            publish.check_chapter_target(title, "2026-10-02", "nonai")
        with self.assertRaisesRegex(ValueError, "方向"):
            publish.check_chapter_target(title, "2026-10-01", "ai")

    def test_core_protocol_rejects_corrupt_samples_and_sandbox_leaks(self):
        from authoring import core_io
        self.populate_example()
        data = self.job / "problem/data"
        protocol = json.loads(paper.read(data / "core_io.json"))
        self.assertEqual(len(core_io.check_files(data)), 3)
        protocol["samples"][0]["args"][0] = "missing-quotes"
        with self.assertRaises(ValueError):
            core_io.selftests(protocol)
        protocol["inputFormat"] = "lines"
        self.assertEqual(core_io.selftests(protocol)[0]["input"], "missing-quotes\n2")
        protocol["samples"][0]["expected"] = "**输出**"
        with self.assertRaisesRegex(ValueError, "Markdown"):
            core_io.selftests(protocol)
        config = data / "config.yaml"
        paper.write(config, paper.read(config).replace("user_extra_files:", "user_extra_files:\n  - std.py"))
        with self.assertRaisesRegex(ValueError, "user_extra_files"):
            core_io.check_files(data)

    def test_changed_image_is_rejected(self):
        self.populate_example()
        (self.job / "input/01.png").write_bytes(b"changed")
        self.assertIn("截图已改变", self.cli("finish", ok=False))

    def test_od_default_rewrite_is_level_two(self):
        import argparse
        args = argparse.Namespace(company="华为OD", mode=None, level=None, track=None,
                                  index=1, date="2026-12-02", scope="")
        self.assertEqual(paper.profile(args)["rewrite_level"], "2")

    def test_od_publication_uses_original_index_for_score(self):
        files = {"编程题面_原题.md": "# 题目内容"}
        for index, score in ((1, 100), (2, 100), (3, 200)):
            params = dict(company="华为 OD", index=index, solution_mode="leetcode", rewrite_level="0")
            for old in ("流水线", f"第{index}题-流水线", "流水线（100分）"):
                files["标题.txt"] = f"标题：{old}\n难度：3"
                self.assertEqual(publish.oj_format.publication(files, params)["title"], f"流水线（{score}分）")

    @patch.object(publish.diagram, "screens")
    @patch.object(publish.diagram, "bind", return_value={"sol_P0002.webp": ("窗口右移", b"sample", "")})
    def test_programming_upload_resume_and_readback(self, bind, screens):
        self.populate_example()
        self.cli("finish")
        receipt = self.job / "上传回执.json"
        params, files, _ = publish.checked(self.job)
        self.assertEqual(params["rewrite_level"], "0")
        for raw in ("", "未知", "0", "11", "2.5"):
            with self.subTest(difficulty=raw), self.assertRaisesRegex(ValueError, "难度"):
                publish.oj_format.publication({**files, "标题.txt": f"标题：测试\n难度：{raw}"}, params)
        state = {"statement": None, "solution": [], "testdata": {}, "visible": False,
                 "alg_tag": "滑动窗口,计数", "tag": ["滑动窗口", "计数"]}
        counts = {"create": 0, "solution": 0, "data": 0, "unhide": 0}

        def handler(method, payload, key):
            self.assertEqual(key, "cfk_local_fixture")
            if method == "tools/list":
                return {"tools": [{"name": name} for name in (
                    "oj_upload_problem_attachments", "oj_list_problem_attachments",
                    "oj_get_problem", "oj_create_problem", "oj_upload_problem_solution",
                    "oj_upload_problem_testdata", "oj_list_problem_ids", "oj_update_problem",
                    "oj_download_problem_zip", "oj_get_problems_with_solutions", "oj_get_problem_set")]}
            name, args = payload["name"], payload["arguments"]
            if name == "oj_list_problem_ids":
                return tool_result({"pids": ["P0001", "P0002"] if state["visible"] else ["P0001"]})
            if name == "oj_get_problems_with_solutions":
                self.assertEqual(args["pids"], ["P0002"])
                return tool_result({"data": [{"pid": "P0002", "title": state["title"], "difficulty": state["difficulty"],
                                              "hidden": state.get("reported_hidden", not state["visible"])}]})
            if name == "oj_get_problem_set":
                self.assertEqual(args["psid"], "hwod")
                return tool_result({"abbreviation": "hwod", "psid": "fixture-id", "dag": [
                    {"title": "2026年10月1日", "pids": state.get("chapter_pids", [])}]})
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
                state["title"] = args["title"]
                self.assertTrue(state["title"].endswith("（100分）"))
                state["difficulty"] = args["difficulty"]
                counts["create"] += 1
                state["statement"] = args["content"]
            if name == "oj_upload_problem_attachments":
                self.assertTrue(args["overwrite"])
                state["images"] = [f["name"] for f in args["files"]]
                return tool_result({"uploadedFiles": state["images"], "failedFiles": []})
            if name == "oj_list_problem_attachments":
                return tool_result({"files": state["images"]})
            if name == "oj_upload_problem_solution":
                self.assertIn("![窗口右移](file://sol_P0002.webp)", args["solution"])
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
            missing = self.root / "existing-only"
            shutil.copytree(self.job, missing)
            for kwargs in ({"pid": "P0002", "existing_only": True}, {}):
                with self.assertRaisesRegex(ValueError, "仅更新已有题"):
                    publish.publish(missing, "cfk_local_fixture", **kwargs)
            self.assertEqual(counts["create"], 0)
            with self.assertRaisesRegex(ValueError, "已有上传回执"):
                publish.publish(self.job, "cfk_local_fixture", stage_only=False)
            with self.assertRaisesRegex(publish.gateway.ToolError, "temporary"):
                publish.publish(self.job, "cfk_local_fixture", chapter="2026年10月1日")
            self.assertEqual(json.loads(paper.read(receipt))["phase"], "solution")
            state["testdata"]["obsolete.out"] = ""
            with self.assertRaisesRegex(ValueError, "obsolete.out"):
                publish.publish(self.job, "cfk_local_fixture")
            del state["testdata"]["obsolete.out"]
            for _ in range(2):
                staged = publish.publish(self.job, "cfk_local_fixture")
                self.assertEqual(staged["phase"], "staged")
                self.assertIs(staged["public"], False)
            with self.assertRaisesRegex(ValueError, "场次归属待核对"):
                publish.publish(self.job, "cfk_local_fixture", stage_only=False)
            self.assertEqual(counts["unhide"], 0)
            state["chapter_pids"] = ["P0001", "P0002"]
            before = receipt.read_bytes()
            with self.assertRaisesRegex(ValueError, "题序"):
                publish.publish(self.job, "cfk_local_fixture", stage_only=False)
            self.assertEqual(receipt.read_bytes(), before)
            state["chapter_pids"].reverse()
            title = state["title"]
            state["title"] = "第1题-旧名称"
            with self.assertRaisesRegex(ValueError, "题名回读"):
                publish.publish(self.job, "cfk_local_fixture", stage_only=False)
            self.assertEqual(counts["unhide"], 0)
            state["title"] = title
            with self.assertRaisesRegex(ValueError, "公开题号清单"):
                publish.publish(self.job, "cfk_local_fixture", stage_only=False)
            self.assertFalse(json.loads(paper.read(receipt)).get("public", False))
            self.assertEqual(publish.publish(self.job, "cfk_local_fixture")["phase"], "staged")
            self.assertEqual(counts["unhide"], 1)
            result = publish.publish(self.job, "cfk_local_fixture", stage_only=False)
            self.assertEqual(result["phase"], "verified")
            self.assertTrue(result["public"])
            self.assertEqual(result["readback"]["chapter"]["position"], 1)
            self.assertTrue({"core_io.json", "selftest.json", "std.py"} <= state["testdata"].keys())
            self.assertEqual(result["ai_tags"], "aligned")
            self.assertEqual(result["url"], "https://codefun2000.com/p/P0002")
            self.assertEqual(result["readback"]["testdata_files"],
                             sum(name.startswith("data/") and name != "data/README.md" for name in files))
            self.assertEqual(publish.publish(self.job, "cfk_local_fixture", stage_only=False)["phase"], "verified")
            state["reported_hidden"] = True
            with self.assertRaisesRegex(ValueError, "hidden"):
                publish.publish(self.job, "cfk_local_fixture", stage_only=False)
            del state["reported_hidden"]
            state["chapter_pids"].reverse()
            with self.assertRaisesRegex(ValueError, "题序已改变"):
                publish.publish(self.job, "cfk_local_fixture", stage_only=False)
            state["chapter_pids"].reverse()
            self.assertTrue(publish.publish(self.job, "cfk_local_fixture", stage_only=False)["public"])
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
        with patch.dict("os.environ", {"CF_API_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "回查公开状态"):
                xhs.generate([self.job], target)
        self.assertFalse(target.exists())
        with patch.dict("os.environ", {"CF_API_KEY": "fixture"}), patch.object(xhs, "require_public") as check, patch.object(xhs.xhs_copy, "online_tags", return_value=""):
            with self.assertRaisesRegex(ValueError, "实站截图"):
                xhs.generate([self.job], target)
            check.reset_mock()
            from PIL import Image
            import hashlib
            image_path = self.root / "capture.png"
            Image.new("RGB", (1080, 900)).save(image_path)
            manifest = self.root / "captures.json"
            paper.save_json(manifest, {"entry": xhs.HWOD, "date": json.loads((self.job / "task.json").read_text("utf-8"))["params"]["exam_date"], "images": [
                {"pid": result["pid"], "url": result["url"], "file": image_path.name, "tab": tab,
                 "sha256": hashlib.sha256(image_path.read_bytes()).hexdigest()} for tab in ("题目内容", "题解区")]})
            xhs.generate([self.job], target, manifest)
            check.assert_called_once_with("fixture", [result["pid"]])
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
                    "tag1": "机器学习", "tag2": "模型评估", "qid": 42}
        paper.save_json(problem / "选择题.json",
                        {"questions": [question], "statement": statement, "count": 1, "total_score": 6})
        pack = json.loads(paper.read(problem / "选择题.json"))
        for value, expected in ((None, True), (0, False), ("42", False), (42, True)):
            pack["questions"][0]["qid"] = value
            paper.save_json(problem / "选择题.json", pack)
            self.assertIs(paper.check_choice(problem)["ok"], expected)
        self.cli("lock")
        self.cli("finish")
        state = {"statement": "已存在的隐藏题面", "solution": [], "plan": [],
                 "question": None, "score": 6, "visible": False, "updates": 0}

        def handler(method, payload, key):
            if method == "tools/list":
                return {"tools": [{"name": name} for name in (
                    "oj_create_problem", "oj_get_problem", "oj_update_problem", "oj_publish_choice_paper",
                    "oj_get_choice_question", "oj_upload_problem_solution", "oj_list_problem_ids",
                    "oj_get_choice_banks", "oj_get_problems_with_solutions", "oj_get_problem_set",
                    "oj_update_problem_set")]}
            name, args = payload["name"], payload["arguments"]
            if name == "oj_get_problem_set":
                slug = args["psid"]
                nodes = ([{"_id": 1, "title": "2026年10月1日-AI方向", "pids": ["P99"]}]
                         if slug == "hw" else state.get("direction", []))
                return tool_result({"psid": slug, "abbreviation": slug, "dag": nodes})
            if name == "oj_update_problem_set":
                self.assertEqual(args["psid"], "hwai")
                state["direction"] = args["fields"]["dag"]
                return tool_result({"ok": True})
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
                return tool_result({"data": [{"pid": "P99", "content": state["statement"], "title": state.get("title"),
                                              "hidden": not state["visible"], "difficulty": state.get("difficulty", 5)}]})
            self.assertEqual(args["pid"], "P99")
            if name == "oj_get_problem":
                if args["view"] == "testdata":
                    return tool_result({"files": {"config.yaml": f"questions:\n  - qid: 42\n    # bank item\n    score: {state['score']}\n"}})
                if args["view"] == "statement":
                    return tool_result({"data": ""})
                if args["view"] == "solution" and not state["solution"]:
                    return tool_result({"status": 200,
                                        "details": {"message": "problem P99's admin solution not found"}}, True)
                return tool_result({"data": state[args["view"]]})
            if name in ("oj_create_problem", "oj_update_problem"):
                self.assertEqual(name, "oj_update_problem")
                if "content" in args:
                    self.assertNotIn("hidden", args)
                    self.assertEqual(args["title"], "第1题-选择题")
                    state["title"] = args["title"]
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
                self.assertEqual(args["questions"][0]["qid"], 42)
                self.assertEqual(args["questions"][0]["type"], "single")
                state["plan"].append((args["batchKey"], args.get("dryRun", False)))
                if not args.get("dryRun"):
                    state["question"] = args["questions"][0]
            elif name == "oj_upload_problem_solution":
                state["solution"].append({"content": args["solution"]})
                return tool_result("P99 solution upload success")
            return tool_result({"ok": True})

        with fake_gateway(handler), patch.dict(os.environ, CF_API_KEY="cfk_local_fixture"):
            run = subprocess.run([sys.executable, str(SCRIPT.with_name("publish.py")), "--job",
                                  str(self.job), "--target-url", "https://codefun2000.com/p/P99",
                                  "--bank", "local-bank", "--existing-only"],
                                 env={**os.environ, "PYTHONUTF8": "1"}, capture_output=True,
                                 encoding="utf-8", timeout=20)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            receipt = json.loads(paper.read(self.job / "上传回执.json"))
            self.assertEqual(receipt["readback"]["questions"], 1)
            self.assertEqual(receipt["readback"]["title"], "第1题-选择题")
            with self.assertRaisesRegex(ValueError, "题名回读"):
                publish.verify_published_title("P99", "第1题-选择题", {"title": "第一题-选择题"})
            self.assertEqual(receipt["phase"], "staged")
            self.assertIs(receipt["public"], False)
            self.assertFalse(state["visible"])
            self.assertEqual(receipt["url"], "https://codefun2000.com/p/P99")
            self.assertGreaterEqual(state["updates"], 1)
            self.assertEqual(state["plan"], [(receipt["batch"], True), (receipt["batch"], False)])
            released = publish.publish(self.job, "cfk_local_fixture", "P99", "local-bank", stage_only=False)
            self.assertTrue(released["public"])
            self.assertEqual(released["readback"]["direction_chapter"]["pids"], ["P99"])
            self.assertIn("待核对", paper.read(self.job / review.REPORT))
            self.assertEqual(receipt["readback"]["difficulty"], 5)
            for actual in (None, 0, 4):
                state["difficulty"] = actual
                with self.assertRaisesRegex(ValueError, "难度回读不符"):
                    publish.publish(self.job, "cfk_local_fixture", "P99", "local-bank", stage_only=False)
                self.assertEqual(json.loads(paper.read(self.job / "上传回执.json"))["phase"], "readback")
            state["difficulty"] = 5
            state["question"]["type"] = "multi"
            with self.assertRaisesRegex(ValueError, "题型回读不符"):
                publish.publish(self.job, "cfk_local_fixture", "P99", "local-bank", stage_only=False)
            state["question"]["type"] = "single"
            state["score"] = 5
            with self.assertRaisesRegex(ValueError, "分值回读不符"):
                publish.publish(self.job, "cfk_local_fixture", "P99", "local-bank", stage_only=False)
            self.assertEqual(json.loads(paper.read(self.job / "上传回执.json"))["phase"], "readback")

    def test_choice_bank_readback_matches_qids_and_rejects_missing_or_duplicate_items(self):
        def view(kind):
            self.assertEqual(kind, "testdata")
            return {"files": {"config.yaml": "questions:\n  - qid: 42\n    score: 6\n  - qid: 81\n    score: 12\n"}}

        first = {"content": "甲？", "options": ["甲", "乙"], "answer": ["A"], "solution": "解析一", "score": 6}
        second = {"content": "乙？", "options": ["甲", "乙"], "answer": ["A", "B"], "solution": "解析二", "score": 12}
        rows = [{**second, "qid": 81}, {"qid": 7}, {**first, "qid": 42}]
        tools = {"oj_get_choice_banks"}
        for items, error in ((rows, None), (rows[:-1], "qid 42.*未在"), (rows + [rows[-1]], "重复的 qid 42")):
            with self.subTest(error=error), patch.object(publish, "call", return_value={"questions": items}) as call:
                if error:
                    with self.assertRaisesRegex(ValueError, error):
                        publish.verify_choice(view, [first, second], "hw", "cfk_local_fixture", tools)
                else:
                    verified = publish.verify_choice(view, [first, second], "hw", "cfk_local_fixture", tools)
                    self.assertEqual(verified, {"questions": 2, "qids": [42, 81], "question_tool": "oj_get_choice_banks"})
                call.assert_called_once_with("oj_get_choice_banks", {"bankSlug": "hw", "includeQuestions": True},
                                             "cfk_local_fixture")
