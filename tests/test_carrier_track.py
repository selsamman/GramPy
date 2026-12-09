from __future__ import annotations

import copy
import json
import unittest

import numpy as np

from grampy.mfsk_encode import iter_framed_text_tones
from grampy.sideband import validate_am_carrier_track
from grampy.stateful_pipeline import P11DTextEvidencePass
from grampy.text_decode import (
    FixedTrackToneObserver,
    _observe_coarse_sidebands,
    _observe_tracked_tones,
)
from grampy.tracking import ClockTrack, FrequencyTrack


RATE = 8_000.0
SPACING = 31.25
SYMBOL_SAMPLES = 256
CENTER = 1_515.625
ORIGIN = 354_011


def _drifting_iq(tones: tuple[int, ...]) -> tuple[np.ndarray, list[dict[str, int | float]]]:
    """Generate independent sidebands with continuous AM carrier drift and upper-band interference."""
    primary_hz = np.repeat(CENTER + (np.asarray(tones) - 7.5) * SPACING, SYMBOL_SAMPLES)
    start = 5 * SYMBOL_SAMPLES
    stop = len(primary_hz) - 9 * SYMBOL_SAMPLES
    carrier_hz = -94.0 + 216.0 * np.clip(
        (np.arange(len(primary_hz)) - start) / (stop - start), 0.0, 1.0
    )
    primary_phase = np.cumsum(primary_hz) * (2 * np.pi / RATE)
    mirror_phase = np.cumsum(2.0 * carrier_hz - primary_hz) * (2 * np.pi / RATE)
    time = np.arange(len(primary_hz)) / RATE
    interference = np.exp(2j * np.pi * (CENTER - 4.5 * SPACING) * time) + np.exp(
        2j * np.pi * (CENTER + 4.5 * SPACING) * time
    )
    samples = 0.1 * np.exp(1j * primary_phase) + 0.8 * interference + np.exp(1j * mirror_phase)
    return samples, [
        {"input_sample": ORIGIN + start, "carrier_hz": -94.0},
        {"input_sample": ORIGIN + stop, "carrier_hz": 122.0},
    ]


class CarrierTrackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.observer_options = {
            "sample_rate": RATE,
            "tone_spacing_hz": SPACING,
            "frequency_track": FrequencyTrack.fixed(center_hz=CENTER, input_sample=ORIGIN),
            "clock_track": ClockTrack(ORIGIN, SYMBOL_SAMPLES),
            "text_sideband_mode": "peak_contrast",
            "am_carrier_hz": 14.0,
        }

    def test_coarse_and_tracked_observers_follow_absolute_symbol_midpoints(self) -> None:
        tones = tuple((7 * symbol + 5) % 16 for symbol in range(271))
        samples, carrier_track = _drifting_iq(tones)
        track_options = {**self.observer_options, "am_carrier_track": carrier_track}
        serial = FixedTrackToneObserver(**track_options).push(samples, input_start=ORIGIN)
        self.assertEqual(tuple(np.argmax(row.log_metrics) for row in serial), tones)
        self.assertFalse(any(row.erased for row in serial))

        fixed = FixedTrackToneObserver(**self.observer_options).push(samples, input_start=ORIGIN)
        self.assertLess(sum(np.argmax(row.log_metrics) == tone for row, tone in zip(fixed, tones)), 200)

        tracked = _observe_tracked_tones(
            samples, input_start=ORIGIN, input_stop=ORIGIN + len(samples), **track_options
        )
        np.testing.assert_array_equal(np.argmax(tracked["log_metrics"], axis=1), tones)
        for workers in (1, 2):
            coarse = _observe_coarse_sidebands(
                samples, 0, len(samples), RATE, CENTER, SYMBOL_SAMPLES, SPACING,
                text_sideband_mode="peak_contrast", am_carrier_hz=14.0,
                am_carrier_track=carrier_track, text_sideband_workers=workers, input_start=ORIGIN,
            )
            np.testing.assert_array_equal(np.argmax(coarse, axis=1), tones)

        observer = FixedTrackToneObserver(**track_options, text_sideband_workers=2)
        actual = []
        boundaries = (0, 1, 627, 8_702, 28_002, 59_103, len(samples))
        for start, stop in zip(boundaries, boundaries[1:]):
            actual.extend(observer.push(samples[start:stop], input_start=ORIGIN + start))
            checkpoint = json.loads(json.dumps(observer.checkpoint()))
            self.assertEqual(checkpoint["am_carrier_track"], carrier_track)
            observer = FixedTrackToneObserver.restore(
                checkpoint, **track_options, text_sideband_workers=2
            )
        self.assertEqual(tuple(actual), serial)

    def test_text_pass_restores_carrier_anchors_and_decodes_known_payload(self) -> None:
        payload = b"Beacon survey at first light"
        tones = tuple(iter_framed_text_tones(text_parts=(payload,), mode="MFSK32"))
        samples, track = _drifting_iq(tones)

        serial = P11DTextEvidencePass(
            **self.observer_options, orientation="normal", am_carrier_track=track
        )
        expected = serial.push(samples, input_start=ORIGIN).text_events
        expected += serial.close_epoch("caller_cut", reopen=False).text_events
        self.assertIn(payload, bytes(event["octet"] for event in expected if event["octet"] is not None))

        observer = P11DTextEvidencePass(
            **self.observer_options, orientation="normal", am_carrier_track=track,
            text_sideband_workers=2,
        )
        stop = 41 * SYMBOL_SAMPLES + 7
        actual = observer.push(samples[:stop], input_start=ORIGIN).text_events
        checkpoint = json.loads(json.dumps(observer.checkpoint()))
        options = {
            key: self.observer_options[key] for key in ("clock_track", "frequency_track")
        }
        changed = copy.deepcopy(checkpoint)
        changed["configuration"]["am_carrier_track"][0]["carrier_hz"] += 1.0
        with self.assertRaisesRegex(ValueError, "observer configuration changed"):
            P11DTextEvidencePass.restore(changed, **options)
        resumed = P11DTextEvidencePass.restore(checkpoint, **options)
        self.assertEqual(resumed.state_digest(), observer.state_digest())
        self.assertEqual(resumed.diagnostics()["sideband"]["am_carrier_track"], track)
        actual += resumed.push(samples[stop:], input_start=ORIGIN + stop).text_events
        actual += resumed.close_epoch("caller_cut", reopen=False).text_events
        self.assertEqual(actual, expected)

    def test_rejects_malformed_anchors_and_invalid_mirror_geometry(self) -> None:
        valid = {"input_sample": ORIGIN, "carrier_hz": 14.0}
        for track in (
            [],
            [{"carrier_hz": 14.0}],
            [valid | {"input_sample": -1}],
            [valid | {"input_sample": True}],
            [valid, valid],
            [valid, valid | {"input_sample": ORIGIN - 1}],
            [valid | {"carrier_hz": float("nan")}],
        ):
            with self.subTest(track=track), self.assertRaisesRegex(ValueError, "AM carrier track"):
                validate_am_carrier_track(track)

        for carrier_hz, message in (
            (RATE / 2, "carrier track.*Nyquist"),
            (-1_250.0, "mirrored MFSK tones.*Nyquist"),
            (CENTER, "one side of the AM carrier"),
        ):
            track = [valid, {"input_sample": ORIGIN + 2_000, "carrier_hz": carrier_hz}]
            with self.subTest(track=track), self.assertRaisesRegex(ValueError, message):
                FixedTrackToneObserver(**self.observer_options, am_carrier_track=track)


if __name__ == "__main__":
    unittest.main()
