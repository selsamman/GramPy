# Python API

`grampy.api` is GramPy's supported callable interface. Import decoder entry
points from this module, rather than from pipeline, signal-processing, or
protocol modules. The command-line tool is an adapter around the same decode
operation.

## Decode a recording

Use `decode_iq_products` for the ordered broadcast and aligned quality series:

```python
from pathlib import Path
from grampy.api import decode_iq_products

products = decode_iq_products(
    meta_path=Path("recording.sigmf-meta"),
    data_path=Path("recording.sigmf-data"),
    artifact_dir=Path("results/text.manifest.artifacts"),
    artifact_path_prefix="text.manifest.artifacts",
)
text = products.text_manifest
quality = products.quality_manifest
```

`DecodeProducts` has `text_manifest`, `quality_manifest`, and
`diagnostic_manifest` fields. The last is `None` by default. Pass
`include_diagnostic_manifest=True` to assemble the validated legacy document
from the same decode. The default never assembles that large document. Both
compact files share `run_id`, input hashes, sample rate, and requested interval;
check those fields before joining them. Quality `points` has one row per second
with `[signal_dbfs, noise_dbfs, decode_confidence]`, where unavailable values
are `None`. The first two are post-AGC IQ measurements; the third is a
truth-anchored output-quality proxy, not a probability of correctness.

When a custom artifact path prefix does not directly mirror `artifact_dir`,
pass `artifact_root` as the directory from which recorded artifact paths
resolve. This lets the confidence estimator read picture component evidence.
The caller serializes returned documents if needed.
For compact-only output, large-image component evidence is used during the
quality calculation and then removed; the display PNGs remain. Requesting the
diagnostic manifest retains that evidence and its artifact references.

The original `decode_iq` interface remains supported for diagnostic use:

```python
from pathlib import Path

from grampy.api import DecodeConfig, decode_iq

manifest = decode_iq(
    meta_path=Path("recording.sigmf-meta"),
    data_path=Path("recording.sigmf-data"),
    config=DecodeConfig(mode="MFSK64"),
    artifact_dir=Path("results/decode.artifacts"),
    artifact_path_prefix="decode.artifacts",
)

if manifest["status"] == "complete":
    print(manifest["text_summary"]["text"])
else:
    for warning in manifest["warnings"]:
        print(f"{warning['code']}: {warning['message']}")
```

