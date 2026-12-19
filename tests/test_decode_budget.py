"""Resource planning and bounded buffers, using only generated data."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from grampy.api import DecodeConfig
from grampy.cli import main
from grampy.decode_budget import available_cpus, plan_decode
from grampy.sigmf import SigmfRecording
from grampy.text_decode import _tone_bank


class DecodeBudgetTests(unittest.TestCase):
    def test_unbudgeted_identity_and_validation(self):
        default = DecodeConfig().to_dict()
        self.assertNotIn("memory_budget_mb", default)
        self.assertNotIn("cpu_budget_percent", default)
        for value in (True, 1.5, 0, -1, "512"):
            with self.subTest(memory=value), self.assertRaises(ValueError):
                DecodeConfig(memory_budget_mb=value)
        for value in (False, 0, -5, 101, float("nan"), float("inf"), "50"):
            with self.subTest(cpu=value), self.assertRaises(ValueError):
                DecodeConfig(cpu_budget_percent=value)

    def test_cpu_count_respects_restricted_process_affinity(self):
        with (
            patch("os.process_cpu_count", return_value=8, create=True),
            patch("os.sched_getaffinity", return_value={1, 2}, create=True),
        ):
            self.assertEqual(available_cpus(), 2)

    def test_reserve_capacity_and_signal_unattainable_targets(self):
        with patch("grampy.decode_budget.available_cpus", return_value=4):
            self.assertEqual(plan_decode(None, 50).picture_workers, 2)
            self.assertEqual(plan_decode(512, 49.9).picture_workers, 1)
            small = plan_decode(32, 10)
            self.assertEqual(small.picture_workers, 1)
            self.assertTrue(small.below_one_cpu)
            self.assertTrue(small.below_memory_estimate)
        with patch("grampy.decode_budget.available_cpus", return_value=8):
            self.assertEqual(plan_decode(512, 50).picture_workers, 4)
            self.assertLess(plan_decode(256, None).picture_workers,
                            plan_decode(512, None).picture_workers)
            self.assertLess(plan_decode(4096, 100).picture_workers, 8)

    def test_cli_delegates_to_budget_and_reports_actual_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            meta, data, out = root / "meta", root / "data", root / "result.json"
            meta.write_text(json.dumps({
                "global": {"core:datatype": "ci16_le", "core:sample_rate": 16000},
                "captures": [{"core:sample_start": 0}],
            }))
            data.write_bytes(bytes(16000 * 4))
            args = ["--in-meta", str(meta), "--in-data", str(data),
                    "--out-manifest", str(out), "--memory-budget-mb", "448",
                    "--picture-range-workers", "12", "--picture-max-in-flight-ranges", "12"]
            with patch("grampy.decode_budget.available_cpus", return_value=4):
                self.assertEqual(main([*args, "--cpu-budget-percent", "50"]), 0)
            doc = json.loads(out.read_text())
            config = doc["decoder"]["configuration"]
            self.assertEqual(config["memory_budget_mb"], 448)
            self.assertEqual(config["cpu_budget_percent"], 50)
            self.assertEqual(config["picture_range_workers"], 2)
            self.assertEqual(config["picture_max_in_flight_ranges"], 2)
            info = doc["diagnostics"]["resources"]
            self.assertEqual(info["picture_workers"], 2)
            self.assertEqual(info["text_sideband_workers"], 1)
            self.assertGreaterEqual(info["average_cpu_percent"], 0)
            self.assertEqual(main([*args, "--cpu-budget-percent=nan"]), 64)
            self.assertEqual(json.loads(out.read_text())["configuration"]["cpu_budget_percent"], "nan")

    def test_oscillators_use_exact_frequencies_clock_and_length(self):
        frequencies = np.arange(16) * 31.25 + 1250
        for rate, size, tones in (
            (16000, 256, frequencies),
            (16000, 256, np.nextafter(frequencies, 0)),
            (16000, 256, frequencies.astype(np.float32)),
            (48000, 256, frequencies),
            (48000, 512, frequencies),
            (96000, 3072, frequencies),
        ):
            time = np.arange(size, dtype=np.float64) / rate
            expected = np.exp(-2j * np.pi * tones[:, None] * time)
            actual = _tone_bank(size, rate, tones)
            np.testing.assert_array_equal(actual, expected)
            if size == 256:
                self.assertFalse(actual.flags.writeable)
                self.assertIs(_tone_bank(size, rate, tones.copy()), actual)

    def test_nonzero_and_overlapping_iq_reads_across_map_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta, data = Path(tmp) / "meta", Path(tmp) / "data"
            for kind, dtype, scale in (("ci16_le", "<i2", 32768), ("cf32_le", "<f4", 1)):
                meta.write_text(json.dumps({
                    "global": {"core:datatype": kind, "core:sample_rate": 16000},
                    "captures": [{"core:sample_start": 0}],
                }))
                pairs = np.arange(4_200_040, dtype=dtype).reshape(-1, 2)
                pairs.tofile(data)
                rec = SigmfRecording.open(meta, data, start_sample=7)
                for start, actual in rec.iter_complex64(262_143):
                    block = pairs[start:start + len(actual)]
                    expected = (block[:, 0].astype(np.float32)
                                + 1j * block[:, 1].astype(np.float32)) / scale
                    np.testing.assert_array_equal(actual, expected)
                start = len(pairs) - 300_001
                block = pairs[start:]
                expected = (block[:, 0].astype(np.float32)
                            + 1j * block[:, 1].astype(np.float32)) / scale
                np.testing.assert_array_equal(rec.read_complex64(start, len(pairs)), expected)
