"""The full-broadcast gate must reject degradation and incomplete evidence."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from argparse import Namespace
from unittest.mock import patch

loader = importlib.machinery.SourceFileLoader("broadcast_regression", str(Path(__file__).resolve().parents[1] / "tools/broadcast-regression"))
spec = importlib.util.spec_from_loader(loader.name, loader)
regression = importlib.util.module_from_spec(spec)
loader.exec_module(regression)


class BroadcastGateTests(unittest.TestCase):
    def test_candidate_without_override_uses_automatic_carrier(self):
        candidate = regression.candidate_configuration(
            Namespace(text_sideband_mode="soft_sum", text_sideband_workers=2, am_carrier_map=None),
            {"decode_arguments": [], "cases": [{"transmission": "authored"}]},
        )
        self.assertEqual(candidate, {"text_sideband_mode": "soft_sum", "text_sideband_workers": 2,
                                     "am_carrier_offsets_hz": {}})
        self.assertEqual(regression.candidate_arguments(candidate, "authored"), [])

    def test_changed_iq_with_same_file_size_fails_real_preflight(self):
        with tempfile.TemporaryDirectory() as name:
            corpus = Path(name)
            source = corpus / "sources/test"
            source.mkdir(parents=True)
            data = source / "capture.sigmf-data"
            data.write_bytes(b"original")
            item = {"path": data.name, "bytes": data.stat().st_size, "sha256": regression.digest(data)}
            (corpus / "corpus.json").write_text(json.dumps({"sources": [{"id": "test", "artifacts": {"data": item}}]}))
            data.write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "changed corpus source"):
                regression.preflight(corpus, {"cases": [{"program": "1", "transmission": "test"}]})

    def test_worse_coverage_missing_picture_and_one_damaged_image_each_fail(self):
        baseline = {"text_cer": .1, "text_coverage": .9, "pictures_detected": 2,
                    "picture_1_raw_mae": 10, "picture_2_raw_mae": 30}
        self.assertEqual(regression.compare(baseline, baseline), [])
        for key, value in [("text_coverage", .89), ("pictures_detected", 1), ("picture_1_raw_mae", 11)]:
            with self.subTest(key=key):
                current = dict(baseline, **{key: value})
                self.assertTrue(regression.compare(current, baseline))
        # An improvement in another picture cannot hide the damaged one.
        self.assertTrue(regression.compare(dict(baseline, picture_1_raw_mae=11, picture_2_raw_mae=1), baseline))

    def test_greater_coverage_and_worse_cer_flag_increased_unmatched_output_for_review(self):
        baseline = {"text_coverage": .90, "text_cer": .10, "text_insertions": 1, "text_unmatched_output": 4}
        current = {"text_coverage": .92, "text_cer": .12, "text_insertions": 3, "text_unmatched_output": 5}
        increases = []
        self.assertEqual(regression.compare(current, baseline, text_output_increases=increases), [])
        self.assertEqual(increases, [{"metric": "text_unmatched_output", "baseline": 4, "current": 5, "increase": 1}])
        increases.clear()
        self.assertEqual(regression.compare(dict(current, text_unmatched_output=4), baseline,
                                            text_output_increases=increases), [])
        self.assertEqual(increases, [])

    def test_missing_or_nonfinite_metric_cannot_pass(self):
        for metric in ("text_cer", "text_coverage", "text_insertions", "text_unmatched_output"):
            with self.subTest(metric=metric):
                baseline = {metric: 1}
                self.assertTrue(regression.compare({}, baseline))
                self.assertTrue(regression.compare({metric: float("nan")}, baseline))
                self.assertTrue(regression.compare(baseline, {metric: float("inf")}))
        invalid_score = {"decoder": "radiogram-direct-iq", "text": {"character_error_rate": 0, "reference_coverage": 1,
                         "insertions": 0, "total_unmatched_output": 0},
                         "acquisition": {"exact": True, "missed_count": 0, "false_count": 0},
                         "picture_summary": {"detected": 1, "pixel_scored": 0},
                         "pictures": [{"order": 1, "event_status": "detected", "completion_status": "complete",
                                       "pixel_score": {"status": "error_truth_artifact_missing"}}]}
        with self.assertRaisesRegex(ValueError, "uncomputable picture score"):
            regression.metrics(invalid_score)

    def test_picture_mae_reports_every_increase_and_fails_above_one_percent(self):
        baseline = {"picture_1_raw_mae": 100, "picture_1_aligned_mae": 100,
                    "picture_2_raw_mae": 0, "picture_2_aligned_mae": 10,
                    "picture_3_raw_mae": 10}
        current = {"picture_1_raw_mae": 101, "picture_1_aligned_mae": 101.01,
                   "picture_2_raw_mae": 0.001, "picture_2_aligned_mae": 9.9,
                   "picture_3_raw_mae": 10.0000000001}
        increases = []
        failures = regression.compare(current, baseline, mae_increases=increases)
        self.assertEqual(len(failures), 2)
        self.assertEqual({entry["metric"]: entry["gate_failed"] for entry in increases}, {
            "picture_1_raw_mae": False, "picture_1_aligned_mae": True,
            "picture_2_raw_mae": True, "picture_3_raw_mae": False,
        })
        self.assertIsNone(increases[2]["relative_increase"])

    def test_missing_corpus_fails_before_any_decode_and_writes_failed_report(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            policy = root / "policy.json"
            policy.write_text('{"schema": "grampy-broadcast-policy.v1", "decode_arguments": [], '
                              '"cases": [{"program": "1", "transmission": "test"}]}')
            with patch.object(regression, "run") as decode:
                self.assertEqual(regression.main(["--corpus", str(root / "missing"),
                    "--policy", str(policy), "--output", str(root / "out")]), 1)
                decode.assert_not_called()
            report = json.loads((root / "out/result.json").read_text())
            self.assertFalse(report["computable"])
            self.assertFalse(report["passed"])
            self.assertIn("missing/corpus.json", report["error"])

    def test_changed_truth_or_reference_fails_before_decode(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            policy = root / "policy.json"
            policy.write_text('{"schema": "grampy-broadcast-policy.v1", "decode_arguments": [], '
                              '"cases": [{"program": "1", "transmission": "test"}]}')
            baseline = root / "baseline.json"
            baseline.write_text(json.dumps({"schema": "grampy-broadcast-baseline.v1", "policy": json.loads(policy.read_text()), "inputs": {"truth": "old-hash"}}))
            with patch.object(regression, "preflight", return_value={"truth": "new-hash"}), patch.object(regression, "run") as decode:
                self.assertEqual(regression.main(["--policy", str(policy), "--baseline", str(baseline),
                                                 "--output", str(root / "out")]), 1)
                decode.assert_not_called()
            self.assertIn("inputs or policy changed", regression.read(root / "out/result.json")["error"])

    def test_invalid_carrier_maps_and_single_side_workers_fail_before_decode(self):
        cases = [
            ("single", 1, "{}", "require a combined"),
            ("single", 2, None, "require a combined"),
            ("soft_sum", 1, "[1]", "must be a JSON object"),
            ("soft_sum", 1, '{"test":', "Expecting value"),
            ("soft_sum", 1, '{"other": 1}', "cover exactly"),
            ("soft_sum", 1, '{"test": 1, "other": 1}', "cover exactly"),
            ("soft_sum", 1, '{"test": 1, "test": 2}', "duplicate transmission IDs"),
            ("soft_sum", 1, '{"test": NaN}', "must be a finite number"),
            ("soft_sum", 1, '{"test": 1e400}', "must be a finite number"),
            ("soft_sum", 1, '{"test": true}', "must be a finite number"),
            ("soft_sum", 1, '{"test": "123"}', "must be a finite number"),
        ]
        for mode, workers, content, error in cases:
            with self.subTest(mode=mode, workers=workers, content=content), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                policy = root / "policy.json"
                regression.write(policy, {"schema": "grampy-broadcast-policy.v1", "decode_arguments": [],
                                          "cases": [{"program": "1", "transmission": "test"}]})
                arguments = ["--policy", str(policy), "--output", str(root / "out"),
                             "--text-sideband-mode", mode, "--text-sideband-workers", str(workers)]
                if content is not None:
                    carrier_map = root / "offsets.json"
                    carrier_map.write_text(content)
                    arguments += ["--am-carrier-map", str(carrier_map)]
                with patch.object(regression, "run") as decode:
                    self.assertEqual(regression.main(arguments), 1)
                    decode.assert_not_called()
                self.assertIn(error, regression.read(root / "out/result.json")["error"])

    def test_policy_cannot_set_candidate_options_or_change_text_scoring(self):
        cases = [({"decode_arguments": ["--text-sideband-mode=soft_sum"]}, "candidate options"),
                 ({"text_scoring": {"policy": "framed"}}, "unsupported broadcast text scoring policy")]
        for policy_changes, error in cases:
            with self.subTest(policy_changes=policy_changes), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                policy = root / "policy.json"
                regression.write(policy, {"schema": "grampy-broadcast-policy.v1", "decode_arguments": [],
                                          "cases": [{"program": "1", "transmission": "test"}], **policy_changes})
                with patch.object(regression, "run") as decode:
                    self.assertEqual(regression.main(["--policy", str(policy), "--output", str(root / "out")]), 1)
                    decode.assert_not_called()
                self.assertIn(error, regression.read(root / "out/result.json")["error"])

    def test_workflow_checks_coverage_and_reserves_changed_output_and_images_for_review(self):
        cases = [("coverage loss", 1), ("changed image", 3), ("more unmatched output", 3), ("same output", 0),
                 ("old scoring contract", 1), ("missing baseline metric", 1), ("nonfinite baseline metric", 1),
                 ("changed alignment", 1), ("unadopted calibration", 1), ("missing adoption", 1)]
        for scenario, expected_code in cases:
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                source = root / "sources/test"
                source.mkdir(parents=True)
                (source / "capture.sigmf-meta").write_text('{"global": {"core:datatype": "ci16_le"}}')
                (source / "capture.sigmf-data").write_bytes(bytes(32))
                image = root / "image.png"
                image.write_bytes(b"new raster identity")
                policy = {"schema": "grampy-broadcast-policy.v1", "cases": [{"program": "1", "transmission": "test"}],
                          "decode_arguments": [], "score_arguments": [], "reference_id": "pinned"}
                policy_path = root / "policy.json"
                policy_path.write_text(json.dumps(policy))
                score = {"decoder": "radiogram-direct-iq", "text": {
                             "character_error_rate": .12, "reference_coverage": .92, "insertions": 3,
                             "total_unmatched_output": 5, "text_policy": "unframed-content-v1",
                             "primary_metric": "reference_coverage", "alignment_algorithm": "test-alignment",
                         }, "acquisition": {"exact": True, "missed_count": 0, "false_count": 0},
                         "picture_summary": {"detected": 1, "pixel_scored": 1},
                         "pictures": [{"order": 1, "event_status": "detected", "completion_status": "complete",
                                       "decoded_artifact": str(image), "pixel_score": {
                                           "status": "scored", "algorithm": "test", "aligned_mean_absolute_error_255": 10,
                                           "raw_raster": {"whole_raster": {"mean_absolute_error_255": 10.05}},
                                       }}]}
                fldigi = dict(score, decoder="fldigi")
                del fldigi["acquisition"]
                bounds = regression.metrics(score)
                fldigi_bounds = regression.metrics(fldigi)
                contract = regression.score_contract(score)
                fldigi_contract = regression.score_contract(fldigi)
                image_identity = regression.digest(image)
                arguments = ["--corpus", str(root), "--policy", str(policy_path), "--output", str(root / "out")]
                candidate = {"text_sideband_mode": "soft_sum", "text_sideband_workers": 2, "am_carrier_offsets_hz": {}}
                if scenario == "coverage loss":
                    bounds["text_coverage"] = .93
                    bounds["text_cer"] = .13
                elif scenario == "changed image":
                    image_identity = "old raster identity"
                    bounds["picture_1_raw_mae"] = fldigi_bounds["picture_1_raw_mae"] = 10
                elif scenario == "more unmatched output":
                    bounds.update(text_coverage=.9, text_cer=.1, text_insertions=1, text_unmatched_output=4)
                    carrier_map = root / "offsets.json"
                    regression.write(carrier_map, {"test": -123.5})
                    arguments.extend(["--text-sideband-mode", "soft_sum", "--text-sideband-workers", "2",
                                      "--am-carrier-map", str(carrier_map)])
                    candidate = {"text_sideband_mode": "soft_sum", "text_sideband_workers": 2,
                                 "am_carrier_offsets_hz": {"test": -123.5}}
                elif scenario == "old scoring contract":
                    del contract["text_policy"]
                elif scenario == "missing baseline metric":
                    del bounds["text_unmatched_output"]
                elif scenario == "nonfinite baseline metric":
                    bounds["text_cer"] = float("inf")
                elif scenario == "changed alignment":
                    contract["text_algorithm"] = "previous-alignment"
                baseline_path = root / "baseline.json"
                arguments.extend(["--baseline", str(baseline_path)])
                baseline_document = {"schema": "grampy-broadcast-baseline.v1", "policy": policy,
                    "acceptance_status": "adopted_by_user_decision",
                    "inputs": {}, "scores": {"test": {"grampy": bounds, "fldigi": fldigi_bounds}},
                    "score_contracts": {"test": {"grampy": contract, "fldigi": fldigi_contract}},
                    "images": {"test": {"1": image_identity}}}
                if scenario == "unadopted calibration":
                    baseline_document["acceptance_status"] = "calibration_requires_review"
                elif scenario == "missing adoption":
                    del baseline_document["acceptance_status"]
                baseline_path.write_text(json.dumps(baseline_document))

                def command(*arguments):
                    if "program-direct" in arguments or "program-fldigi" in arguments:
                        path = Path(arguments[arguments.index("--output") + 1])
                        regression.write(path, score if "program-direct" in arguments else fldigi)

                with (patch.object(regression, "preflight", return_value={}),
                      patch.object(regression, "run", side_effect=command) as invoke,
                      patch.object(regression, "source_revision", return_value="revision")):
                    code = regression.main(arguments)
                self.assertEqual(code, expected_code)
                report = regression.read(root / "out/result.json")
                self.assertEqual(report["passed"], expected_code == 0)
                early_failures = {"old scoring contract": "incompatible baseline text scoring contract",
                                  "missing baseline metric": "missing required baseline metrics",
                                  "nonfinite baseline metric": "uncomputable baseline metric",
                                  "unadopted calibration": "requires explicit adoption",
                                  "missing adoption": "requires explicit adoption"}
                if scenario in early_failures:
                    invoke.assert_not_called()
                    self.assertIn(early_failures[scenario], report["error"])
                    continue
                if scenario == "changed alignment":
                    self.assertIn("scoring contract changed", report["error"])
                    continue
                decode_arguments = invoke.call_args_list[0].args
                if scenario == "more unmatched output":
                    self.assertEqual(decode_arguments[-6:], ("--text-sideband-mode", "soft_sum",
                                                            "--text-sideband-workers", 2, "--am-carrier-hz", -123.5))
                else:
                    self.assertNotIn("--text-sideband-mode", decode_arguments)
                    self.assertNotIn("--text-sideband-workers", decode_arguments)
                self.assertEqual(report["candidate_configuration"], candidate)
                self.assertEqual(report["automated_passed"], expected_code != 1)
                self.assertEqual(report["human_review_required"], expected_code == 3)
                self.assertEqual(report["picture_mae_regression_fraction"], .01)
                if scenario == "changed image":
                    self.assertEqual({(row["transmission"], row["decoder"], row["gate_failed"])
                                      for row in report["picture_mae_increases"]},
                                     {("test", "grampy", False), ("test", "fldigi", False)})
                if scenario == "more unmatched output":
                    self.assertEqual(report["text_output_increases"], [{"transmission": "test", "decoder": "grampy",
                                     "metric": "text_unmatched_output", "baseline": 4, "current": 5, "increase": 1}])
                else:
                    self.assertEqual(report["text_output_increases"], [])
