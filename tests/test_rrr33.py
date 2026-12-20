"""Received controls for RRR-33, including signal loss after the MFSK segment."""
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from PIL import Image

from grampy.api import DecodeConfig, decode_iq
from tests.suites import data_test


KNOXVILLE = "wrmi-20261220T024506Z-5850000"
HUDSON = "wrmi-20261220T025420Z-5850000"
ROOT = Path(__file__).resolve().parent


class ReceivedSidebands(unittest.TestCase):
    def setUp(self):
        manifest = json.loads((ROOT / "fixtures/sidecar-v1.json").read_bytes())
        self.inventory = {row["path"]: row for row in manifest["files"]}
        self.samples = Path(os.environ.get("GRAMPY_TEST_SAMPLES", ROOT / "samples"))
        reference = self.checked("regression-expectations/rrr33/Knoxville.txt")
        self.rows = [row for row in reference.read_bytes().splitlines() if b" - " in row]
        self.assertEqual(len(self.rows), 15)

    def checked(self, name):
        path = self.samples / name
        expected = self.inventory[name]
        self.assertEqual(path.stat().st_size, expected["bytes"], name)
        with path.open("rb") as stream:
            self.assertEqual(hashlib.file_digest(stream, "sha256").hexdigest(),
                             expected["sha256"], name)
        return path

    def replay(self, capture, **interval):
        prefix = f"received-corpus/sources/{capture}/capture.sigmf-"
        with TemporaryDirectory() as output:
            manifest = decode_iq(
                meta_path=self.checked(prefix + "meta"),
                data_path=self.checked(prefix + "data"),
                config=DecodeConfig(),
                artifact_dir=Path(output) / "artifacts",
                artifact_path_prefix="artifacts",
                **interval,
            )
            self.assertEqual(manifest["status"], "complete")
            carrier = manifest["decoder"]["am_carrier_estimation"]
            self.assertEqual(carrier["effective_text_sideband_mode"], "soft_sum")
            self.assertEqual(len(manifest["pictures"]), 1)
            picture = manifest["pictures"][0]
            self.assertEqual(picture["mode"], "MFSK64")
            self.assertTrue(picture["complete"])
            artifact = next(
                a for a in manifest["artifacts"] if a["id"] == picture["raster_artifact"]
            )
            with Image.open(Path(output) / artifact["path"]) as image:
                raster = np.array(image, dtype=float)
            self.assertEqual(raster.shape, (146, 275, 3))
        if capture == KNOXVILLE:
            reference = self.checked("regression-expectations/rrr33/Knoxville-FM.png")
            with Image.open(reference) as image:
                fm = np.array(image, dtype=float)
            self.assertEqual(raster.shape, fm.shape)
            self.assertLess(np.mean(np.abs(raster - fm)), 15.0)
        return manifest

    def check_playlist(self, manifest):
        # Compare UTF-8 bytes including flags and row order, ignoring CRLF differences.
        octets = bytes(manifest["text_summary"]["octets"]).replace(b"\r", b"")
        self.assertTrue(
            b"\n".join(self.rows) in octets,
            f"{sum(row in octets for row in self.rows)}/15 exact rows or wrong order",
        )

    @data_test("received")
    def test_full_knoxville_preserves_playlist_after_late_signal_loss(self):
        manifest = self.replay(KNOXVILLE)
        self.check_playlist(manifest)
        epochs = {epoch["id"]: epoch for epoch in manifest["text_epochs"]}
        recovered = [
            event for event in manifest["text_events"]
            if epochs[event["provenance"]["text_epoch"]]["start_evidence"] == "signal_recovered"
        ]
        self.assertTrue(recovered)
        for event in recovered:
            epoch = epochs[event["provenance"]["text_epoch"]]
            self.assertGreaterEqual(event["wire_interval"]["start"], epoch["interval"]["start"])
            self.assertLessEqual(event["recognized_at_input_sample"], epoch["interval"]["stop"])

    @data_test("received")
    def test_knoxville_mfsk_interval(self):
        manifest = self.replay(KNOXVILLE, start_sample=554 * 16000, stop_sample=697 * 16000)
        self.check_playlist(manifest)

    @data_test("received")
    def test_hudson_valley_diversity(self):
        manifest = self.replay(HUDSON)
        octets = bytes(manifest["text_summary"]["octets"])
        # The weaker receiver has a flag error in the short replay.
        self.assertEqual(sum(row.rsplit(b" - ", 1)[1] in octets for row in self.rows), 15)
