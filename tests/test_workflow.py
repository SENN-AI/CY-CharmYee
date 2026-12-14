from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import support  # noqa: F401  # must precede douyin_text: sets the runtime path and a guarded default workspace
from douyin_text import content, media, vault, workflow
from douyin_text.common import read_json, write_json
from support import WorkspaceCase


class WorkflowTests(WorkspaceCase):
    def test_bare_or_verb_containing_input_waits_without_external_work(self):
        task = workflow.plan(["转写 https://www.douyin.com/video/1234567890123456789"], self.root)
        self.assertEqual("needs_intent", task["status"])
        with patch.object(media, "discover") as discover:
            with self.assertRaisesRegex(ValueError, "先询问"):
                workflow.run(task["id"], self.root)
            discover.assert_not_called()
            self.assertFalse((self.root / 'outputs').exists())

    def test_link_list_handles_chinese_punctuation_and_rejects_other_hosts(self):
        path = self.root / "links.txt"
        path.write_text("分享 https://v.douyin.com/example/，好内容\nhttps://www.douyin.com/video/1234567890123456789\n", encoding="utf-8")
        self.assertEqual(2, len(media.inputs([str(path)])))
        with self.assertRaises(ValueError):
            media.inputs(["https://douyin.com.attacker.example/video/123"])

    def test_profile_requires_scope_and_dates_are_inclusive(self):
        task = workflow.plan(["https://www.douyin.com/user/example"], self.root)
        with self.assertRaisesRegex(ValueError, "范围"):
            workflow.confirm(task["id"], "transcribe", "只转写", root=self.root)
        jobs = [{"id": "pinned", "published": "2026-01-01T09:00:00+08:00"},
                {"id": "latest", "published": "2026-10-28T23:00:00+08:00"},
                {"id": "yesterday", "published": "2026-10-27T00:00:00+08:00"}]
        self.assertEqual("latest", media.select_jobs(jobs, {"latest": 1})[0]["id"])
        self.assertEqual(2, len(media.select_jobs(jobs, {"start": "2026-10-27", "end": "2026-10-28"})))
        with self.assertRaisesRegex(ValueError, "缺少发布时间"):
            media.select_jobs([{"id": "unknown"}], {"latest": 1})

    def test_real_ffmpeg_multichunk_outputs_reuse_and_srt_without_cloud_recall(self):
        task = self.recognize_run(self.task())
        self.assertEqual("awaiting_review", task["status"])
        item = task["results"][0]
        result = read_json(self.path(item["result"]))
        self.assertAlmostEqual(3.2, result["duration"], places=2)
        self.assertGreater(len(result["segments"]), 1)
        self.assertGreater(result["segments"][-1]["start"], 2.9)
        self.assertEqual(result["text"] + "\n", self.path(item["text"]).read_text(encoding="utf-8"))
        self.assertTrue(self.path(item["markdown"]).read_text(encoding="utf-8").endswith(result["text"] + "\n"))
        second = self.task()
        reused = workflow.run(second["id"], self.root)
        self.assertEqual("reused", reused["results"][0]["status"])
        srt = workflow.export_srt(second["id"], self.root)
        self.assertIn("00:00:03,", Path(srt[0]).read_text(encoding="utf-8"))

    def test_analysis_waits_for_review_and_original_cannot_be_reused(self):
        task = self.recognize_run(self.task("analyze"))
        self.assertEqual("awaiting_review", task["status"])
        analysis = self.root / "runs" / task["id"] / "analysis.md"
        analysis.write_text("# 分析\n独立分析稿", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "等待分析稿"):
            workflow.finish_analysis(task["id"], analysis, self.root)
        task = self.register_review(task)
        self.assertEqual("awaiting_analysis", task["status"])
        with self.assertRaisesRegex(ValueError, "分别保存"):
            workflow.finish_analysis(task["id"], self.path(task["results"][0]["markdown"]), self.root)
        self.assertEqual("completed", workflow.finish_analysis(task["id"], analysis, self.root)["status"])

    def test_plain_transcription_cannot_enter_vault_and_ingest_stages_archives_byte_for_byte(self):
        plain = self.recognize_run(self.task())
        with self.assertRaisesRegex(ValueError, "未选择入库"):
            vault.publication_plan(plain, self.root)
        task = self.recognize_run(self.task("ingest", category="benchmark"))
        with self.assertRaisesRegex(ValueError, "archive"):
            vault.publication_plan(task, self.root)
        self.register_review(task)
        task = content.archive(task["id"], self.root)
        manifest_path, manifest = vault.prepare(task, self.root, staging_root=self.parent / "staging")
        self.assertEqual(["source_archive", "reviewed_source"], [x["role"] for x in task["archive"]["files"]])
        for entry, archived in zip(manifest["files"], task["archive"]["files"]):
            self.assertTrue(entry["target"].startswith("素材/对标/"))
            self.assertEqual(self.path(archived["file"]).read_bytes(), (manifest_path.parent / entry["source"]).read_bytes())
        original = read_json(self.path(task["results"][0]["result"]))["text"]
        self.assertIn(original, self.path(task["archive"]["files"][0]["file"]).read_text(encoding="utf-8"))
        self.assertFalse((self.parent / "vault").exists())
        with self.assertRaisesRegex(ValueError, "只授权原稿入库"):
            vault.prepare(task, self.root, pages=[{"file": self.wav, "target": "知识库/a.md"}],
                          staging_root=self.parent / "staging")

    def test_modified_original_is_not_overwritten_or_rebilled(self):
        task = self.recognize_run(self.task())
        raw = self.path(task["results"][0]["markdown"])
        raw.write_text("用户编辑", encoding="utf-8")
        second = workflow.run(self.task()["id"], self.root)
        self.assertEqual("incomplete", second["status"])
        self.assertEqual("用户编辑", raw.read_text(encoding="utf-8"))

    def test_timed_out_compile_retries_the_same_frozen_manifest(self):
        task = self.recognize_run(self.task("compile"))
        self.register_review(task)
        task = content.archive(task["id"], self.root)
        self.assertEqual("awaiting_compile", task["status"])
        assistant = self.parent / "assistant"
        write_json(assistant / "config.json", {"stage": "production", "ownership": {"knowledge": True},
                   "collection_start": "2026-10-28", "production_vault": str(self.parent / "vault")})
        page = self.root / "page.md"
        page.write_text("隔离模拟页，实际 frontmatter 由现有发布入口验证", encoding="utf-8")
        with patch.object(vault.subprocess, "run", side_effect=subprocess.TimeoutExpired("test", 300)):
            unknown = vault.publish(task["id"], self.root, pages=[{"file": page,
                         "target": "知识库/测试.md", "expected_sha256": None}])
        self.assertEqual("publication_unknown", unknown["status"])
        original_hash = unknown["publication"]["manifest_sha256"]
        response = SimpleNamespace(returncode=0, stdout=b'{"status":"already_published"}', stderr=b"")
        with patch.object(vault.subprocess, "run", return_value=response):
            resumed = vault.publish(task["id"], self.root)
        self.assertEqual("published", resumed["status"])
        self.assertEqual(original_hash, resumed["publication"]["manifest_sha256"])
