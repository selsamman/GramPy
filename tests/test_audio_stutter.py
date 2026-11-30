"""Project-authored signals. No recordings, truth or October inputs required."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from tests.suites import data_test

import numpy as np
from scipy.io import wavfile

from grampy.api import DecodeConfig, decode_iq
from grampy.mfsk_segment_encode import encode_mfsk_segment_wav
from grampy.picture_encode import NormalizedPicture
from grampy.picture_decode import (
    ComponentClock, PictureJob, PictureRangeConfig, PictureSampleSource,
    _fractional_component_frequencies, decode_picture_component_ranges,
)
from grampy.stutter import EnergyMonitor, Recovery, index_steps, picture_steps
from grampy.sigmf import SigmfRecording, inspect_samples
from grampy.text_encode import StatefulTextToneEncoder
from grampy.mfsk_segment_encode import _flush_tones


RATE = 16000
MESSAGE = b"Cloud maps show seven blue wells. Count each mark twice. " * 4


def monitor(z, block, origin=0):
    scan = EnergyMonitor(RATE,origin)
    for i in range(0,len(z),block):
        scan.push(z[i:i+block])
    scan.finish_interval()
    return Recovery(scan.warnings,scan.total)


def raster_input(mode, color):
    # Rows share an irregular horizontally textured skyline, with a slow vertical gradient.
    width,height = 221,68
    rng = np.random.default_rng(663)
    bases = [np.interp(np.arange(width),np.arange(0,width+4,4),rng.integers(30,220,len(np.arange(0,width+4,4)))) for _ in range(3 if color else 1)]
    values = np.asarray([[np.clip(base+(row%17)//3,0,255) for base in bases] for row in range(height)],dtype=np.uint8)
    spacing = 62.5 if mode=="MFSK64" else 31.25
    symbol = round(RATE/spacing)
    raster = np.repeat(1500+(values.flatten().astype(float)-128)*spacing*15/256,16)
    flush = np.repeat(1500+(np.array(_flush_tones(StatefulTextToneEncoder(mode)))-7.5)*spacing,symbol)
    f = np.r_[np.full(1600,1500.),raster,flush,np.full(1600,1500.)]
    return np.exp(2j*np.pi*np.cumsum(f)/RATE).astype('c8'),values


class AudioStutterTests(unittest.TestCase):
    def test_color_and_grayscale_raster_steps_and_damage_controls(self):
        for mode,color in [('MFSK32',False),('MFSK64',True)]:
            iq,truth = raster_input(mode,color)
            height,planes,width = truth.shape
            epoch = 1600
            block = 16384
            a,b = block*2-43,epoch+width*planes*16*44+23
            cases = {
                'clean':iq,
                'insert':np.r_[iq[:a],np.zeros(103,'c8'),iq[a:b],np.zeros(137,'c8'),iq[b:]],
                'mute':iq.copy(),
                'loss':np.r_[iq[:a],iq[a+103:]],
            }
            cases['mute'][a:a+103] = 0
            for label,z in cases.items():
                with self.subTest(mode=mode,label=label):
                    evidence=monitor(z,block)
                    shift=picture_steps(evidence,lambda lo,hi:z[lo:hi],(0,len(z)),
                                        epoch,truth.size,width,color,16,RATE,1500,mode,False,False)
                    if label!='insert':
                        self.assertFalse(shift,evidence.report())
                        if label=='mute':
                            self.assertGreater(evidence.total,0)
                        continue
                    self.assertEqual(len(shift),2,evidence.report())
                    np.testing.assert_allclose([s[2] for s in shift],[103,137],atol=5)
                    mapped=ComponentClock(epoch,16,steps=index_steps(epoch,16,shift))
                    self.assertAlmostEqual(mapped.boundary(truth.size),epoch+truth.size*16+240,delta=7)
                    f,_,intervals=_fractional_component_frequencies(z,truth.size,RATE,
                            component_clock=mapped,center_hz=1500,bandwidth_hz=15*(62.5 if color else 31.25),
                            estimator="bounded_correlation",component_window="full_hann")
                    decoded=128+(f-1500)*256/(15*(62.5 if color else 31.25))
                    self.assertLess(np.mean(np.abs(decoded-truth.flatten())),3.0)
                    self.assertTrue(all(x[1]<=y[0] for x,y in zip(intervals,intervals[1:])))
                    self.assertEqual(evidence.extra_samples,0)

    def test_worker_range_maps_each_insert_once_in_original_coordinates(self):
        origin, period, count = 50_003, 16, 1000
        values = np.arange(count) % 190 + 25
        frequencies = 1500 + (values - 128) * 937.5 / 256
        iq = np.exp(2j*np.pi*np.cumsum(np.repeat(frequencies, period))/RATE).astype("c8")
        # One insertion at the range boundary and one inside the subsequent range.
        breaks = ((250, 109), (467, 73))
        for index, lag in reversed(breaks):
            iq = np.concatenate((iq[:index*period], np.zeros(lag, "c8"), iq[index*period:]))
        clock = ComponentClock(origin, period, steps=breaks)
        source = PictureSampleSource(origin, origin+len(iq), "authored-ramp",
                                     lambda lo,hi: iq[lo-origin:hi-origin])
        job = PictureJob("ramp", source.identity, source.input_start, source.input_stop,
                         count, clock, RATE, 1500., 937.5, "normal", "bounded_correlation",
                         "full_hann", "none")
        for workers in (1, 2):
            result = decode_picture_component_ranges(job, source, PictureRangeConfig(
                workers=workers, components_per_range=250, max_in_flight_ranges=workers))
            expected_starts = origin + np.arange(count)*period
            for index, lag in breaks:
                expected_starts[index:] += lag
            np.testing.assert_array_equal(result.component_intervals,
                                          np.column_stack((expected_starts,expected_starts+period)))
            np.testing.assert_allclose(result.frequencies, frequencies, atol=1.5)

    def test_picture_only_candidate_leaves_text_recovery_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for mode in ("MFSK32", "MFSK64"):
                encoded = encode_mfsk_segment_wav(contents=(MESSAGE,), output_path=folder / f"{mode}.wav",
                                                  mode=mode, sample_rate_hz=RATE)
                _, pcm = wavfile.read(encoded.output_path)
                iq = pcm.astype("complex64") / 32768
                start = round(len(iq) * .46)
                iq = np.r_[iq[:start], np.zeros(103, "c8"), iq[start:]]
                meta, data = folder / "capture.sigmf-meta", folder / "capture.sigmf-data"
                meta.write_text(json.dumps({"global": {"core:datatype": "cf32_le", "core:sample_rate": RATE},
                                            "captures": [{"core:sample_start": 0}]}))
                iq.astype("<c8").tofile(data)
                result = decode_iq(meta_path=meta, data_path=data, config=DecodeConfig(
                    mode=mode, orientation="normal", center_hz=1500, block_samples=4093))
                evidence = result["diagnostics"]["audio_stutter"]
                self.assertGreater(evidence["warning_count"], 0)
                self.assertEqual(evidence["checks"], [])
                self.assertIn(MESSAGE.strip().decode(), result["text_summary"]["text"])


# Timing landmarks and lags below are measurements in input samples. The
# received waveform and the provider's picture stay in the installed sidecar.


class ReceivedStutterTests(unittest.TestCase):
    def picture_evidence(self, transmission, program, order, epoch, start, stop):
        samples = Path(os.environ.get("GRAMPY_TEST_SAMPLES", Path(__file__).resolve().parent / "samples"))
        corpus = samples / "received-corpus"
        capture = corpus / "sources" / transmission / "capture"
        descriptor = next(p for p in json.loads((corpus / "programs" / program / "program.json").read_text())["pictures"]
                          if p["order"] == order)
        recording = SigmfRecording.open(capture.with_suffix(".sigmf-meta"), capture.with_suffix(".sigmf-data"),
                                        start_sample=start, stop_sample=stop)
        policy = json.loads((Path(__file__).resolve().parent / "fixtures/broadcast-baseline.json").read_text())
        hashes = recording.hashes()
        for key,extension in (("metadata_sha256","sigmf-meta"),("data_sha256","sigmf-data")):
            self.assertEqual(hashes[key],policy["inputs"][f"sources/{capture.parent.name}/capture.{extension}"])
        monitor = EnergyMonitor(recording.sample_rate,recording.requested_start)
        inspect_samples(recording,262144,monitor)
        monitor.finish_interval()
        evidence = Recovery(monitor.warnings,monitor.total)
        count = descriptor["width"] * descriptor["height"] * (3 if descriptor["color"] else 1)
        component = descriptor["samples_per_component"]*recording.sample_rate/8000
        steps = picture_steps(evidence,recording.read_complex64,(recording.requested_start,recording.requested_stop),
                              epoch,count,descriptor["width"],descriptor["color"],component,
                              recording.sample_rate,1499.25,"MFSK64",False,True)
        self.assertLess(evidence.extra_samples, recording.requested_stop - recording.requested_start)
        return steps, evidence

    @data_test("received")
    def test_july22_picture_seven_resolves_two_iq_timing_steps(self):
        steps, evidence = self.picture_evidence("wrmi-20260722T133008Z-15770000", "458", 7,
                                                71997058.29919991, 71901058, 75922500)
        self.assertEqual(len(steps), 2, evidence.report())
        np.testing.assert_allclose([s[0] for s in steps],[73074322,74761042],atol=90)
        np.testing.assert_allclose([s[2] for s in steps],[494,440],atol=21)

    @data_test("received")
    def test_sicily_flush_confirms_step_longer_than_energy_warning(self):
        steps, evidence = self.picture_evidence("wrmi-20260729T133010Z-15770000", "459", 10,
                                                70860316.05462988, 70716000, 74180380)
        self.assertEqual(len(steps), 1, evidence.report())
        start, stop, delay = steps[0]
        self.assertAlmostEqual(start, 72277440, delta=96)
        self.assertAlmostEqual(delay, 1110, delta=48)
        self.assertGreater(delay - (stop - start), 7 * 48)
