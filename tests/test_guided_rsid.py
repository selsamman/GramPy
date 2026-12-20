"""Schedule-guided acquisition on independently composed and synthetic IQ."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np
from scipy.signal import hilbert

from grampy import api, cli, rsid
from grampy.acquisition import acquire_modes
from grampy.sigmf import SigmfRecording
from tests.rsid_support import SAMPLE_RATE, synthetic_rsid_sigmf


class GuidedRsidTests(unittest.TestCase):
    def test_validate_order_modes_and_coordinates(self):
        self.assertNotIn("rsid_guide", api.DecodeConfig().to_dict())
        entry = {"mode": "MFSK32", "start_seconds": 1.5}
        config = api.DecodeConfig(rsid_guide=[entry])
        entry["start_seconds"] = 2
        self.assertEqual(config.to_dict()["rsid_guide"][0]["start_seconds"], 1.5)
        for guide in ([], "bad", [None], [entry, entry], [entry, dict(entry, start_seconds=1)],
                      [dict(entry, mode="MFSK16")], [dict(entry, unexpected=True)],
                      [{"mode": "MFSK32"}]):
            with self.subTest(guide=guide), self.assertRaises(ValueError):
                api.DecodeConfig(rsid_guide=guide)
        for value in (True, -1, "1", None, float("inf"), float("nan")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                api.DecodeConfig(rsid_guide=[dict(entry, start_seconds=value)])

    def test_encoder_plan_and_render_guide_real_mixed_mode_decode(self):
        parts = [
            api.SilencePart(66),
            api.MfskSegment([api.TextPart(b"FIRST GUIDED MESSAGE\n" * 2)], mode="MFSK32"),
            api.SilencePart(7),
            api.MfskSegment([api.TextPart(b"SECOND GUIDED MESSAGE\n" * 2)], mode="MFSK64"),
        ]
        config = api.EncodeConfig(sample_rate_hz=16000)
        timing = api.plan_mfsk_wav(parts=parts, config=config)
        guide = api.build_rsid_guide(parts=parts, timing=timing, program_start_seconds=2)
        self.assertEqual([x["mode"] for x in guide], ["MFSK32", "MFSK64"])
        self.assertEqual(guide[0]["start_seconds"], 68)
        with self.assertRaises(ValueError):
            api.build_rsid_guide(parts=parts[:-1], timing=timing)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav = root / "encoded.wav"
            result = api.encode_mfsk_wav(parts=parts, output_path=wav, config=config)
            self.assertEqual(guide, api.build_rsid_guide(
                parts=parts, timing=result, program_start_seconds=2))
            with wave.open(str(wav)) as reader:
                pcm = np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2")
            data, meta = root / "input.data", root / "input.meta"
            iq = hilbert(pcm.astype(np.float32) / 32768)
            # One second of unplanned transmitter delay beyond the known lead.
            np.pad(iq, (3 * config.sample_rate_hz, 0)).astype("<c8").tofile(data)
            meta.write_text(json.dumps({
                "global": {"core:datatype": "cf32_le", "core:sample_rate": config.sample_rate_hz},
                "captures": [{"core:sample_start": 0}],
            }))
            expected = api.decode_iq(meta_path=meta, data_path=data)
            self.assertEqual([s["mode"] for s in expected["mode_segments"]], ["MFSK32", "MFSK64"])
            path = root / "start times.json"
            path.write_text(json.dumps(guide), encoding="utf-8-sig")
            out = root / "result.json"
            args = ["--in-meta", str(meta), "--in-data", str(data),
                    "--rsid-guide", str(path), "--out-manifest", str(out)]
            self.assertEqual(cli.main(args), 0)
            actual = json.loads(out.read_text(encoding="utf-8"))
            report = actual["diagnostics"]["rsid_search"]
            self.assertEqual(report["status"], "matched")
            self.assertLess(report["scanned_blocks"], report["total_blocks"])
            self.assertNotIn("rsid_search", expected["diagnostics"])
            self.assertNotEqual(actual["run_id"], expected["run_id"])
            for key in ("mode_hypotheses", "mode_segments", "frequency_tracks",
                        "text_events", "text_summary", "warnings"):
                self.assertEqual(actual[key], expected[key], key)
            for marker in ("FIRST GUIDED MESSAGE", "SECOND GUIDED MESSAGE"):
                self.assertIn(marker, actual["text_summary"]["text"])
            path.write_text("null")
            self.assertEqual(cli.main(args), 64)
            self.assertEqual(json.loads(out.read_text())["status"], "failed")

    def test_unreliable_guide_completes_original_grid_once_per_block(self):
        with synthetic_rsid_sigmf() as paths:
            lead = 41 * SAMPLE_RATE + 123
            # Place the real marker near a block boundary of a cropped request.
            iq = paths.data.read_bytes()
            paths.data.write_bytes(bytes((lead + 30 * SAMPLE_RATE) * 4) + iq
                                   + bytes(60 * SAMPLE_RATE * 4))
            recording = SigmfRecording.open(paths.meta, paths.data, start_sample=lead)
            reference = acquire_modes(recording)
            self.assertEqual(len(reference.mode_segments), 1)
            # A mock's call history keeps IQ mappings alive, which prevents
            # Windows from removing the temporary recording after the test.
            origins = []
            scan = rsid.detect_rsid_fft_block

            def record_origin(**kwargs):
                origins.append(kwargs["owned_start_sample"])
                return scan(**kwargs)

            for start, mode, reason in (
                (71, "MFSK32", None),
                (71, "MFSK64", "mode_mismatch"),
                # Outside the five-second tolerance, but both adjacent
                # blocks are still searched for suppression near the edge.
                (76.8, "MFSK32", "timing_mismatch"),
                (120, "MFSK32", "marker_count_mismatch"),
                (0, "MFSK32", "no_expected_markers_in_interval"),
            ):
                guide = rsid.GuidedSearch([{"mode": mode, "start_seconds": start}])
                origins.clear()
                with self.subTest(start=start, mode=mode), patch.object(
                    rsid, "detect_rsid_fft_block", record_origin
                ):
                    actual = acquire_modes(recording, guided=guide)
                    self.assertEqual(actual, reference)
                    self.assertEqual(guide.report["fallback_reason"], reason)
                    self.assertEqual(len(origins), len(set(origins)))
                    self.assertEqual(len(origins), guide.report["scanned_blocks"])
                    if reason:
                        self.assertEqual(len(origins), guide.report["total_blocks"])
