from __future__ import annotations

import unittest

import numpy as np
from PIL import Image

from grampy.picture_decode import decode_pictures, parse_picture_headers
from grampy.pipeline import DecodeConfig, run_reference_pipeline
from grampy.tracking import FrequencyAnchor, FrequencyTrack

from tests.suites import data_test
from tests.controlled_fixtures import ROOT, require_fixture


def event(index: int, value: int, recognized: int = 0) -> dict:
    result = {
        "id": f"text-{index:04d}",
        "octet": value,
        "wire_interval": {"start": index * 10, "stop": index * 10 + 10},
        "recognized_at_input_sample": recognized,
        "confidence": {"value": 1.0},
    }
    if recognized:
        symbol_samples = 48_000.0 / 62.5
        prologue_start = recognized + round(0.965 * 48_000)
        result["provenance"] = {
            "decoded_bit_interval": {"start": 99, "stop": 100},
            "recognized_symbol": 0,
            "transition_crossover_clock": {
                "status": "estimated",
                "epoch_input_sample": prologue_start - 60 * symbol_samples,
                "nominal_symbol_samples": symbol_samples,
                "estimated_rate_error_ppm": 0.0,
                "phase_uncertainty_input_samples": 0.25,
                "parameter_covariance": [[0.04, 0.0], [0.0, 1e-8]],
                "residual_sigma_input_samples": 0.25,
                "operative": False,
            },
        }
    return result


class PictureHeaderTests(unittest.TestCase):
    def test_inline_picture_rejects_mirrored_am_tone(self) -> None:
        rate = 48_000
        center = 1500.0
        recognized = 4800
        start = recognized + round(0.965 * rate)
        first = start + 352 * 6
        frequencies = np.full(first + rate * 2, center)
        frequencies[start:first] -= 937.5 / 2
        frequencies[first:] += 937.5 / 4
        upper = np.exp(2j * np.pi * np.cumsum(frequencies) / rate)
        iq = (1 + upper + upper.conj()).astype(np.complex64)
        header = b"Pic:32x1p4;"
        events = [
            event(i, value, recognized if i == len(header) - 1 else 0)
            for i, value in enumerate(header)
        ]
        decoded = decode_pictures(
            iq, input_start=0, sample_rate=rate, mode="MFSK64",
            orientation="normal", center_hz=center, text_events=events,
            component_estimator="bounded_correlation", component_window="full_hann",
            filter_profile="response_matched",
        )
        values = np.asarray(decoded.artifacts[0]["values"], dtype=int)
        self.assertEqual(len(values), 32)
        # Measure the steady plateau beyond the filter's half-length.
        np.testing.assert_allclose(values[22:], 192, atol=1)

    def test_accepts_all_wire_forms_and_rejects_invalid_values(self) -> None:
        payload = (
            b"Pic:1x4095; Pic:8x4C; Pic:2x3p2; Pic:4x5Cp4;"
            b" Pic:0x4; Pic:8x4p3;"
        )
        headers, rejected = parse_picture_headers(
            [event(index, value) for index, value in enumerate(payload)]
        )
        self.assertEqual(
            [
                (item["width"], item["height"], item["color"], item["samples_per_component"])
                for item in headers
            ],
            [
                (1, 4095, False, 8),
                (8, 4, True, 8),
                (2, 3, False, 2),
                (4, 5, True, 4),
            ],
        )
        self.assertEqual(rejected, 2)

    def test_p2_p4_p8_component_clock_and_mapping(self) -> None:
        rate = 48_000
        center = 1500.0
        bandwidth = 937.5
        values = np.asarray([17, 64, 128, 239], dtype=np.uint8)
        for speed in (2, 4, 8):
            with self.subTest(speed=speed):
                component_samples = speed * 6
                prologue = 352 * 6
                recognized = 4800
                prologue_start = recognized + round(0.965 * rate)
                frequencies = np.concatenate(
                    [
                        np.full(prologue_start, center),
                        np.full(prologue, center - bandwidth / 2),
                        np.repeat(
                            center + bandwidth * (values.astype(float) - 128) / 256,
                            component_samples,
                        ),
                        np.full(round(1.440 * rate), center),
                    ]
                )
                phase = 2 * np.pi * np.cumsum(frequencies) / rate
                samples = np.exp(1j * phase).astype(np.complex64)
                header = f"Pic:4x1p{speed};".encode()
                events = [
                    event(index, value, recognized if index == len(header) - 1 else 0)
                    for index, value in enumerate(header)
                ]
                decoded = decode_pictures(
                    samples,
                    input_start=0,
                    sample_rate=rate,
                    mode="MFSK64",
                    orientation="normal",
                    center_hz=center,
                    text_events=events,
                )
                self.assertEqual(len(decoded.pictures), 1)
                picture = decoded.pictures[0]
                self.assertTrue(picture["complete"])
                actual = decoded.artifacts[0]["values"]
                self.assertLessEqual(
                    max(abs(left - right) for left, right in zip(actual, values)),
                    2,
                )

    def test_picture_mapping_uses_local_frequency_track(self) -> None:
        rate = 48_000
        center = 1500.0
        bandwidth = 937.5
        values = np.asarray([32, 96, 160, 224], dtype=np.uint8)
        component_samples = 8 * 6
        recognized = 4800
        prologue_start = recognized + round(0.965 * rate)
        prologue_samples = 352 * 6
        raster_start = prologue_start + prologue_samples
        raster_stop = raster_start + len(values) * component_samples
        track = FrequencyTrack(
            (
                FrequencyAnchor(0, center, 0.5, "rsid"),
                FrequencyAnchor(raster_stop, center + 10.0, 0.5, "rsid"),
            )
        )
        sample_positions = np.arange(raster_stop + round(1.440 * rate))
        local_centers = track.center_at(sample_positions)
        frequencies = local_centers.copy()
        frequencies[prologue_start:raster_start] -= bandwidth / 2
        for index, value in enumerate(values):
            start = raster_start + index * component_samples
            stop = start + component_samples
            frequencies[start:stop] += bandwidth * (int(value) - 128) / 256
        phase = 2 * np.pi * np.cumsum(frequencies) / rate
        samples = np.exp(1j * phase).astype(np.complex64)
        header = b"Pic:4x1;"
        events = [
            event(index, value, recognized if index == len(header) - 1 else 0)
            for index, value in enumerate(header)
        ]
        decoded = decode_pictures(
            samples,
            input_start=0,
            sample_rate=rate,
            mode="MFSK64",
            orientation="normal",
            center_hz=center,
            frequency_track=track,
            text_events=events,
        )
        actual = decoded.artifacts[0]["values"]
        self.assertLessEqual(
            max(abs(left - right) for left, right in zip(actual, values)),
            2,
        )


