"""Local checkpoints and an append-only event log for one question."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid


LOG = "过程日志.jsonl"
SNAPSHOTS = "检查点"
ROOT_FILES = ("task.json", "转录要求.md", "制作要求.md", "视觉草稿.md", "原稿.sha256",
              "校验.json", "题包.zip")
FOLDERS = ("input", "ref", "problem")


@contextmanager
def job_lock(job):
    with (job / "流程.lock").open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("本题已有命令在运行，请等待本次处理结束。") from error
        yield


def record(job, stage, result, **details):
    event = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "stage": stage, "result": result, **details}
    with (job / LOG).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def copy_question(source, dest):
    for name in ROOT_FILES:
        if (source / name).is_file():
            shutil.copy2(source / name, dest / name)
    for name in FOLDERS:
        if (source / name).is_dir():
            shutil.copytree(source / name, dest / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def checkpoint(job, stage, note=""):
    root = job / SNAPSHOTS
    root.mkdir(exist_ok=True)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8]
    with tempfile.TemporaryDirectory(dir=root) as temp:
        draft = Path(temp) / "question"
        draft.mkdir()
        copy_question(job, draft)
        draft.rename(root / name)
    record(job, stage, "checkpoint", checkpoint=name, note=note)
    return name


def invalidate(job):
    for name in ("题包.zip", "校验.json", "选择题正确答案.md"):
        (job / name).unlink(missing_ok=True)


def reopen(job):
    if (job / "上传回执.json").exists():
        raise ValueError("已有上传回执。请先检查回执，必要时从检查点恢复到新目录。")
    if not (job / "原稿.sha256").is_file():
        raise ValueError("当前原稿尚未锁定，可直接编辑。")
    name = checkpoint(job, "reopen", "解锁前备份")
    invalidate(job)
    (job / "原稿.sha256").unlink()
    record(job, "reopen", "ok", checkpoint=name)
    return name


def restore(job, name, target):
    if not re.fullmatch(r"\d{8}T\d{12}Z-[0-9a-f]{8}", name):
        raise ValueError("请使用 history 中的完整检查点编号。")
    if target.is_relative_to(job):
        raise ValueError("恢复目标须在原题目录之外。")
    source = job / SNAPSHOTS / name
    if not source.is_dir() or target.exists():
        raise ValueError("检查点不存在，或恢复目标目录已存在。")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        draft = Path(temp) / "question"
        draft.mkdir()
        copy_question(source, draft)
        invalidate(draft)
        record(draft, "restore", "ok", source=str(job.resolve()), checkpoint=name)
        draft.rename(target)
