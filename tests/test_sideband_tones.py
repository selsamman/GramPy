from __future__ import annotations

import json
import unittest

import numpy as np

from grampy.text_decode import (
    FixedTrackToneObserver,
    _log_tone_metrics,
    _observe_coarse_sidebands,
    _observe_tracked_tones,
)
from grampy.tracking import ClockTrack, FrequencyAnchor, FrequencyTrack


SAMPLE_RATE = 8_000.0
TONE_SPACING = 62.5
SAMPLES_PER_SYMBOL = 128
AM_CARRIER = 197.75
MODEM_OFFSET = 1_468.75
CENTER = AM_CARRIER + MODEM_OFFSET
INPUT_START = 4_000


def _observer_options(
    frequency: FrequencyTrack, clock: ClockTrack
) -> dict:
    return {
        "sample_rate": SAMPLE_RATE,
        "frequency_track": frequency,
        "clock_track": clock,
        "tone_spacing_hz": TONE_SPACING,
    }


class SidebandToneTests(unittest.TestCase):
    def test_real_am_at_nonzero_carrier_retains_logical_tone_order(self) -> None:
        # Construct the RF baseband independently from the correlator. Each
        # cosine occupies both sidebands about the specified offset carrier.
        tones = np.array([0, 15, 3, 12, 7, 8, 1, 14])
        relative_frequencies = (16 + tones) * TONE_SPACING
        phases = 2 * np.pi * relative_frequencies[:, None] * (
            np.arange(SAMPLES_PER_SYMBOL) / SAMPLE_RATE
        )
        envelope = (1.2 + np.cos(phases)).ravel()
        carrier = np.exp(
            2j * np.pi * AM_CARRIER
            * (INPUT_START + np.arange(len(envelope))) / SAMPLE_RATE
        )
        samples = envelope * carrier
        frequency = FrequencyTrack.fixed(center_hz=CENTER)
        clock = ClockTrack(INPUT_START, SAMPLES_PER_SYMBOL)
        options = _observer_options(frequency, clock)

        for mode in ("soft_sum", "peak_contrast"):
            with self.subTest(mode=mode):
                sideband = {"text_sideband_mode": mode, "am_carrier_hz": AM_CARRIER}
                coarse_serial = _observe_coarse_sidebands(
                    samples, 0, len(samples), SAMPLE_RATE, CENTER,
                    SAMPLES_PER_SYMBOL, TONE_SPACING,
                    **sideband, text_sideband_workers=1,
                )
                coarse_parallel = _observe_coarse_sidebands(
                    samples, 0, len(samples), SAMPLE_RATE, CENTER,
                    SAMPLES_PER_SYMBOL, TONE_SPACING,
                    **sideband, text_sideband_workers=2,
                )
                np.testing.assert_array_equal(coarse_serial, coarse_parallel)
                np.testing.assert_array_equal(np.argmax(coarse_serial, axis=1), tones)

                tracked = _observe_tracked_tones(
                    samples, input_start=INPUT_START, input_stop=INPUT_START + len(samples),
                    **options, **sideband,
                )
                np.testing.assert_array_equal(np.argmax(tracked["log_metrics"], axis=1), tones)
                self.assertFalse(tracked["erased"].any())

    def test_combining_alternately_damaged_bands_recovers_every_tone(self) -> None:
        tones = np.array([1, 9, 5, 13, 10, 2, 14, 6])
        time = np.arange(SAMPLES_PER_SYMBOL) / SAMPLE_RATE
        frequencies = (16 + np.arange(16)) * TONE_SPACING
        audio = np.exp(2j * np.pi * frequencies[:, None] * time)
        rows = []
        for index, tone in enumerate(tones):
            clear = np.full(16, 0.04)
            clear[tone] = 1.05
            impaired = np.full(16, 0.04)
            impaired[tone] = 0.14
            impaired[(tone + 6) % 16] = 0.84
            impaired[(tone + 9) % 16] = 0.81
            upper, lower = (clear, impaired) if index % 2 == 0 else (impaired, clear)
            # Independent fading and interferers applied after AM modulation.
            rows.append(1.8 * (upper @ audio) + 0.17 * (lower @ audio.conj()))
        envelope = np.asarray(rows).ravel()
        samples = envelope * np.exp(
            2j * np.pi * AM_CARRIER * np.arange(len(envelope)) / SAMPLE_RATE
        )
        track = FrequencyTrack.fixed(center_hz=CENTER)
        mirror = FrequencyTrack.fixed(center_hz=AM_CARRIER - MODEM_OFFSET)
        grid = {
            "input_start": 0,
            "input_stop": len(samples),
            "sample_rate": SAMPLE_RATE,
            "clock_track": ClockTrack(0, SAMPLES_PER_SYMBOL),
        }
        primary = _observe_tracked_tones(
            samples, **grid, frequency_track=track, tone_spacing_hz=TONE_SPACING
        )
        lower = _observe_tracked_tones(
            samples, **grid, frequency_track=mirror, tone_spacing_hz=-TONE_SPACING
        )
        for single in (primary, lower):
            self.assertEqual(np.count_nonzero(np.argmax(single["log_metrics"], axis=1) == tones), 4)
            self.assertEqual(np.count_nonzero(single["erased"]), 4)

        for mode in ("soft_sum", "peak_contrast"):
            with self.subTest(mode=mode):
                sideband = {"text_sideband_mode": mode, "am_carrier_hz": AM_CARRIER}
                tracked = _observe_tracked_tones(
                    samples, **grid, frequency_track=track, tone_spacing_hz=TONE_SPACING,
                    **sideband, retain_primary=True,
                )
                coarse = _log_tone_metrics(_observe_coarse_sidebands(
                    samples, 0, len(samples), SAMPLE_RATE, CENTER,
                    SAMPLES_PER_SYMBOL, TONE_SPACING,
                    **sideband, text_sideband_workers=1,
                ))
                np.testing.assert_array_equal(np.argmax(coarse, axis=1), tones)
                np.testing.assert_array_equal(np.argmax(tracked["log_metrics"], axis=1), tones)
                self.assertFalse(tracked["erased"].any())
                np.testing.assert_array_equal(tracked["primary_erased"], primary["erased"])
                np.testing.assert_allclose(
                    tracked["primary_log_metrics"], primary["log_metrics"], rtol=0, atol=1e-7
                )

    def test_irregular_chunks_and_checkpoint_restore_match_serial(self) -> None:
        clock = ClockTrack(INPUT_START, SAMPLES_PER_SYMBOL, rate_error_ppm=1_200)
        frequency = FrequencyTrack((
            FrequencyAnchor(INPUT_START, CENTER - 1.5, 0, "synthetic"),
            FrequencyAnchor(INPUT_START + 34_000, CENTER + 2.1, 0, "synthetic"),
        ))
        tones = [(7 * symbol + 5) % 16 for symbol in range(271)]
        intervals = [clock.interval(index) for index in range(len(tones))]
        samples = np.empty(intervals[-1][1] - INPUT_START, dtype=np.complex128)
        for (start, stop), tone in zip(intervals, tones):
            center = frequency.center_at((start + stop) // 2)
            relative_hz = center - AM_CARRIER + (tone - 7.5) * TONE_SPACING
            time = np.arange(stop - start) / SAMPLE_RATE
            shifted_am = (0.9 + 0.75 * np.cos(2 * np.pi * relative_hz * time + 0.3)) * np.exp(
                2j * np.pi * AM_CARRIER * np.arange(start, stop) / SAMPLE_RATE
            )
            samples[start - INPUT_START : stop - INPUT_START] = shifted_am

        for mode in ("soft_sum", "peak_contrast"):
            with self.subTest(mode=mode):
                options = {
                    **_observer_options(frequency, clock),
                    "text_sideband_mode": mode,
                    "am_carrier_hz": AM_CARRIER,
                }
                serial = FixedTrackToneObserver(**options).push(samples, input_start=INPUT_START)
                observer = FixedTrackToneObserver(**options, text_sideband_workers=2)
                actual = []
                sizes = (1, 257, 1_067, 3_443, 33, 7_709)
                cursor = 0
                chunk = 0
                while cursor < len(samples):
                    stop = min(cursor + sizes[chunk % len(sizes)], len(samples))
                    actual.extend(observer.push(samples[cursor:stop], input_start=INPUT_START + cursor))
                    if chunk in {0, 2, 4, 7}:
                        checkpoint = json.loads(json.dumps(observer.checkpoint()))
                        observer = FixedTrackToneObserver.restore(
                            checkpoint, **options, text_sideband_workers=2
                        )
                    cursor = stop
                    chunk += 1

                self.assertEqual(tuple(actual), serial)
                np.testing.assert_array_equal(
                    np.argmax([row.log_metrics for row in actual], axis=1), tones
                )
                self.assertEqual([row.input_interval for row in actual], intervals)
                self.assertLess(observer.maximum_retained_samples, 129)

    def test_checkpoint_binds_mode_and_carrier_but_equivalent_workers_can_resume(self) -> None:
        options = _observer_options(
            FrequencyTrack.fixed(center_hz=CENTER), ClockTrack(INPUT_START, SAMPLES_PER_SYMBOL)
        )
        sideband = {"text_sideband_mode": "soft_sum", "am_carrier_hz": AM_CARRIER}
        checkpoint = FixedTrackToneObserver(**options, **sideband).checkpoint()
        for changes in (
            {"text_sideband_mode": "single"},
            {"text_sideband_mode": "peak_contrast"},
            {"am_carrier_hz": AM_CARRIER + 1},
        ):
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(ValueError, "configuration changed"):
                    FixedTrackToneObserver.restore(checkpoint, **options, **(sideband | changes))
        resumed = FixedTrackToneObserver.restore(
            checkpoint, **options, **sideband, text_sideband_workers=2
        )
        self.assertEqual(resumed.checkpoint(), checkpoint)

    def test_mirror_bank_rejects_nyquist_aliasing(self) -> None:
        options = _observer_options(
            FrequencyTrack.fixed(center_hz=CENTER), ClockTrack(INPUT_START, SAMPLES_PER_SYMBOL)
        )
        # Choose the offset that puts the mirrored highest primary tone at -Fs/2.
        nyquist_carrier = (CENTER + 7.5 * TONE_SPACING - SAMPLE_RATE / 2) / 2
        FixedTrackToneObserver(
            **options, text_sideband_mode="soft_sum", am_carrier_hz=nyquist_carrier + 0.125
        )
        with self.assertRaisesRegex(ValueError, "mirrored MFSK tones.*Nyquist"):
            FixedTrackToneObserver(
                **options, text_sideband_mode="soft_sum", am_carrier_hz=nyquist_carrier
            )
        with self.assertRaisesRegex(ValueError, "mirrored MFSK tones.*Nyquist"):
            _observe_coarse_sidebands(
                np.ones(SAMPLES_PER_SYMBOL), 0, SAMPLES_PER_SYMBOL, SAMPLE_RATE,
                CENTER, SAMPLES_PER_SYMBOL, TONE_SPACING, text_sideband_mode="soft_sum",
                am_carrier_hz=nyquist_carrier - 0.125, text_sideband_workers=1,
            )

    def test_primary_bank_cannot_alias_even_when_its_mirror_is_in_band(self) -> None:
        options = _observer_options(
            FrequencyTrack.fixed(center_hz=4_200), ClockTrack(INPUT_START, SAMPLES_PER_SYMBOL)
        )
        with self.assertRaisesRegex(ValueError, "primary MFSK tones.*Nyquist"):
            FixedTrackToneObserver(
                **options, text_sideband_mode="soft_sum", am_carrier_hz=1_600
            )

    def test_carrier_must_remain_outside_the_primary_comb(self) -> None:
        clock = ClockTrack(INPUT_START, SAMPLES_PER_SYMBOL)
        fixed = FrequencyTrack.fixed(center_hz=CENTER)
        highest_primary_tone = CENTER + 7.5 * TONE_SPACING
        for carrier in (CENTER, highest_primary_tone):
            with self.subTest(carrier=carrier):
                with self.assertRaisesRegex(ValueError, "one side of the AM carrier"):
                    FixedTrackToneObserver(
                        **_observer_options(fixed, clock), text_sideband_mode="soft_sum",
                        am_carrier_hz=carrier,
                    )
        # The entire primary bank may be on the lower side of the carrier.
        FixedTrackToneObserver(
            **_observer_options(fixed, clock), text_sideband_mode="soft_sum",
            am_carrier_hz=highest_primary_tone + 0.125,
        )

        crossing_track = FrequencyTrack((
            FrequencyAnchor(INPUT_START, 1_000, 0, "synthetic"),
            FrequencyAnchor(INPUT_START + 4_000, 2_600, 0, "synthetic"),
        ))
        with self.assertRaisesRegex(ValueError, "one side of the AM carrier"):
            FixedTrackToneObserver(
                **_observer_options(crossing_track, clock), text_sideband_mode="soft_sum",
                am_carrier_hz=1_800,
            )


if __name__ == "__main__":
    unittest.main()
