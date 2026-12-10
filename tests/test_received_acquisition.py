import hashlib
import json
import os
from pathlib import Path
import unittest

import numpy as np

from grampy.api import DecodeConfig, decode_iq_products
from grampy.burst_timing import burst_boundaries
from grampy.rsid import encode_rsid
from scipy.signal import resample_poly
from grampy.rsid_recovery import extended_candidate
from tests.suites import data_test


SAMPLES = Path(os.environ.get("GRAMPY_TEST_SAMPLES", Path(__file__).resolve().parents[1] / "tests/samples"))
CORPUS = SAMPLES / "received-corpus"


class BurstTimingTest(unittest.TestCase):
    def test_relock_requires_a_change_in_symbol_phase(self):
        rate, period, center = 16000, 512, 1460
        rng = np.random.default_rng(47)

        def signal(tones):
            frequencies = center + (tones - 7.5) * rate / period
            phase = (2 * np.pi / rate) * np.cumsum(np.repeat(frequencies, period))
            return np.exp(1j * phase)

        first = signal(np.r_[rng.integers(0, 16, 210), np.zeros(20)])
        second = signal(np.r_[np.zeros(20), rng.integers(0, 16, 210)])
        for offset in (0, period // 2):
            with self.subTest(offset=offset):
                silence = np.zeros(24 * period + offset)
                iq = np.concatenate((first, silence, second))
                cuts = burst_boundaries(iq, center, rate)
                if offset:
                    self.assertEqual(len(cuts), 1)
                    self.assertTrue(len(first) <= cuts[0] < len(first) + len(silence))
                else:
                    self.assertEqual(cuts, [])


class ExtendedIdTest(unittest.TestCase):
    def test_ambiguous_extended_id_requires_sustained_fast_payload(self):
        rate = 11025
        symbol = 1024
        center = 1630
        iq = np.zeros(20 * rate, dtype=np.complex64)
        secondary = encode_rsid(620)
        for index in (2, 6, 12):
            secondary[index] = (secondary[index] + 3) % 16
        for start, word in ((symbol, encode_rsid(6)), (26 * symbol, secondary)):
            frequencies = center + (np.array(word) - 7) * rate / symbol
            phase = np.cumsum(np.repeat(frequencies, symbol)) * (2 * np.pi / rate)
            iq[start:start + len(phase)] = np.exp(1j * phase)
        payload_start = 41 * symbol
        rng = np.random.default_rng(927)
        for mode, period in (("quiet", None), ("MFSK32", 512), ("MFSK64", 256)):
            with self.subTest(payload=mode):
                if period:
                    tones = rng.integers(0, 16, size=1000)
                    frequencies = center + (tones - 7.5) * 16000 / period
                    samples = np.exp(2j * np.pi * np.cumsum(np.repeat(frequencies, period)) / 16000)
                    converted = resample_poly(samples, 441, 640)
                    count = min(len(converted), len(iq) - payload_start)
                    iq[payload_start:payload_start + count] = converted[:count]
                recovered = extended_candidate(iq, symbol, center, "normal")
                if mode == "MFSK64":
                    self.assertIsNotNone(recovered)
                else:
                    self.assertIsNone(recovered)


class ReceivedAcquisitionTest(unittest.TestCase):
    def replay(self, identifier, *, stop=None):
        casefile = CORPUS / "cases" / identifier / "case.json"
        case = json.loads(casefile.read_text())
        folder = CORPUS / "sources" / case["source_capture_id"]
        paths = [folder / "capture.sigmf-meta", folder / "capture.sigmf-data"]
        inventory = json.loads((Path(__file__).resolve().parents[1] /
                                "tests/fixtures/sidecar-v1.json").read_text())
        hashes = {r["path"]: r["sha256"] for r in inventory["files"]}
        for path in [casefile, *paths]:
            with path.open("rb") as stream:
                self.assertEqual(hashlib.file_digest(stream, "sha256").hexdigest(),
                                 hashes[path.relative_to(SAMPLES).as_posix()])
        manifest = decode_iq_products(meta_path=paths[0], data_path=paths[1],
                                      start_sample=case["interval"]["start_sample"],
                                      stop_sample=stop or case["interval"]["stop_sample"],
                                      config=DecodeConfig(mode="auto")).text_manifest
        return case, manifest["mode_segments"]

    @data_test("received")
    def test_lower_sideband_recovers_single_closing_id(self):
        case, segments = self.replay("winb-20261022-closing-lower")
        self.assertEqual([s["mode"] for s in segments], ["MFSK32"])
        self.assertAlmostEqual(segments[0]["interval"]["start"] / 16000,
                               case["expected"]["capture_sec"] + 15*1024/11025, delta=1)

    @data_test("received")
    def test_extended_id_confirms_following_payload(self):
        case, segments = self.replay("wrmi-20261210-extended-rsid")
        self.assertEqual([s["mode"] for s in segments], ["MFSK64"])
        text = "".join(i.get("text", "") for i in segments[0]["items"])
        self.assertIn(case["reviewed_text"]["passage"], text)

    @data_test("received")
    def test_intro_and_article_survive_extending_input(self):
        for stop in (240 * 16000, 305 * 16000):
            with self.subTest(stop=stop):
                case, segments = self.replay("wrmi-20261210-intro-timing", stop=stop)
                self.assertEqual([s["mode"] for s in segments], ["MFSK32"])
                text = "".join(i.get("text", "") for i in segments[0]["items"])
                for passage in case["reviewed_text"].values():
                    self.assertIn(passage, text)