`meta_path` and `data_path` are the matching SigMF metadata JSON and binary IQ
files. GramPy accepts `ci16_le` and `cf32_le` interleaved little-endian I/Q
data. The input requirements are described in [the CLI guide](cli.md#input)
and apply equally to the Python API.

`start_sample` and `stop_sample`, when supplied, select a half-open interval:
the start is included and the stop is excluded. Omit both to process the whole
recording.

`artifact_dir` is the directory in which large decoded-picture artifacts may
be written. If it is omitted, a decode result can still contain inline small
rasters; a large picture instead makes the picture stage partial and adds a
warning. `artifact_path_prefix` is the path prefix recorded in artifact
entries; use a value relative to the manifest you plan to write, such as
`"decode.artifacts"`. GramPy does not write the returned manifest.
Applications choose whether and how to serialize it.

## Configuration

Pass `None` for `config` to use `DecodeConfig()` defaults. For normal use,
select the expected `mode`; all other defaults are the supported decoder
configuration.

| Option | Default | Meaning |
| --- | --- | --- |
| `mode` | `"auto"` | Modulation selection: `"auto"` decodes text and pictures in every resolved RSID-governed MFSK32/MFSK64 segment; a fixed mode constrains decoding to matching segments. |
| `orientation` | `"unknown"` | Transmitted orientation hint: `"normal"`, `"reverse"`, or `"unknown"`. |
| `center_hz` | `None` | Optional positive center-frequency hint in Hz. |
| `block_samples` | `262_144` | Positive input-inspection block size. |
| `memory_budget_mb` | `None` | Positive integer process memory target in MiB for one decode. |
| `cpu_budget_percent` | `None` | Requested percentage of available logical CPU capacity, greater than zero and at most 100. |
| `rsid_guide` | `None` | Ordered list of every expected MFSK segment start and mode in the recording. |
| `trace_level` | `"none"` | Diagnostic detail: `"none"`, `"summary"`, `"events"`, or `"full"`. |
| `text_sideband_mode` | `"soft_sum"` | Combine qualified AM text sidebands; automatically fall back to single-side decoding when unresolved. |
| `am_carrier_hz` | `None` | Estimate the carrier automatically; a finite number supplies a fixed override relative to IQ zero. |
| `text_sideband_workers` | `2` | Measure the two tone banks concurrently; set `1` for sequential measurement. |

`DecodeConfig` also exposes picture-estimation, persistent-tone, pipeline, and
resource-bound controls. They support decoder evaluation and benchmarking and
are not general tuning preferences. Their accepted values and defaults are
defined by the versioned [configuration schema](../../src/grampy/schemas/mfsk-decode-config-v1.json).
Use the defaults unless evaluating a specific decoder configuration.

### Guide RSID acquisition from a production plan

Use the complete ordered program parts and the timing from the same
`plan_mfsk_wav` or `encode_mfsk_wav` call. Supply the offset in seconds
from sample zero of the recording to frame zero of the program WAV.
This example assumes recording started seven seconds before the program.

```python
from grampy.api import DecodeConfig, build_rsid_guide, plan_mfsk_wav

timing = plan_mfsk_wav(parts=parts)
guide = build_rsid_guide(parts=parts, timing=timing, program_start_seconds=7)
config = DecodeConfig(rsid_guide=guide)
```

Each entry has exactly two fields, `mode` (MFSK32 or MFSK64) and
`start_seconds` (finite, nonnegative, strictly increasing). Times include
the start of the RSID prefix and stay relative to **recording sample zero**
even when decoding a subinterval. Audio and silence affect times but have
no entries. The guide must include all MFSK segments, including repeated
modes. Omit it for an unknown or incomplete schedule. An unlisted
transmission entirely outside the selected blocks can go undetected.

GramPy looks for each mode's RSID word within five seconds of its predicted
position. It selects the original 30-second search blocks with their usual
context, preserving the signal-derived timing grid. The signal still sets
mode boundaries, frequency and orientation. Guidance limits the marker
search only. It does not truncate payloads or decode through a missing RSID.

If the count, mode sequence or timing disagrees, or no marker is expected in
the requested interval, GramPy completes the full search using the remaining
blocks. The diagnostic manifest's `diagnostics.rsid_search` reports
`matched` or `fallback`, the reason, expected marker count and the guided,
scanned and total block counts. A missing guide retains ordinary full
search and the existing run identity. Supplying a guide records it in the
decoder configuration and changes the run identity.

### Reserve capacity for other work

An application recording and decoding at the same time can supply a budget
for one decode. For example, on a four-core machine the following configuration
uses at most two GramPy picture workers and measures both sidebands sequentially.

```python
from grampy.api import DecodeConfig

config = DecodeConfig(memory_budget_mb=448, cpu_budget_percent=50)
```

Pass `config=config` to either decoder entry point. Supplying either target
enables automatic selection for the entire call. It overrides the manual
`picture_range_workers`, `picture_max_in_flight_ranges`,
`picture_range_components` and `text_sideband_workers` settings. Omit both
targets to retain manual control and the original defaults. Each simultaneous
decode gets its own budget, so divide the available capacity between them.

The planner rounds the CPU share down to whole workers with a minimum of
one. It uses the process CPU count and affinity where available. It limits
picture workers to two on machines with up to four logical CPUs and six on
larger hosts. Each worker can have one 4,096-component range in flight.
Text and picture stages run separately. One text worker still measures both
sidebands when diversity is active.

The initial memory estimate reserves 384 MiB for the process and 16 MiB per
picture worker, based on full 48 kHz Mac decodes and picture range tests.
Below 400 MiB the planner selects one worker and flags the shortfall.
This heuristic guides worker selection. A short clip can use much less. Long recordings,
high sample rates, diagnostic output and other allocations in the same process
can exceed the target. Input mappings advance in 8 MiB windows or the size
of a larger individual request. Conversion scratch is bounded separately.

These are soft targets. At least one worker must run. The planner leaves OS
scheduling and native numerical library threads alone, so brief CPU usage
can exceed the requested share. It does not impose a hard memory limit,
reserve cores for capture, or coordinate other processes.

Both compact and diagnostic manifests record the targets and effective
settings in `decoder.configuration`. For a budgeted diagnostic run,
`diagnostics.resources` reports CPU capacity, worker limits, estimated
memory, `below_one_cpu`, `below_memory_estimate`, process CPU share over
the decode and `peak_rss_exceeded_target`. The peak in
`timing.peak_rss_bytes` covers the process lifetime including earlier calls.

### AM sideband settings

By default, GramPy combines both AM sidebands' text evidence before
error correction with `text_sideband_mode="soft_sum"`. It automatically
estimates the AM carrier from IQ and checks for matching modulation in both
sidebands. `am_carrier_hz` is an optional manual override, measured from IQ
zero in Hz (zero is valid). This is a different frequency from `center_hz`, the positive modem
tone center. The setting requires both sidebands to be present in the captured
bandwidth; ordinary audio or single-sideband IQ does not supply the missing
received evidence. `"peak_contrast"` selects one side's tone row at each symbol
and is available for comparison. An explicit `"single"` selects the original
text tone bank and its serialized configuration.

Picture components use the acquired modem band. A complex filter rejects
the mirrored AM band before frequency estimation in both MFSK32 and
MFSK64. The text sideband setting can affect header recovery and picture
timing. It does not select or combine picture sidebands.

`text_sideband_workers=1` measures the two sides sequentially from the same
input block; the default `2` measures them concurrently. Both use one combined stream
through the existing text decoder. Parallel speedup depends on the host and
block size and requires benchmarking. These options apply to MFSK32/MFSK64
text, including automatic mode dispatch and post-picture text. Automatic
estimation uses bounded snapshots within the requested interval and searches
within 200 Hz of IQ zero. It checks carrier identity against conjugate
sideband modulation, follows supported slow frequency drift, and falls back
to the original single-sideband path if the evidence is insufficient or
ambiguous. An explicit override remains fixed for the call.

The output's `decoder.configuration` records the effective settings.
`decoder.am_carrier_estimation`, present in diagnostic and compact products
when estimation was requested, records the requested options, measurements,
resolved offset/track or fallback reason. A fallback also emits an
`am-carrier-unresolved-single-sideband` warning. Internal resolved tracks use
original input-sample coordinates and are included in receiver checkpoints.
Automatic estimation does not recover two independent received sidebands
from ordinary audio. Insufficient AM evidence automatically selects the
single-sideband path; callers do not need to supply a carrier offset.

The December 9 two-worker soft-sum candidate with automatic carrier selection
passed all 318 regular tests and all four broadcasts' numerical checks under the
[unframed text scoring contract](text-scoring.md). Coverage improves in every
recording and unmatched output decreases. Some picture identities change,
including two additional heavily damaged WINB pictures recovered through better
text headers. These downstream changes were reviewed and accepted with the text
improvement. That change kept picture processing and STX/EOT admission intact.
No marker-recovery retry is required to
obtain those text improvements. Automatic settings reproduce every raster from
the fixed-offset soft-sum qualification. Text changes are mixed against those
manual settings: 26 more reference characters overall, with four fewer on
July 22 and slightly more unmatched output overall. Peak contrast remains a
comparison option. See the [acceptance record](../provenance/changes/20261209-text-sideband-adoption/README.md)
for integrated default-path and platform validation. Native Windows execution
of the new path has not been qualified in this work.

The CLI exposes the same settings as `--text-sideband-mode`, `--am-carrier-hz`
and `--text-sideband-workers`.

## Result and status

`decode_iq` returns a JSON-compatible dictionary with
`schema == "grampy-decode-manifest.v1"`. It is validated before return against
the versioned [manifest schema](../../src/grampy/schemas/mfsk-decode-manifest-v1.json).

Consumer-facing fields are:

| Field | Meaning |
| --- | --- |
| `status` | `"complete"` when text framing contains both STX and a later EOT; otherwise `"partial"`. |
| `text_summary.text` | The decoded display text. It may be empty for a partial result. |
| `text_summary.octets` | Decoded byte values, in order. |
| `text_summary.framing` | Whether STX and EOT were found. |
| `pictures` | Decoded picture descriptors. A descriptor identifies either an inline raster or an artifact. |
| `artifacts` | Persisted picture artifacts, including relative path, SHA-256, size, and type/shape information. |
| `warnings` | Non-terminal decode conditions, each with a machine-readable `code` and human-readable `message`. |
| `recoverable_errors` | Per-result non-terminal errors. |
| `input` | Input identity, hashes, recording details, and requested interval. |
| `decoder.configuration` | The exact configuration used for this decode. |

The full schema also records acquisition evidence, text events, transitions,
diagnostics, and timing. It is useful for inspection and reproducibility, but
diagnostic substructures should not be treated as a stable application data
model unless a later schema revision documents them as such.

## Exceptions

Invalid SigMF metadata, unsupported formats, invalid intervals, and invalid
configuration values raise `ValueError`. Missing or unreadable input and
artifact paths raise `OSError`. Decode-stage problems that can be represented
in a result produce a partial manifest and an entry in `warnings` rather than
raising.

The CLI adds a separate operational behavior: when startup fails, it writes a
terminal-failure document to its requested output path. That file-writing
behavior is not part of `decode_iq`.
