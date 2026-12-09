from __future__ import annotations

from collections.abc import Callable
import json
import unittest

import numpy as np

from grampy.carrier import estimate_am_carrier


class _SyntheticRecording:
    def __init__(
        self,
        generate: Callable[[np.ndarray], np.ndarray],
        *,
        rate: int = 8_000,
        seconds: float = 12,
    ) -> None:
        self.sample_rate = rate
        self.requested_start = 2 * rate + 275
        self.requested_stop = self.requested_start + int(rate * seconds)
        self.reads: list[tuple[int, int]] = []
        self.generate = generate

    def read_complex64(self, start: int, stop: int) -> np.ndarray:
        if not self.requested_start <= start < stop <= self.requested_stop:
            raise AssertionError("read fell outside the requested interval")
        self.reads.append((start, stop))
        return self.generate(np.arange(start, stop) / self.sample_rate).astype(np.complex64)


def _oscillator(time: np.ndarray, hz: float) -> np.ndarray:
    return np.exp(2j * np.pi * hz * time)


def _audio(time: np.ndarray, *, alternate: bool = False) -> np.ndarray:
    # Independently authored continuous-phase FSK-like modulation. A short
    # repeated sequence gives sustained activity at several audio frequencies.
    frequencies = np.array([937, 1385, 1161, 1697, 1889, 1065, 1577, 1449])
    if alternate:
        frequencies = frequencies[::-1] + 157
    symbols = np.floor(32 * time).astype(int)
    cycle, index = np.divmod(symbols, len(frequencies))
    preceding_cycles = cycle * np.sum(frequencies) / 32
    preceding_symbols = np.concatenate(([0], np.cumsum(frequencies))) / 32
    phase_turns = (
        preceding_cycles + preceding_symbols[index] + frequencies[index] * (time - symbols / 32)
    )
    return np.cos(2 * np.pi * phase_turns)


def _noise(time: np.ndarray, scale: float) -> np.ndarray:
    rng = np.random.default_rng(142 + int(1000 * time[0]))
    return scale * (rng.normal(size=len(time)) + 1j * rng.normal(size=len(time)))