class ControlledPictureVerticalSliceTests(unittest.TestCase):
    def _decode(self, fixture_id: str) -> tuple[dict, dict]:
        fixture, meta, data = require_fixture(fixture_id)
        manifest = run_reference_pipeline(
            meta_path=meta,
            data_path=data,
            start_sample=None,
            stop_sample=None,
            config=DecodeConfig(mode="MFSK64", trace_level="events"),
        )
        return fixture, manifest

    @data_test("controlled")
    def test_grayscale_header_transition_and_complete_raster(self) -> None:
        fixture, manifest = self._decode("mfsk64-gray-8x4-p8")
        self.assertEqual(manifest["input"]["data_sha256"], fixture["sigmf_data_sha256"])
        picture = manifest["pictures"][0]
        self.assertEqual(picture["header_text"], "Pic:8x4;")
        self.assertEqual((picture["width"], picture["height"]), (8, 4))
        self.assertFalse(picture["color"])
        self.assertEqual(picture["observed_component_count"], 32)
        self.assertTrue(picture["complete"])
        expected = fixture["raster_start_iq_sample"]
        self.assertLessEqual(abs(picture["first_raster_input_sample"] - expected),
                             fixture["raster_start_tolerance_samples"])
        self.assertEqual(manifest["artifacts"][0]["shape"], [4, 8])
        self._check_pixels(fixture, manifest, color=False)

    @data_test("controlled")
    def test_color_header_row_plane_assembly_and_reacquisition(self) -> None:
        fixture, manifest = self._decode("mfsk64-primary-color-8x4-p8")
        picture = manifest["pictures"][0]
        self.assertEqual(picture["header_text"], "Pic:8x4C;")
        self.assertTrue(picture["color"])
        self.assertEqual(picture["observed_component_count"], 96)
        self.assertTrue(picture["complete"])
        self.assertEqual(manifest["input"]["data_sha256"], fixture["sigmf_data_sha256"])
        expected = fixture["raster_start_iq_sample"]
        self.assertLessEqual(abs(picture["first_raster_input_sample"] - expected),
                             fixture["raster_start_tolerance_samples"])
        protocol = picture["protocol_boundary_prediction"]
        self.assertTrue(protocol["operative"])
        self.assertLessEqual(abs(protocol["predicted_prologue_start_input_sample"]
                                 - fixture["prologue_start_iq_sample"]),
                             fixture["raster_start_tolerance_samples"])
        self.assertEqual(manifest["artifacts"][0]["shape"], [4, 8, 3])
        self._check_pixels(fixture, manifest, color=True)
        interval = picture["return_to_text_reacquisition_interval"]
        self.assertEqual(interval["stop"] - interval["start"], 69_120)
        self.assertEqual(manifest["diagnostics"]["persistent_intermediate_files"], 0)

    def _check_pixels(self, fixture, manifest, *, color):
        with Image.open(ROOT / fixture["source_image"]) as source:
            rgb = np.asarray(source.convert("RGB"), dtype=np.int32)
        truth = rgb if color else (31 * rgb[:, :, 0] + 61 * rgb[:, :, 1] + 8 * rgb[:, :, 2]) // 100
        observed = np.asarray(manifest["artifacts"][0]["values"], dtype=np.int32).reshape(truth.shape)
        self.assertLessEqual(int(np.max(np.abs(observed - truth))), fixture["max_pixel_error_255"])


if __name__ == "__main__":
    unittest.main()
