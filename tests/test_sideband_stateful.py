from __future__ import annotations

import copy
from dataclasses import replace
import json
import unittest
from unittest import mock

import numpy as np

from grampy import stateful_pipeline
from grampy.mfsk_encode import iter_framed_text_tones
from grampy.stateful_pipeline import P11DTextEvidencePass, decode_p11d_text_region
from grampy.text_decode import StatefulToneObservation
from grampy.tracking import ClockTrack, FrequencyTrack


RATE = 8_000.0
CENTER = 1_515.625
CARRIER = 125.0
SPACING = 31.25
SYMBOL_SAMPLES = 256


def _clock(start: int = 0) -> ClockTrack:
    return ClockTrack(epoch_input_sample=float(start), samples_per_symbol=SYMBOL_SAMPLES)


def _iq_for_tones(
    tones: tuple[int, ...], *, weak_primary_contrast: bool = False
) -> np.ndarray:
    """Generate two coherent sidebands from project-authored tone sequences."""
    primary_hz = CENTER + (np.asarray(tones) - 7.5) * SPACING
    mirror_hz = 2.0 * CARRIER - primary_hz
    primary_phase = np.cumsum(np.repeat(primary_hz, SYMBOL_SAMPLES)) * (2 * np.pi / RATE)
    mirror_phase = np.cumsum(np.repeat(mirror_hz, SYMBOL_SAMPLES)) * (2 * np.pi / RATE)
    primary = np.exp(1j * primary_phase)
    if weak_primary_contrast:
        bank = CENTER + (np.arange(16) - 7.5) * SPACING
        time = np.arange(1, SYMBOL_SAMPLES + 1) / RATE
        interference = np.exp(2j * np.pi * bank[:, None] * time).sum(axis=0)
        # A primary winner has 1.44 times the runner-up and median power.
        primary = 0.2 * primary + np.tile(interference, len(tones))
    return primary + 0.8 * np.exp(1j * mirror_phase)


