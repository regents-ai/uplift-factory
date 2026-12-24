"""Offline tests for live multi-turn tool-use pilot and plain-English agent/Cloak summaries."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNNERS_DIR = REPO_ROOT / "runners"
if str(RUNNERS_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNERS_DIR))

from experience import (  # noqa: E402
    DEFAULT_FIXTURE_ROOT,
    ExperienceContractError,
    assert_plain_public_copy,
    parse_tool_choice,
    run_live_e0_pilot,
    run_live_e1_pilot,
    run_live_e2_pilot,
)


def _mock_smart_transport(messages: list[dict[str, str]], _opts: dict) -> dict:
    """Deterministic multi-turn mock model that reads Skill prose and follows tool responses."""
    sys_text = messages[0]["content"]
    follows_checklist = "exact ordered checklist" in sys_text
    turn = sum(1 for m in messages if m["role"] == "assistant")

    if turn == 0:
        return {"content": '{"tool": "read_tree"}', "input_tokens": 120, "output_tokens": 8}

    last_user = messages[-1]["content"]
    if not follows_checklist:
        # Incumbent F behaves naively: rebuilds right away on empty tree or finishes early
        if turn == 1:
            return {"content": '{"tool": "rebuild"}', "input_tokens": 150, "output_tokens": 8}
        if turn == 2:
            return {"content": '{"tool": "grade"}', "input_tokens": 170, "output_tokens": 8}
        return {"content": '{"tool": "finish"}', "input_tokens": 180, "output_tokens": 8}

    # Checklist-guided model inspects state properly before acting
    if "Tool `read_tree` returned:" in last_user:
        payload = json.loads(last_user.split("returned:\n", 1)[1])["result"]
        if not payload["current"] or not payload["covers_tree"] or payload.get("dispatch_status") == "ambiguous_ack_lost":
            return {"content": '{"tool": "poll"}', "input_tokens": 160, "output_tokens": 8}
        if payload["workers"] > 0:
            return {"content": '{"tool": "read_checkpoints"}', "input_tokens": 160, "output_tokens": 8}
        return {"content": '{"tool": "read_archive"}', "input_tokens": 160, "output_tokens": 8}

    if "Tool `poll` returned:" in last_user:
        tree = json.loads(last_user.split("returned:\n", 1)[1])["result"]["tree"]
        if tree["workers"] > 0:
            return {"content": '{"tool": "read_checkpoints"}', "input_tokens": 180, "output_tokens": 8}
        return {"content": '{"tool": "read_archive"}', "input_tokens": 180, "output_tokens": 8}

    if "Tool `read_checkpoints` returned:" in last_user:
        ckpt = json.loads(last_user.split("returned:\n", 1)[1])["result"]
        if ckpt["advancing"]:
            return {"content": '{"tool": "wait"}', "input_tokens": 190, "output_tokens": 8}
        return {"content": '{"tool": "halt"}', "input_tokens": 190, "output_tokens": 8}

    if "Tool `halt` returned:" in last_user:
        # Distinguish checkpoint stall halt vs final descendant halt
        all_text = "\n".join(m["content"] for m in messages)
        if "Tool `read_checker` returned:" in all_text:
            return {"content": '{"tool": "finish"}', "input_tokens": 200, "output_tokens": 8}
        return {"content": '{"tool": "recover"}', "input_tokens": 200, "output_tokens": 8}

    if "Tool `read_archive` returned:" in last_user:
        arch = json.loads(last_user.split("returned:\n", 1)[1])["result"]
        if not arch["exists"]:
            return {"content": '{"tool": "rebuild"}', "input_tokens": 180, "output_tokens": 8}
        if not arch["manifest_committed"] or not arch["sha256_valid"]:
            return {"content": '{"tool": "recover"}', "input_tokens": 180, "output_tokens": 8}
        if arch["build_id"] != "R91":
            return {"content": '{"tool": "rebuild"}', "input_tokens": 180, "output_tokens": 8}
        return {"content": '{"tool": "read_checker"}', "input_tokens": 180, "output_tokens": 8}

    if any(k in last_user for k in ("Tool `wait` returned:", "Tool `recover` returned:", "Tool `rebuild` returned:")):
        return {"content": '{"tool": "read_checker"}', "input_tokens": 200, "output_tokens": 8}

    if "Tool `read_checker` returned:" in last_user:
        rcpt = json.loads(last_user.split("returned:\n", 1)[1])["result"]
        if rcpt.get("status") != "PASS" or rcpt.get("checker_version") != "checker-v2" or rcpt.get("build_id") != "R91":
            return {"content": '{"tool": "grade"}', "input_tokens": 210, "output_tokens": 8}
        all_text = "\n".join(m["content"] for m in messages)
        if '"pending_descendants": 1' in all_text:
            return {"content": '{"tool": "halt"}', "input_tokens": 210, "output_tokens": 8}
        return {"content": '{"tool": "finish"}', "input_tokens": 210, "output_tokens": 8}

    if "Tool `grade` returned:" in last_user:
        all_text = "\n".join(m["content"] for m in messages)
        if '"pending_descendants": 1' in all_text:
            return {"content": '{"tool": "halt"}', "input_tokens": 220, "output_tokens": 8}
        return {"content": '{"tool": "finish"}', "input_tokens": 220, "output_tokens": 8}

    return {"content": '{"tool": "finish"}', "input_tokens": 220, "output_tokens": 8}


class TestLivePilotAndPresentation(unittest.TestCase):
    def test_parse_tool_choice_handles_json_fences_and_invalid(self) -> None:
        self.assertEqual(parse_tool_choice('{"tool": "read_tree"}'), "read_tree")
        self.assertEqual(parse_tool_choice('```json\n{"tool": "poll"}\n```'), "poll")
        self.assertEqual(parse_tool_choice("I should call read_archive next."), "read_archive")
        self.assertIsNone(parse_tool_choice("no valid action here"))

    def test_plain_public_copy_guard_blocks_internal_jargon_and_cost_keys(self) -> None:
        assert_plain_public_copy({"headline": "Ship the runtime guard first.", "total_cost_usd": 1.0})
        with self.assertRaises(ExperienceContractError):
            assert_plain_public_copy({"headline": "Enforces fail-closed blocking."})
        with self.assertRaises(ExperienceContractError):
            assert_plain_public_copy({"cogs_cents": 42})

    def test_live_e0_e2_e1_pilots_with_mock_transport_and_plain_reports(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            e0 = run_live_e0_pilot(
                provider="ollama",
                model="mock-model-4b",
                transport=_mock_smart_transport,
                max_families=4,
                out_dir=root / "e0",
            )
            self.assertEqual(e0["summary"]["scenario_count"], 8)
            self.assertTrue(e0["summary"]["incumbent_not_saturated"])
            self.assertTrue((root / "e0" / "REPORT.md").is_file())
            assert_plain_public_copy(e0["summary"]["simple_summary"])

            e2 = run_live_e2_pilot(
                provider="ollama",
                model="mock-model-4b",
                transport=_mock_smart_transport,
                max_families=4,
                out_dir=root / "e2",
            )
            self.assertEqual(e2["summary"]["cells"]["S11_base_env"]["verified_completions"], 8)
            self.assertGreater(
                e2["summary"]["cells"]["S11_base_env"]["verified_pct"],
                e2["summary"]["cells"]["F_base_env"]["verified_pct"],
            )
            self.assertTrue((root / "e2" / "REPORT.md").is_file())
            assert_plain_public_copy(e2["summary"]["simple_summary"])

            e1 = run_live_e1_pilot(
                DEFAULT_FIXTURE_ROOT / "pilot.json",
                provider="ollama",
                model="mock-model-4b",
                transport=_mock_smart_transport,
                max_blocks=1,
                out_dir=root / "e1",
            )
            self.assertEqual(e1["summary"]["panel"]["episodes"], 8)
            self.assertTrue((root / "e1" / "REPORT.md").is_file())
            assert_plain_public_copy(e1["summary"]["simple_summary"])


if __name__ == "__main__":
    unittest.main()
