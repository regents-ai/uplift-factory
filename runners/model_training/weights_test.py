"""Check local snapshot identity and serving with tiny files and no model."""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import serve
import weights


class SourceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name) / "models--example--base" / "snapshots" / ("a" * 40)
        self.folder.mkdir(parents=True)
        self.blobs = self.folder.parent.parent / "blobs"
        self.blobs.mkdir()
        self.repo = "example/base"
        self.model = {
            "revision": self.folder.name,
            "tensors_sha256": hashlib.sha256(b"tensors").hexdigest(),
            "renderer": "example",
            "parser": "example",
        }
        content = {
            "config.json": b"{}",
            "tokenizer.json": b'{"added_tokens":[{"id":2,"content":"<end>"}]}',
            "tokenizer_config.json": b'{"eos_token":"<end>"}',
            "special_tokens_map.json": b"{}",
            "chat_template.jinja": b"{{ messages }}",
            weights.GENERATION: b'{"temperature":1,"top_p":0.95,"eos_token_id":1}',
            weights.TENSORS: b"tensors",
        }
        for name, data in content.items():
            blob = self.blobs / hashlib.sha256(data).hexdigest()
            blob.write_bytes(data)
            (self.folder / name).symlink_to(blob)
        self.enterContext(patch.dict(weights.MODELS, {self.repo: self.model}, clear=True))
        self.enterContext(patch.object(weights, "snapshot", return_value=self.folder))

    def test_import_uses_the_verified_input_bytes(self):
        paths, proof = weights.source(self.repo)
        self.assertEqual((paths, proof), weights.verified_source(self.repo, proof))
        sent = []

        def request(_url, path, **options):
            if path == "/api/create":
                sent.append(json.loads(options["data"]))
                return io.BytesIO(b'{"status":"success"}')
            return io.BytesIO(b'{"models":[{"name":"uplift/baseline:job","digest":"served"}]}')

        with patch.object(serve, "upload") as upload, patch.object(serve, "request", side_effect=request):
            self.assertEqual("sha256:served", serve.serve("local", "uplift/baseline:job", paths, proof))
        self.assertEqual("uplift/baseline:job", sent[0]["model"])
        self.assertEqual(proof["files"][weights.TENSORS], sent[0]["files"][weights.TENSORS])
        upload.assert_any_call("local", proof["files"][weights.TENSORS], paths[weights.TENSORS])

    def test_does_not_train_on_a_different_snapshot_or_changed_inputs(self):
        paths, proof = weights.source(self.repo)
        for invalid in (None, dict(proof, repository="other/model"), dict(proof, revision="next")):
            with self.assertRaises(weights.NotHere):
                weights.verified_source(self.repo, invalid)
        paths["chat_template.jinja"].write_text("Changed after baseline")
        with self.assertRaisesRegex(weights.NotHere, "changed since the baseline"):
            weights.verified_source(self.repo, proof)

    def test_refuses_tampered_tensor_content(self):
        (self.folder / weights.TENSORS).write_bytes(b"changed tensors")
        with self.assertRaisesRegex(weights.NotHere, "SHA-256"):
            weights.source(self.repo)

    def test_resolves_the_shared_blob_cache_used_by_xet(self):
        local = (self.folder / weights.TENSORS).resolve()
        shared = self.folder.parents[2] / "blobs" / "ab" / ("ab" * 32)
        shared.parent.mkdir(parents=True)
        local.rename(shared)
        local.symlink_to(shared)
        paths, proof = weights.source(self.repo)
        self.assertEqual(shared.resolve(), paths[weights.TENSORS])
        self.assertEqual((paths, proof), weights.verified_source(self.repo, proof))

    def test_refuses_a_symlink_outside_the_snapshot_and_its_blobs(self):
        target = Path(self.temp.name) / "outside"
        target.write_text("private")
        config = self.folder / "config.json"
        config.unlink()
        config.symlink_to(target)
        with self.assertRaisesRegex(weights.NotHere, "unsafe path"):
            weights.source(self.repo)