class AmCarrierTests(unittest.TestCase):
    def test_retains_signed_offsets_including_near_zero(self) -> None:
        for rate, hz in ((48_000, 64.37), (8_000, 0.42), (8_000, -0.67), (8_000, 0)):
            with self.subTest(sample_rate=rate, carrier=hz):
                recording = _SyntheticRecording(
                    lambda time: (0.8 + 0.26 * _audio(time)) * _oscillator(time, hz)
                    + _noise(time, 0.16),
                    rate=rate,
                )
                estimate = estimate_am_carrier(recording)
                self.assertEqual(estimate["status"], "resolved", estimate)
                self.assertEqual(estimate["estimate_kind"], "fixed")
                self.assertIsNone(estimate["carrier_track"])
                self.assertAlmostEqual(estimate["carrier_hz"], hz, delta=0.09)
                if hz:
                    self.assertNotEqual(estimate["carrier_hz"], 0)
                json.dumps(estimate, allow_nan=False)

    def test_reads_a_bounded_set_of_windows_in_source_coordinates(self) -> None:
        hz = -37.4
        recording = _SyntheticRecording(
            lambda time: (1 + 0.3 * _audio(time)) * _oscillator(time, hz),
            seconds=1917,
        )
        estimate = estimate_am_carrier(recording)

        self.assertEqual(estimate["status"], "resolved", estimate)
        self.assertEqual(recording.reads[0][0], recording.requested_start)
        self.assertEqual(recording.reads[-1][1], recording.requested_stop)
        self.assertGreaterEqual(len(recording.reads), 3)
        self.assertLessEqual(len(recording.reads), 24)
        self.assertTrue(all(stop - start <= 2 * recording.sample_rate for start, stop in recording.reads))
        self.assertEqual(
            estimate["requested_read_samples"], sum(stop - start for start, stop in recording.reads)
        )

    def test_modulation_distinguishes_carrier_from_stronger_dc_and_cw_spurs(self) -> None:
        hz = 72.26
        recording = _SyntheticRecording(
            lambda time: 8.0 + 2.2 * _oscillator(time, -92.1)
            + (0.7 + 0.41 * _audio(time)) * _oscillator(time, hz) + _noise(time, 0.14),
        )
        estimate = estimate_am_carrier(recording)

        self.assertEqual(estimate["status"], "resolved", estimate)
        self.assertAlmostEqual(estimate["carrier_hz"], hz, delta=0.09)

    def test_dc_spur_cannot_corroborate_a_nearby_unresolved_carrier(self) -> None:
        recording = _SyntheticRecording(
            lambda time: 9 + (0.35 + 0.22 * _audio(time)) * _oscillator(time, 0.37),
        )
        estimate = estimate_am_carrier(recording)

        self.assertEqual(estimate["status"], "unresolved", estimate)
        self.assertIsNone(estimate["carrier_hz"])

    def test_noise_carrier_only_or_suppressed_carrier_do_not_resolve(self) -> None:
        hz = 15.72
        cases = {
            "noise": lambda time: _noise(time, 0.4),
            "unmodulated_carrier": lambda time: _oscillator(time, hz),
            "suppressed_carrier_with_dc_spur": lambda time: 2 + _audio(time) * _oscillator(time, hz),
            "one_sideband": lambda time: _oscillator(time, hz) * (1 + 0.6 * _oscillator(time, 1218)),
            "single_stationary_pair": lambda time: (
                _oscillator(time, hz) * (1 + np.cos(2 * np.pi * 1218 * time))
            ),
        }
        for case, generate in cases.items():
            with self.subTest(case=case):
                estimate = estimate_am_carrier(_SyntheticRecording(generate))
                self.assertEqual(estimate["status"], "unresolved", estimate)
                self.assertIsNone(estimate["carrier_hz"])
                json.dumps(estimate, allow_nan=False)

    def test_two_modulated_carriers_are_ambiguous(self) -> None:
        recording = _SyntheticRecording(
            lambda time: (1 + 0.4 * _audio(time)) * _oscillator(time, -35.5)
            + (1 + 0.4 * _audio(time, alternate=True)) * _oscillator(time, 43.8),
        )
        estimate = estimate_am_carrier(recording)

        self.assertEqual(estimate["status"], "unresolved", estimate)
        self.assertEqual(estimate["reason"], "ambiguous_carrier")
        self.assertIsNone(estimate["carrier_hz"])

    def test_tracks_continuous_drift_across_a_long_recording(self) -> None:
        recording = _SyntheticRecording(
            lambda time: (1 + 0.35 * _audio(time)) * np.exp(2j * np.pi * (
                53.5 * time + 32 * time**2 / (2 * 1800)
            )),
            seconds=1800,
        )
        estimate = estimate_am_carrier(recording)

        self.assertEqual(estimate["status"], "resolved", estimate)
        self.assertEqual(estimate["estimate_kind"], "tracked")
        for anchor in estimate["carrier_track"]:
            time = anchor["input_sample"] / recording.sample_rate
            self.assertAlmostEqual(anchor["carrier_hz"], 53.5 + 32 * time / 1800, delta=0.15)

    def test_tracks_warmup_before_modulation_can_corroborate_the_line(self) -> None:
        def warming_receiver(time: np.ndarray) -> np.ndarray:
            phase = 36 * time + 17 * 104 * (1 - np.exp(-time / 104))
            modulation = np.where(time < 100, 0.0, 0.4 * _audio(time))
            return 5 + (1 + modulation) * np.exp(2j * np.pi * phase)

        recording = _SyntheticRecording(warming_receiver, seconds=1800)
        estimate = estimate_am_carrier(recording)

        self.assertEqual(estimate["status"], "resolved", estimate)
        self.assertEqual(estimate["estimate_kind"], "tracked")
        self.assertFalse(any(peak["verified"] for peak in estimate["snapshots"][0]["mirror_peaks"]))
        first = estimate["carrier_track"][0]
        first_time = first["input_sample"] / recording.sample_rate
        self.assertAlmostEqual(first["carrier_hz"], 36 + 17 * np.exp(-first_time / 104), delta=0.15)
        self.assertAlmostEqual(estimate["carrier_track"][-1]["carrier_hz"], 36, delta=0.15)

    def test_abrupt_station_switch_does_not_establish_a_continuous_carrier(self) -> None:
        recording = _SyntheticRecording(
            lambda time: (1 + 0.35 * _audio(time)) * np.where(
                time < 900, _oscillator(time, 71.5), _oscillator(time, 87.2),
            ),
            seconds=1800,
        )
        estimate = estimate_am_carrier(recording)

        self.assertEqual(estimate["status"], "unresolved", estimate)
        self.assertEqual(estimate["reason"], "unstable_carrier")
        self.assertIsNone(estimate["carrier_hz"])

    def test_early_modulation_cannot_corroborate_an_unrelated_persistent_line(self) -> None:
        recording = _SyntheticRecording(
            lambda time: np.where(
                time < 201,
                (1 + 0.3 * _audio(time)) * _oscillator(time, 39.75),
                _oscillator(time, 39.17),
            ),
            seconds=1800,
        )
        estimate = estimate_am_carrier(recording)

        self.assertEqual(estimate["status"], "unresolved", estimate)
        self.assertEqual(estimate["track_issue"], "uncorroborated_interval")
        self.assertIsNone(estimate["carrier_hz"])

    def test_isolated_fade_can_be_interpolated_between_close_carrier_observations(self) -> None:
        def weak_interval(time: np.ndarray) -> np.ndarray:
            fading = (830 <= time) & (time <= 904)
            phase = 24 * time + 9 * time**2 / (2 * 1800)
            return np.where(fading, _noise(time, 0.02), (1 + 0.3 * _audio(time)) * np.exp(2j * np.pi * phase))

        estimate = estimate_am_carrier(_SyntheticRecording(weak_interval, seconds=1800))

        self.assertEqual(estimate["status"], "resolved", estimate)
        self.assertEqual(estimate["estimate_kind"], "tracked")
        self.assertLess(estimate["line_supported_snapshots"], len(estimate["snapshots"]))

    def test_corroborated_neighbors_disambiguate_a_short_interval_with_a_second_line(self) -> None:
        def interfering_line(time: np.ndarray) -> np.ndarray:
            phase = 23 * time + 12 * time**2 / (2 * 1800)
            carrier = np.exp(2j * np.pi * phase)
            modulated = carrier * (1 + 0.3 * _audio(time))
            competing = carrier * (1 + 1.1 * _oscillator(time, 2.65))
            return np.where((825 <= time) & (time <= 985), competing, modulated)

        recording = _SyntheticRecording(interfering_line, seconds=1800)
        estimate = estimate_am_carrier(recording)

        self.assertEqual(estimate["status"], "resolved", estimate)
        in_interference = []
        for anchor in estimate["carrier_track"]:
            time = anchor["input_sample"] / recording.sample_rate
            if 825 <= time <= 985:
                in_interference.append(anchor)
                self.assertAlmostEqual(anchor["carrier_hz"], 23 + 12 * time / 1800, delta=0.15)
        self.assertTrue(in_interference)

    def test_tracks_neither_through_an_unsupported_gap_nor_away_from_the_proven_station(self) -> None:
        recording = _SyntheticRecording(
            lambda time: np.where(
                (time >= 570) & (time <= 1060),
                4 + _noise(time, 0.3),
                4 + (1 + 0.35 * _audio(time)) * np.exp(2j * np.pi * (
                    67.3 * time + 17 * time**2 / (2 * 1800)
                )),
            ),
            seconds=1800,
        )
        estimate = estimate_am_carrier(recording)

        self.assertEqual(estimate["status"], "unresolved", estimate)
        self.assertIsNone(estimate["carrier_track"])

    def test_out_of_range_carrier_and_insufficient_interval_do_not_resolve(self) -> None:
        for rate, seconds, hz in ((8_000, 12, 248.7), (8_000, 2.5, 44), (3_200, 12, 44)):
            with self.subTest(rate=rate, seconds=seconds, hz=hz):
                recording = _SyntheticRecording(
                    lambda time: (1 + 0.3 * _audio(time)) * _oscillator(time, hz),
                    rate=rate,
                    seconds=seconds,
                )
                estimate = estimate_am_carrier(recording)
                self.assertEqual(estimate["status"], "unresolved", estimate)
                self.assertIsNone(estimate["carrier_hz"])


if __name__ == "__main__":
    unittest.main()
