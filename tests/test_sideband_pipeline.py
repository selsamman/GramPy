"""Public AM IQ decoding with independently authored text and image content."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
import wave
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np
from PIL import Image
from scipy.signal import hilbert

from grampy.api import (
    DecodeConfig, EncodeConfig, ImagePart, MfskSegment, TextPart,
    decode_iq_products, encode_mfsk_wav,
)
from grampy.pipeline import _resolve_am_carrier


class SidebandPipelineTests(unittest.TestCase):
    def test_automatic_carrier_falls_back_if_target_tones_cannot_be_mirrored(self) -> None:
        evidence = {"status": "resolved", "carrier_hz": -190.0, "reason": None}
        config = DecodeConfig(text_sideband_mode="soft_sum", mode="MFSK32", center_hz=1500)
        with patch("grampy.pipeline.estimate_am_carrier", return_value=evidence):
            effective, result = _resolve_am_carrier(SimpleNamespace(sample_rate=4000), config)
        self.assertEqual(effective.text_sideband_mode, "single")
        self.assertEqual(result["status"], "unresolved")
        self.assertIn("incompatible_mirrored_band", result["reason"])

    def test_resolution_is_once_per_pipeline_and_fallback_is_single_sideband(self) -> None:
        requested = DecodeConfig()
        for carrier in (13.25, None):
            evidence = {"status": "resolved" if carrier is not None else "unresolved",
                        "carrier_hz": carrier, "reason": None if carrier is not None else "ambiguous"}
            with patch("grampy.pipeline.estimate_am_carrier", return_value=evidence) as estimate:
                effective, result = _resolve_am_carrier(object(), requested)
            estimate.assert_called_once()
            self.assertEqual(effective.text_sideband_mode, "soft_sum" if carrier is not None else "single")
            self.assertEqual(effective.am_carrier_hz, carrier)
            self.assertIsNone(result["requested_configuration"]["am_carrier_hz"])
        for config in (
            DecodeConfig(text_sideband_mode="single"),
            DecodeConfig(am_carrier_hz=0),
        ):
            with patch("grampy.pipeline.estimate_am_carrier") as estimate:
                effective, evidence = _resolve_am_carrier(object(), config)
            estimate.assert_not_called()
            self.assertIs(effective, config)
            self.assertIsNone(evidence)

    def test_default_public_decode_resolves_am_and_falls_back_for_ssb(self) -> None:
        # Authored payload, independently generated full-carrier AM and SSB.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            wav_path = root / "authored.wav"
            encode_mfsk_wav(parts=[MfskSegment((TextPart(b"AUTOMATIC CARRIER RECEIVER CHECK\n" * 3),))],
                            output_path=wav_path, config=EncodeConfig())
            with wave.open(str(wav_path)) as wav:
                rate = wav.getframerate()
                audio = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(float) / 32768
            phase = np.exp(2j * np.pi * 37.25 * np.arange(len(audio)) / rate)
            for am in (True, False):
                iq = ((1 + audio) if am else hilbert(audio)) * phase
                data, meta = root / "capture.sigmf-data", root / "capture.sigmf-meta"
                iq.astype("<c8").tofile(data)
                meta.write_text(json.dumps({"global": {"core:datatype": "cf32_le", "core:sample_rate": rate},
                                            "captures": [{"core:sample_start": 0}], "annotations": []}))
                products = decode_iq_products(meta_path=meta, data_path=data,
                    artifact_dir=root / str(am), include_diagnostic_manifest=True)
                manifest = products.diagnostic_manifest
                evidence = manifest["decoder"]["am_carrier_estimation"]
                self.assertEqual(evidence["requested_configuration"], {
                    "text_sideband_mode": "soft_sum",
                    "am_carrier_hz": None,
                    "text_sideband_workers": 2,
                })
                self.assertEqual(evidence["status"], "resolved" if am else "unresolved")
                self.assertIn("AUTOMATIC CARRIER RECEIVER CHECK", manifest["text_summary"]["text"])
                self.assertEqual(products.text_manifest["decoder"]["am_carrier_estimation"], evidence)
                self.assertEqual(products.quality_manifest["decoder"]["am_carrier_estimation"], evidence)
                configuration = manifest["decoder"]["configuration"]
                if am:
                    self.assertAlmostEqual(evidence["carrier_hz"], 37.25, delta=0.2)
                    self.assertEqual(configuration["am_carrier_hz"], evidence["carrier_hz"])
                    self.assertEqual(configuration["text_sideband_mode"], "soft_sum")
                    self.assertEqual(configuration["text_sideband_workers"], 2)
                else:
                    self.assertEqual(evidence["effective_text_sideband_mode"], "single")
                    self.assertNotIn("text_sideband_mode", configuration)
                    self.assertTrue(any(w["code"] == "am-carrier-unresolved-single-sideband"
                                        for w in manifest["warnings"]))

    def test_am_auto_modes_picture_and_resumed_text_share_one_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            y, x = np.mgrid[:120, :160]
            expected_image = (30 + (x + y) // 2).astype(np.uint8)
            source = root / "source.png"
            Image.fromarray(expected_image).save(source)
            wav_path = root / "authored.wav"
            encode_mfsk_wav(
                parts=[
                    MfskSegment((TextPart(b"AM FIRST MODE CHECK\n"),), mode="MFSK32"),
                    MfskSegment((
                        TextPart(b"AM BEFORE PICTURE\n"),
                        ImagePart(source, color="grayscale", samples_per_pixel=4),
                        TextPart(b"\nAM AFTER PICTURE CHECK\n"),
                    ), mode="MFSK64"),
                ],
                output_path=wav_path, config=EncodeConfig(),
            )
            with wave.open(str(wav_path)) as wav:
                rate = wav.getframerate()
                audio = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
            carrier = 37.0
            # An asymmetric AM channel: both copies remain, with the lower side
            # attenuated. This isolates text integration from the existing
            # picture estimator's sensitivity to an equal-strength image band.
            primary = hilbert(audio.astype(np.float64) / 32768)
            iq = ((primary + 0.05 * primary.conj())
                  * np.exp(2j * np.pi * carrier * np.arange(len(audio)) / rate))
            data, meta = root / "am.sigmf-data", root / "am.sigmf-meta"
            iq.astype("<c8").tofile(data)
            meta.write_text(json.dumps({
                "global": {"core:datatype": "cf32_le", "core:sample_rate": rate},
                "captures": [{"core:sample_start": 0}], "annotations": [],
            }))
            outputs = []
            for label, options in (
                ("serial", {"text_sideband_workers": 1}),
                ("parallel", {"text_sideband_workers": 2}),
                ("budget", {"memory_budget_mb": 448, "cpu_budget_percent": 50}),
            ):
                artifacts = root / f"artifacts-{label}"
                products = decode_iq_products(
                    meta_path=meta, data_path=data,
                    config=DecodeConfig(
                        text_sideband_mode="soft_sum", am_carrier_hz=carrier,
                        **options,
                    ),
                    artifact_dir=artifacts, include_diagnostic_manifest=True,
                )
                manifest = products.diagnostic_manifest
                self.assertEqual(
                    [segment["mode"] for segment in manifest["mode_segments"]],
                    ["MFSK32", "MFSK64"],
                )
                for marker in ("AM FIRST MODE CHECK", "AM BEFORE PICTURE", "AM AFTER PICTURE CHECK"):
                    self.assertIn(marker, manifest["text_summary"]["text"])
                self.assertEqual(len(manifest["pictures"]), 1)
                picture = manifest["pictures"][0]
                self.assertTrue(picture["complete"])
                self.assertIsNotNone(picture["following_text_epoch"])
                artifact = next(item for item in manifest["artifacts"]
                                if item["id"] == picture["raster_artifact"])
                raster = np.asarray(Image.open(artifacts / artifact["path"]))
                self.assertEqual(raster.shape, expected_image.shape)
                self.assertLess(np.mean(np.abs(raster.astype(float) - expected_image)), 10)
                outputs.append((manifest, raster.tobytes()))
            first, second, budgeted = outputs
            for other in (second, budgeted):
                for key in ("text_events", "text_summary", "text_epochs", "mode_segments"):
                    self.assertEqual(first[0][key], other[0][key], key)
                self.assertEqual(first[1], other[1])
            self.assertEqual(first[0]["diagnostics"]["bytes_read"],
                             second[0]["diagnostics"]["bytes_read"])
            self.assertNotIn("resources", first[0]["diagnostics"])
            self.assertEqual(budgeted[0]["diagnostics"]["resources"]["memory_budget_mb"], 448)


if __name__ == "__main__":
    unittest.main()
