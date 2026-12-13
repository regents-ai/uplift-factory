#!/usr/bin/env python3
"""Unit tests for unified target-profile batch evaluation (Colab Transformers & Frontier APIs)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import target_eval as te  # noqa: E402


class TestTargetEval(unittest.TestCase):
    def test_frontier_api_anthropic_gemini_openai_wire_formats(self):
        seen: list[tuple[str, dict, dict]] = []

        def fake_post(url, headers, body, **_kw):
            seen.append((url, headers, body))
            if "anthropic" in url:
                return {
                    "model": "claude-opus-5-5",
                    "content": [{"type": "text", "text": "P0-PAGE"}],
                    "usage": {"input_tokens": 111, "output_tokens": 3},
                }
            if "generativelanguage" in url:
                return {
                    "modelVersion": "gemini-4-neon",
                    "candidates": [{"content": {"parts": [{"text": "P1-ONCALL"}]}}],
                    "usageMetadata": {"promptTokenCount": 95, "candidatesTokenCount": 4},
                }
            return {
                "model": "openai/gpt-5",
                "choices": [{"message": {"content": "IGNORE-MAINT"}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 3},
            }

        with mock.patch.object(te, "_http_post_json", side_effect=fake_post):
            a = te.call_frontier_api(
                provider="anthropic",
                model="claude-opus-5-5",
                api_key="test-key-a",
                system_prompt="Route alerts",
                user_prompt="data_loss_risk=true",
                temperature=0.7,
            )
            g = te.call_frontier_api(
                provider="gemini",
                model="gemini-4-neon",
                api_key="test-key-g",
                system_prompt="Route alerts",
                user_prompt="error_rate=8%",
                temperature=0.7,
            )
            o = te.call_frontier_api(
                provider="openrouter",
                model="openai/gpt-5",
                api_key="test-key-o",
                system_prompt="Route alerts",
                user_prompt="active_maintenance=true",
                temperature=0.0,
            )

        self.assertEqual(a["reply"], "P0-PAGE")
        self.assertEqual(a["prompt_tokens"], 111)
        self.assertEqual(seen[0][1]["x-api-key"], "test-key-a")
        self.assertEqual(seen[0][2]["system"], "Route alerts")

        self.assertEqual(g["reply"], "P1-ONCALL")
        self.assertEqual(g["completion_tokens"], 4)
        self.assertIn("models/gemini-4-neon:generateContent", seen[1][0])
        self.assertEqual(seen[1][1]["x-goog-api-key"], "test-key-g")

        self.assertEqual(o["reply"], "IGNORE-MAINT")
        self.assertEqual(seen[2][1]["Authorization"], "Bearer test-key-o")
        self.assertEqual(seen[2][2]["messages"][0]["role"], "system")

    def test_frontier_batch_runs_independent_repeats_and_scores_arms(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            orig_skill = p / "orig.md"
            cand_skill = p / "cand.md"
            orig_skill.write_text("---\nname: r\ndescription: d\n---\nOrig\n")
            cand_skill.write_text("---\nname: r\ndescription: d\n---\nCand\n")

            spec = {
                "set_name": "final",
                "repeats": 2,
                "cases": [
                    {"id": "c1", "prompt": "alert 1", "answer": "P0-PAGE"},
                    {"id": "c2", "prompt": "alert 2", "answer": "IGNORE-MAINT"},
                ],
                "arms": [
                    {"name": "original", "model": "claude-opus-5-5", "skill_path": str(orig_skill)},
                    {"name": "colab", "model": "claude-opus-5-5", "skill_path": str(cand_skill)},
                ],
                "target_profile": {
                    "engine": "frontier_api",
                    "model_label": "claude-opus-5-5",
                    "api_provider": "anthropic",
                    "api_model": "claude-opus-5-5",
                    "api_key_env": "TEST_ANTHROPIC_KEY_UNIT",
                    "certify_temperature": 0.7,
                    "top_p": 0.9,
                    "max_new_tokens": 128,
                },
            }

            calls = []

            def fake_call(**kw):
                calls.append(kw)
                if "Cand" in (kw["system_prompt"] or ""):
                    reply = "P0-PAGE" if "alert 1" in kw["user_prompt"] else "IGNORE-MAINT"
                else:
                    reply = "P2-TRIAGE"
                return {"reply": reply, "prompt_tokens": 50, "completion_tokens": 3, "provider_model": "claude-opus-5-5"}

            with (
                mock.patch.dict(os.environ, {"TEST_ANTHROPIC_KEY_UNIT": "dummy-token"}),
                mock.patch.object(te, "call_frontier_api", side_effect=fake_call),
            ):
                res = te.run_batch(spec)

            # 2 arms * 2 cases * 2 independent repeats = 8 real API calls
            self.assertEqual(len(calls), 8)
            self.assertTrue(all(c["temperature"] == 0.7 for c in calls))
            self.assertEqual(res["engine"], "frontier_api")
            self.assertEqual(res["weights"], "api:anthropic/claude-opus-5-5")
            orig_solved = sum(1 for a in res["attempts"] if a["arm"] == "original" and a["solved"])
            cand_solved = sum(1 for a in res["attempts"] if a["arm"] == "colab" and a["solved"])
            self.assertEqual(orig_solved, 0)
            self.assertEqual(cand_solved, 4)

    def test_colab_batch_always_stops_vm_and_returns_hf_weights_tag(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            orig_cwd = os.getcwd()
            os.chdir(p)
            try:
                skill = p / "SKILL.md"
                skill.write_text("---\nname: r\ndescription: d\n---\nRules\n")
                spec = {
                    "step_id": "step-12345678",
                    "set_name": "selection",
                    "repeats": 2,
                    "gpu": "L4",
                    "policy": {"work_seconds": 600},
                    "cases": [{"id": "c1", "prompt": "p1", "answer": "P0-PAGE"}],
                    "arms": [{"name": "original", "model": "Qwen/Qwen3-8B", "skill_path": str(skill)}],
                    "target_profile": {
                        "engine": "transformers",
                        "hf_model": "Qwen/Qwen3-8B",
                        "revision": "b968826d9c46dd6066d109eabc6255188de91218",
                        "required_gpu": "L4",
                        "certify_temperature": 0.7,
                        "certify_top_p": 0.8,
                        "max_new_tokens": 128,
                    },
                }

                fake_attempts = [
                    {
                        "case_set": "selection",
                        "case_id": "c1",
                        "arm": "original",
                        "repeat": r,
                        "answer": "P0-PAGE",
                        "reply": "P0-PAGE",
                        "reward": 1.0,
                        "solved": True,
                        "prompt_tokens": 40,
                        "completion_tokens": 3,
                        "weights": "hf:Qwen/Qwen3-8B@b968826d9c46dd6066d109eabc6255188de91218",
                        "started_at": "2026-12-10T00:00:00+00:00",
                        "finished_at": "2026-12-10T00:00:01+00:00",
                    }
                    for r in (1, 2)
                ]

                def fake_run_colab(args, **_kw):
                    if args[0] == "new":
                        return subprocess.CompletedProcess(["colab"], 0, stdout="ok\n", stderr="")
                    if args[0] == "exec":
                        if "WATCHDOG" in (_kw.get("input_text") or ""):
                            return subprocess.CompletedProcess(["colab"], 0, stdout="TARGET_EVAL_WATCHDOG_ARMED\n", stderr="")
                        return subprocess.CompletedProcess(
                            ["colab"],
                            0,
                            stdout="TARGET_EVAL_RESULT=" + json.dumps({"attempts": fake_attempts}) + "\n",
                            stderr="",
                        )
                    if args[0] == "stop":
                        return subprocess.CompletedProcess(["colab"], 0, stdout="[colab] Session terminated.\n", stderr="")
                    raise AssertionError(args)

                with (
                    mock.patch.object(te, "run_colab", side_effect=fake_run_colab) as mock_rc,
                    mock.patch.object(te, "session_clock", return_value=("boot-1", lambda: 100.0)),
                ):
                    res = te.run_batch(spec)

                self.assertEqual(res["engine"], "colab_transformers")
                self.assertEqual(res["weights"], "hf:Qwen/Qwen3-8B@b968826d9c46dd6066d109eabc6255188de91218")
                self.assertEqual(len(res["attempts"]), 2)
                self.assertTrue(res["session"]["stop_confirmed"])
                self.assertEqual(mock_rc.call_args_list[-1][0][0][0], "stop")
            finally:
                os.chdir(orig_cwd)


if __name__ == "__main__":
    unittest.main()