class StatefulSidebandTests(unittest.TestCase):
    def test_repeated_loss_keeps_wire_and_header_coordinates_on_observer_clock(self):
        for mode, period in (("MFSK32", 256), ("MFSK64", 128)):
            with self.subTest(mode=mode):
                clock = ClockTrack(321.25, period, rate_error_ppm=91.0)
                tones = list(iter_framed_text_tones(
                    mode=mode, text_parts=(b"Return to the channel. " * 9,),
                ))
                burst = tones + [None] * 15
                observations = [
                    StatefulToneObservation(
                        i, clock.interval(i),
                        tuple(15.0 if j == tone else 0.0 for j in range(16)),
                        15.0, 0.0, tone is None,
                    )
                    for i, tone in enumerate(burst * 2 + tones)
                ]
                receiver = stateful_pipeline.StatefulBoundedTextReceiver(
                    mode=mode, orientation="normal",
                )
                # Restore within the first loss and within the recovered burst.
                cuts = (0, len(burst) - 1, len(burst) + 32, len(observations))
                raw = []
                for start, stop in zip(cuts, cuts[1:]):
                    raw.extend(receiver.push(observations[start:stop]).text_events)
                    receiver = receiver.restore(receiver.checkpoint())
                raw.extend(receiver.finish_epoch().text_events)
                for epoch in (2, 3):
                    offset = (epoch - 1) * len(burst)
                    events = stateful_pipeline.adapt_stateful_text_events(
                        [event for event in raw if event["text_epoch"] == epoch],
                        mode_segment_id="test", clock_track=clock,
                    )
                    self.assertTrue(events)
                    for event in events:
                        self.assertGreaterEqual(
                            event["wire_interval"]["start"], clock.interval(offset)[0],
                        )
                        # Two decoded bits per symbol. The next bit recognizes
                        # the word, and only the odd lane has zero delay.
                        stop_bit = event["provenance"]["decoded_bit_interval"]["stop"]
                        symbol = offset + (stop_bit + 1) // 2
                        self.assertEqual(event["provenance"]["recognized_symbol"], symbol)
                        self.assertEqual(event["wire_interval"]["stop"], clock.interval(symbol)[0])

    def setUp(self) -> None:
        self.frequency_track = FrequencyTrack.fixed(center_hz=CENTER)
        self.clock_track = _clock()

    def text_pass(self, **options) -> P11DTextEvidencePass:
        return P11DTextEvidencePass(
            sample_rate=RATE,
            tone_spacing_hz=SPACING,
            frequency_track=self.frequency_track,
            clock_track=self.clock_track,
            orientation="normal",
            **options,
        )

    def restore(self, checkpoint) -> P11DTextEvidencePass:
        return P11DTextEvidencePass.restore(
            checkpoint,
            frequency_track=self.frequency_track,
            clock_track=self.clock_track,
        )

    @staticmethod
    def finish(receiver: P11DTextEvidencePass) -> tuple:
        return receiver.close_epoch("caller_cut", reopen=False).text_events

    def test_resume_and_failed_push_preserve_combined_text_across_chunks(self) -> None:
        payload = b"New field notes"
        iq = _iq_for_tones(tuple(iter_framed_text_tones(text_parts=(payload,), mode="MFSK32")))
        options = {"text_sideband_mode": "soft_sum", "am_carrier_hz": CARRIER}
        serial = self.text_pass(**options)
        expected = serial.push(iq, input_start=0).text_events + self.finish(serial)
        recovered = bytes(event["octet"] for event in expected if event["octet"] is not None)
        self.assertIn(payload, recovered)

        parallel = self.text_pass(**options, text_sideband_workers=2)
        stop = 39 * SYMBOL_SAMPLES + 19
        actual = parallel.push(iq[:stop], input_start=0).text_events
        checkpoint = json.loads(json.dumps(parallel.checkpoint()))
        self.assertEqual(checkpoint["configuration"]["text_sideband_workers"], 2)
        resumed = self.restore(checkpoint)
        self.assertEqual(resumed.state_digest(), parallel.state_digest())
        # Neither an exported checkpoint nor the caller's restore input can
        # mutate the receivers' privately shared rollback history.
        exported = parallel.checkpoint()
        self.assertTrue(exported["transition_crossovers"])
        exported["transition_crossovers"][0]["symbol_index"] = -1
        self.assertEqual(parallel.checkpoint(), checkpoint)
        restore_input = copy.deepcopy(checkpoint)
        independent = self.restore(restore_input)
        restore_input["transition_crossovers"][0]["symbol_index"] = -1
        self.assertEqual(independent.checkpoint(), checkpoint)

        for option, value in (("am_carrier_hz", 100.0), ("text_sideband_mode", "peak_contrast")):
            with self.subTest(option=option):
                incompatible = copy.deepcopy(checkpoint)
                incompatible["configuration"][option] = value
                with self.assertRaisesRegex(ValueError, "observer configuration changed"):
                    self.restore(incompatible)

        next_stop = stop + 3 * SYMBOL_SAMPLES + 85
        with mock.patch.object(resumed._receiver, "push", side_effect=RuntimeError("probe")):
            with self.assertRaisesRegex(RuntimeError, "probe"):
                resumed.push(iq[stop:next_stop], input_start=stop)
        after_failure = resumed.checkpoint()
        self.assertEqual(after_failure["accounting"]["rollback_count"], 1)
        after_failure["accounting"]["rollback_count"] = 0
        self.assertEqual(after_failure, checkpoint)

        actual += resumed.push(iq[stop:next_stop], input_start=stop).text_events
        actual += resumed.push(iq[next_stop:], input_start=next_stop).text_events
        actual += self.finish(resumed)
        self.assertEqual(actual, expected)
        self.assertEqual(
            resumed.transition_clock_before(len(iq)), serial.transition_clock_before(len(iq))
        )

    def test_restore_rejects_incomplete_primary_sideband_observations(self) -> None:
        receiver = self.text_pass(text_sideband_mode="soft_sum", am_carrier_hz=CARRIER)
        receiver.push(_iq_for_tones((7,)), input_start=0)
        checkpoint = receiver.checkpoint()
        for field in ("primary_log_metrics", "primary_erased"):
            with self.subTest(missing=field):
                malformed = copy.deepcopy(checkpoint)
                del malformed["transition_crossover_stream"]["previous_observation"][field]
                with self.assertRaisesRegex(ValueError, "primary-sideband checkpoint observation"):
                    self.restore(malformed)
        malformed = copy.deepcopy(checkpoint)
        malformed["transition_crossover_stream"]["previous_observation"]["primary_log_metrics"] = [
            0.0
        ] * 15
        with self.assertRaisesRegex(ValueError, "primary-sideband checkpoint observation"):
            self.restore(malformed)

    def test_transition_clock_uses_the_primary_sideband_in_both_erasure_policies(self) -> None:
        iq = _iq_for_tones((3, 12, 7, 5, 14, 2) * 3)
        for policy in ("none", "measure"):
            with self.subTest(policy=policy):
                single = self.text_pass(erasure_policy=policy)
                single.push(iq, input_start=0)
                old_checkpoint = single.checkpoint()
                self.assertNotIn("text_sideband_mode", old_checkpoint["configuration"])
                self.assertNotIn("primary_timing_erasure_policy", old_checkpoint["configuration"])
                self.assertNotIn("sideband", single.diagnostics())
                self.assertEqual(self.restore(old_checkpoint).checkpoint(), old_checkpoint)

                fused = self.text_pass(
                    erasure_policy=policy, text_sideband_mode="peak_contrast",
                    am_carrier_hz=CARRIER,
                )
                fused.push(iq, input_start=0)
                clock, evidence, covariance = fused.transition_clock_before(len(iq))
                single_clock, single_evidence, single_covariance = single.transition_clock_before(
                    len(iq)
                )
                self.assertIsNotNone(single_clock)
                self.assertEqual(evidence.pop("tone_sequence_source"), "adjacent_primary_sideband_winners")
                self.assertEqual(evidence.pop("primary_timing_erasure_policy"), policy)
                self.assertEqual((clock, evidence, covariance), (
                    single_clock, single_evidence, single_covariance,
                ))

    def test_region_keeps_both_candidates_combined_after_picture_rollback(self) -> None:
        iq = _iq_for_tones((3, 12, 7, 5) * 16, weak_primary_contrast=True)
        reads = []
        passes = []

        def reader(start, stop):
            reads.append((start, stop))
            return iq[start:stop]

        def establish_tracks(_reader, *, input_start, **_):
            return self.frequency_track, _clock(input_start), {
                "maximum_materialized_iq_samples": 0,
            }

        class PictureDecisionPass(P11DTextEvidencePass):
            def __init__(self, **options):
                super().__init__(**options)
                passes.append(self)

            def push(self, samples, *, input_start):
                result = super().push(samples, input_start=input_start)
                source = self.frequency_track.anchors[0].source
                if input_start == len(samples) == RATE and source == "coarse_acquisition":
                    # Report the decision after the raster begins to force rollback.
                    return replace(result, picture_headers=({
                        "source_input_interval": {"start": 0, "stop": 448},
                        "height": 1,
                        "width": 32,
                        "color": False,
                        "samples_per_component": 8,
                    },))
                return result

        options = {
            "text_sideband_mode": "peak_contrast",
            "am_carrier_hz": CARRIER,
            "text_sideband_workers": 2,
        }
        with (
            mock.patch.object(stateful_pipeline, "P11DTextEvidencePass", PictureDecisionPass),
            mock.patch.object(stateful_pipeline, "plan_received_tracks_from_reader", establish_tracks),
        ):
            result = decode_p11d_text_region(
                reader, input_start=0, input_stop=len(iq), sample_rate=RATE,
                mode="MFSK32", center_hz=CENTER, orientation="normal",
                block_samples=int(RATE), **options,
            )

        self.assertEqual(reads, [(0, 8000), (8000, 16000), (8000, 8448), (8704, len(iq))])
        self.assertEqual(
            {
                (receiver.clock_track.epoch_input_sample, receiver.frequency_track.anchors[0].source)
                for receiver in passes
            },
            {
                (0.0, "coarse_acquisition"), (0.0, "fixed"),
                (8704.0, "post_picture_coarse_reacquisition"), (8704.0, "fixed"),
            },
        )
        for receiver in passes:
            self.assertEqual(receiver.erasure_policy, "measure")
            configuration = receiver.checkpoint()["configuration"]
            self.assertEqual({name: configuration[name] for name in options}, options)
            receiver_source = receiver.frequency_track.anchors[0].source
            _, timing, _ = receiver.transition_clock_before(len(iq))
            if "coarse" in receiver_source:
                self.assertEqual(configuration["primary_timing_erasure_policy"], "none")
                self.assertGreater(timing["eligible_transition_count"], 0)
            else:
                self.assertEqual(configuration["primary_timing_erasure_policy"], "measure")
                self.assertEqual(timing["eligible_transition_count"], 0)
        diagnostics = result.diagnostics["bounded_organization"]["text_pass"]
        self.assertEqual(diagnostics["picture_epoch_count"], 1)
        self.assertEqual(result.diagnostics["tone_evidence"]["sideband"], {
            "mode": "peak_contrast", "am_carrier_hz": CARRIER,
        })
