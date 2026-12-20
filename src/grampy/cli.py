from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sys
import tempfile

from .api import DecodeConfig, decode_iq, decode_iq_products
from .pipeline import write_manifest_atomic
from .rsid import validate_rsid_guide
from .sigmf import InputError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mfsk-iq-decode",
        description="Decode MFSK text and pictures directly from SigMF IQ.",
    )
    parser.add_argument("--in-meta", required=True, type=Path)
    parser.add_argument("--in-data", required=True, type=Path)
    parser.add_argument("--out-manifest", type=Path)
    parser.add_argument("--out-text-manifest", type=Path)
    parser.add_argument("--out-quality-manifest", type=Path)
    parser.add_argument("--start-sample", type=int)
    parser.add_argument("--stop-sample", type=int)
    parser.add_argument(
        "--rsid-guide", type=Path,
        help="JSON array of all expected MFSK segment starts (mode and start_seconds from IQ zero)",
    )
    parser.add_argument("--block-samples", type=int, default=262_144)
    parser.add_argument(
        "--mode", choices=("auto", "MFSK32", "MFSK64"), default="auto"
    )
    parser.add_argument("--center-hz", type=float)
    parser.add_argument(
        "--orientation", choices=("normal", "reverse", "unknown"), default="unknown"
    )
    parser.add_argument(
        "--trace-level",
        choices=("none", "summary", "events", "full"),
        default="none",
    )
    parser.add_argument(
        "--picture-component-estimator",
        choices=("fft_peak", "phase_difference", "bounded_correlation"),
        default="bounded_correlation",
    )
    parser.add_argument(
        "--picture-component-window",
        choices=("center_crop", "full", "full_hann"),
        default="full_hann",
    )
    parser.add_argument(
        "--picture-filter-profile",
        choices=("current_wide", "response_matched"),
        default="response_matched",
    )
    parser.add_argument(
        "--picture-boundary-estimator",
        choices=("unified_grid",),
        default="unified_grid",
    )
    parser.add_argument(
        "--persistent-tone-policy",
        choices=("measure", "suppress"),
        default="measure",
    )
    parser.add_argument(
        "--pipeline-organization",
        choices=("supported_hybrid", "p11d", "independent_window_oracle"),
        default="supported_hybrid",
    )
    parser.add_argument("--picture-range-workers", type=int, default=1)
    parser.add_argument("--picture-range-components", type=int, default=16_384)
    parser.add_argument("--picture-max-in-flight-ranges", type=int, default=1)
    parser.add_argument(
        "--memory-budget-mb", type=int,
        help="Soft process memory target in MiB. Enables automatic worker and range selection.",
    )
    parser.add_argument(
        "--cpu-budget-percent", type=float,
        help="Target share of available CPUs (0 < percent <= 100). Enables automatic worker and range selection.",
    )
    parser.add_argument(
        "--text-sideband-mode", choices=("single", "soft_sum", "peak_contrast"),
        default=DecodeConfig.text_sideband_mode,
        help="AM text evidence combination (default: %(default)s)",
    )
    parser.add_argument(
        "--am-carrier-hz", type=float,
        help="Override AM carrier offset from IQ zero in Hz (default: estimate automatically)",
    )
    parser.add_argument(
        "--text-sideband-workers", type=int, choices=(1, 2),
        default=DecodeConfig.text_sideband_workers,
        help="Tone measurement workers for sideband combination (default: %(default)s)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    product_paths = (args.out_text_manifest, args.out_quality_manifest)
    if any(product_paths) and not all(product_paths):
        parser.error("--out-text-manifest and --out-quality-manifest must be supplied together")
    if not args.out_manifest and not all(product_paths):
        parser.error("supply --out-manifest or both compact manifest paths")
    output_paths = [path for path in (args.out_manifest, *product_paths) if path]
    if len({path.resolve() for path in output_paths}) != len(output_paths):
        parser.error("manifest output paths must be distinct")
    if args.rsid_guide and args.rsid_guide.resolve() in {p.resolve() for p in output_paths}:
        parser.error("the RSID guide and output paths must be distinct")
    if all(product_paths) and args.out_text_manifest.parent.resolve() != args.out_quality_manifest.parent.resolve():
        parser.error("compact manifests must share an output directory")
    try:
        config = DecodeConfig(
            rsid_guide=(
                validate_rsid_guide(json.loads(args.rsid_guide.read_text(encoding="utf-8-sig")))
                if args.rsid_guide is not None else None
            ),
            block_samples=args.block_samples,
            orientation=args.orientation,
            trace_level=args.trace_level,
            mode=args.mode,
            center_hz=args.center_hz,
            picture_component_estimator=args.picture_component_estimator,
            picture_component_window=args.picture_component_window,
            picture_filter_profile=args.picture_filter_profile,
            picture_boundary_estimator=args.picture_boundary_estimator,
            persistent_tone_policy=args.persistent_tone_policy,
            pipeline_organization=args.pipeline_organization,
            picture_range_workers=args.picture_range_workers,
            picture_range_components=args.picture_range_components,
            picture_max_in_flight_ranges=args.picture_max_in_flight_ranges,
            memory_budget_mb=args.memory_budget_mb,
            cpu_budget_percent=args.cpu_budget_percent,
            text_sideband_mode=args.text_sideband_mode,
            am_carrier_hz=args.am_carrier_hz,
            text_sideband_workers=args.text_sideband_workers,
        )
        if all(product_paths):
            root = args.out_text_manifest.parent
            artifact_name = f"{args.out_text_manifest.stem}.artifacts"
            products = decode_iq_products(
                meta_path=args.in_meta,
                data_path=args.in_data,
                start_sample=args.start_sample,
                stop_sample=args.stop_sample,
                config=config,
                artifact_dir=root / artifact_name,
                artifact_path_prefix=artifact_name,
                artifact_root=root,
                include_diagnostic_manifest=args.out_manifest is not None,
            )
            write_manifest_atomic(args.out_text_manifest, products.text_manifest)
            write_manifest_atomic(args.out_quality_manifest, products.quality_manifest)
            if args.out_manifest is not None:
                if products.diagnostic_manifest is None:
                    raise ValueError("diagnostic manifest was requested but not produced")
                write_manifest_atomic(args.out_manifest, products.diagnostic_manifest)
        else:
            manifest = decode_iq(
                meta_path=args.in_meta,
                data_path=args.in_data,
                start_sample=args.start_sample,
                stop_sample=args.stop_sample,
                config=config,
                artifact_dir=args.out_manifest.parent
                / f"{args.out_manifest.stem}.artifacts",
                artifact_path_prefix=f"{args.out_manifest.stem}.artifacts",
            )
            write_manifest_atomic(args.out_manifest, manifest)
    except (InputError, ValueError) as error:
        for path in output_paths:
            _write_terminal_failure(path, args, error, 64)
        print(f"mfsk-iq-decode: {error}", file=sys.stderr)
        return 64
    except OSError as error:
        for path in output_paths:
            _write_terminal_failure(path, args, error, 74)
        print(f"mfsk-iq-decode: {error}", file=sys.stderr)
        return 74
    return 0


def _write_terminal_failure(
    path: Path, args: argparse.Namespace, error: Exception, exit_status: int
) -> None:
    """Atomically preserve terminal operational evidence when decode cannot start."""
    document = {
        "schema": "grampy-decode-terminal.v1",
        "status": "failed",
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "input": {
            "metadata_path": str(args.in_meta),
            "data_path": str(args.in_data),
            "requested_interval": {
                "start": args.start_sample,
                "stop": args.stop_sample,
            },
        },
        "configuration": {
            "block_samples": args.block_samples,
            "mode": args.mode,
            "center_hz": args.center_hz,
            "orientation": args.orientation,
            "trace_level": args.trace_level,
            "picture_component_estimator": args.picture_component_estimator,
            "picture_component_window": args.picture_component_window,
            "picture_filter_profile": args.picture_filter_profile,
            "picture_boundary_estimator": args.picture_boundary_estimator,
            "persistent_tone_policy": args.persistent_tone_policy,
            "pipeline_organization": args.pipeline_organization,
            "picture_range_workers": args.picture_range_workers,
            "picture_range_components": args.picture_range_components,
            "picture_max_in_flight_ranges": args.picture_max_in_flight_ranges,
        },
        "terminal_failure": {
            "kind": type(error).__name__,
            "message": str(error),
            "exit_status": exit_status,
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    if args.text_sideband_mode != "single":
        document["configuration"].update({
            "text_sideband_mode": args.text_sideband_mode,
            "am_carrier_hz": args.am_carrier_hz,
            "text_sideband_workers": args.text_sideband_workers,
        })
    for key in ("memory_budget_mb", "cpu_budget_percent"):
        if getattr(args, key) is not None:
            document["configuration"][key] = getattr(args, key)
    for key in ("center_hz", "am_carrier_hz", "cpu_budget_percent"):
        value = document["configuration"].get(key)
        if isinstance(value, float) and not math.isfinite(value):
            document["configuration"][key] = str(value)
    payload = (json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


if __name__ == "__main__":
    raise SystemExit(main())
