"""Model-free checks for generation and command feedback."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import generate_csv
import multi_turn
import tasks
from harbor.models.task.config import TaskConfig
from no_network_docker import Refused
from trials import host_settings_problem, task_files

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "environments" / "generated-csv"
IMAGE = "python@sha256:" + "0" * 64


class GenerationTest(unittest.TestCase):
    def test_generated_tasks_load_and_pass_the_existing_offline_harbor_check(self):
        with tempfile.TemporaryDirectory() as dir:
            output = Path(dir) / "tasks"
            generated = generate_csv.generate(SAMPLE, IMAGE, 3, output)
            check = tasks.check(output, 3)
            self.assertTrue(check["usable"], check["findings"])
            self.assertEqual(check["usable_tasks"], generated["tasks"])
            solve = (output / "dedupe-by-key" / "solution" / "solve.sh").read_text()
            self.assertIn("orchard,monthly", solve)
            self.assertNotIn("orchard,annual", solve)

    def test_rejects_bad_cases_before_writing_any_task(self):
        with tempfile.TemporaryDirectory() as dir:
            source = Path(dir) / "source"
            output = Path(dir) / "tasks"
            shutil.copytree(SAMPLE, source)
            with self.assertRaises(generate_csv.Refused):
                generate_csv.generate(source, "python:latest", 3, output)
            with self.assertRaises(generate_csv.Refused):
                generate_csv.generate(source, IMAGE, 4, output)
            case_list = source / "environment-cases.json"
            cases = json.loads(case_list.read_text())
            cases["cases"][0]["file"] = "../orders.csv"
            case_list.write_text(json.dumps(cases))
            with self.assertRaises(generate_csv.Refused):
                generate_csv.generate(source, IMAGE, 3, output)
            self.assertFalse(output.exists())

    def test_task_file_proof_detects_changes_and_refuses_links(self):
        with tempfile.TemporaryDirectory() as dir:
            folder = Path(dir) / "task"
            shutil.copytree(SAMPLE, folder)
            before = task_files(folder)
            self.assertIn("environment-cases.json", before)
            (folder / "environment-cases.json").write_text("{}")
            self.assertNotEqual(task_files(folder), before)
            (folder / "link").symlink_to(folder / "examples", target_is_directory=True)
            with self.assertRaises(Refused):
                task_files(folder)

    def test_host_settings_are_unsupported(self):
        self.assertIsNone(host_settings_problem(TaskConfig()))
        for setting in (
            {"environment": {"env": {"TASK_SETTING": "example"}}},
            {"verifier": {"env": {"TASK_SETTING": "example"}}},
            {"solution": {"env": {"TASK_SETTING": "example"}}},
            {"artifacts": ["example.txt"]},
        ):
            with self.subTest(setting=setting):
                self.assertIsNotNone(host_settings_problem(TaskConfig.model_validate(setting)))


class Container:
    """The shell stays in the environment. This double observes the same boundary."""

    def __init__(self):
        self.scripts = []
        self.commands = []
        self.upload_sources = []

    async def upload_file(self, source, target):
        self.scripts.append((Path(source).read_text(), target))
        self.upload_sources.append(Path(source))

    async def exec(self, command, **options):
        self.commands.append((command, options))
        return SimpleNamespace(return_code=0, stdout="example feedback", stderr="")


class MultiTurnTest(unittest.IsolatedAsyncioTestCase):
    def test_model_service_is_local_without_credentials_or_redirect_paths(self):
        for address in ("http://localhost:11434", "http://127.0.0.1:11434", "http://[::1]:11434"):
            self.assertTrue(multi_turn.is_loopback(address))
        for address in (
            "http://example.com:11434",
            "http://127.0.0.1@elsewhere.example",
            "http://127.0.0.1:11434/elsewhere",
            "http://[::1",
        ):
            self.assertFalse(multi_turn.is_loopback(address))

    async def test_model_receives_output_and_can_act_on_it_in_the_same_trial(self):
        with tempfile.TemporaryDirectory() as dir:
            path = Path(dir)
            container = Container()
            replies = iter(
                ['{"script":"cat input.csv"}', '{"script":"cp input.csv result.csv"}', '{"done":true}']
            )
            calls = []

            def fake_ask(_address, _model, messages):
                calls.append(list(messages))
                return next(replies)

            agent = multi_turn.MultiTurn(logs_dir=path, ollama="http://127.0.0.1:9", model_name="fake")
            with patch.object(multi_turn, "ask", fake_ask):
                await agent.run("Work on these rows.", container, None)

            self.assertEqual(len(calls), 3)
            self.assertIn("example feedback", calls[1][-1]["content"])
            self.assertEqual([script for script, _path in container.scripts], ["cat input.csv", "cp input.csv result.csv"])
            self.assertEqual(len(container.commands), 2)
            self.assertEqual(container.commands[0][1]["timeout_sec"], 30)
            self.assertEqual(list(path.iterdir()), [])
            self.assertFalse(any(upload.is_relative_to(path) for upload in container.upload_sources))
            self.assertFalse(any(upload.parent.exists() for upload in container.upload_sources))

    async def test_invalid_replies_cannot_run_a_script_or_exceed_the_turn_limit(self):
        with tempfile.TemporaryDirectory() as dir:
            container = Container()
            agent = multi_turn.MultiTurn(logs_dir=Path(dir), ollama="http://127.0.0.1:9", model_name="fake")
            with patch.object(multi_turn, "ask", return_value='{"script":"ls","done":true}') as ask:
                await agent.run("Work on these rows.", container, None)

            self.assertEqual(ask.call_count, multi_turn.MAX_TURNS)
            self.assertEqual(container.commands, [])
            self.assertEqual(container.scripts, [])
