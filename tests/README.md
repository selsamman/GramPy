# Tests

`test_guided_rsid.py` checks production timing from generated WAV plans
against the full detector and verifies fallback for incorrect guides on a
cropped synthetic recording. These unit checks run without either sidecar.
The received tier also compares guided and ordinary acquisition on the
two weak captures in `test_mfsk_decode_remediation_r1.py`, using their
existing external RSID references as timing hints.

The unit tests in `test_decode_budget.py` cover CPU and memory targets,
CLI diagnostics, exact tone reuse and windowed reads of both IQ formats.
`test_sideband_stateful.py` checks checkpoint ownership and recovery.
`test_sideband_pipeline.py` compares budgeted and manual decoding of an
authored broadcast through a mode change, picture and return to text.

Automatic AM carrier checks in `test_am_carrier.py` use independently authored
AM modulation, noise, receiver offsets and interference. `test_carrier_track.py`
checks drifting-carrier tone evidence, chunking and checkpoint identities.
`test_sideband_pipeline.py` exercises automatic selection and single-sideband
fallback through the public compact-product API. They do not embed received
broadcast content. Complete broadcast qualification remains a separate gate.

Text-scoring checks in `test_mfsk_accuracy.py` and `test_mfsk_accuracy_cli.py`
use independently authored payloads to protect unframed recovery, missing
markers, transport controls, surplus output, ordered matching and explicit
legacy compatibility. `test_broadcast_regression.py` protects coverage gates,
separate unmatched-output review, candidate settings, immutable inputs and
rejection of unadopted calibration baselines. See the
[scoring contract](../docs/decoder/text-scoring.md).

Run from the repository root with the repository virtualenv and managed wrapper
required by [AGENTS.md](../AGENTS.md). Use the change's
`.local/wip/<change-id>/` directory for command files and temporary outputs.
The [maintenance policy](../docs/operations/test-maintenance.md) defines test
creation, replacement/retirement, validation selection and promotion of
required inputs before closeout cleanup. Put the selected command in a batch:

```sh
PYTHONPATH="$PWD/src" PATH="$PWD/.venv/bin:$PATH" \
  .venv/bin/python tools/test-suite --suite all
```

Choose the validation tier explicitly:

Repository fixtures and checkout-only tests must use independently authored
inputs and expectations. Do not copy content from `tests/samples` into a
committed test, fixture or expected value. Broadcast-origin and uncertain-origin
material, including excerpts, decoded text/images and transformed derivatives,
remains external regardless of size. External-data tests may reference that
material without embedding it. Sidecar-to-Git moves require a recorded
provenance review; see the [maintenance policy](../docs/operations/test-maintenance.md).

| Tier | Inputs | Missing data |
| --- | --- | --- |
| `--suite unit` | Checkout, dependencies and generated temporary inputs | No external corpus required; CI and generic package release use this tier. |
| `--suite controlled` | The versioned controlled fixture sidecar described below | Strict preflight fails before decoding if any required input is missing or changed. |
| `--suite received` | The received-IQ sidecar and saved-manifest compatibility case | Missing required inputs fail; unavailable independent image truth is handled separately by scoring policy. |
| `--suite all` | Both sidecars | Runs every selected check, with no accepted skips. |

The runner prints selected and explicitly excluded counts. Other-tier tests are
not reported as passes or skips. A selected test that skips makes the run fail.
Raw `unittest discover -s tests` is also a full-data run; its required-data tests
fail when inputs are absent. Unit CI is not a decoder-quality acceptance gate.

The unit-tier AM text sideband checks in `test_sideband_tones.py`,
`test_sideband_stateful.py` and `test_sideband_pipeline.py` use independently
authored tone vectors and generated AM IQ. They cover mirrored tone order,
combined evidence, checkpoint/chunk behavior, serial/parallel agreement and
public automatic decoding through a picture and resumed text. They require
no received-corpus inputs. Received quality and runtime comparisons remain
separate from these deterministic contracts.

For the separate long-running quality acceptance, put this in a managed Mac batch:

```sh
.venv/bin/python tools/broadcast-regression --output .local/wip/CHANGE-ID/broadcast-01
```

This freshly decodes four entire broadcasts, produces paired GramPy/fldigi
scorecards, enforces per-capture/per-picture regression limits and writes
`review/index.html` for comparison. Missing inputs fail; changed images require
human review. See the [broadcast workflow](../docs/operations/broadcast-regression.md)
for baseline provenance, exit statuses and deliberate requalification.

## External data inventory

See the [sidecar maintenance guide](../docs/operations/sidecar-maintenance.md)
for provenance rules, the Git size budget and a versioned S3 handoff. The
committed [inventory](fixtures/sidecar-v1.json) identifies required data and
optional history. Run `tools/verify-sidecar` through the managed Mac wrapper
to verify required inputs, or add `--include-history` for the full archive.
The received text expectations are external, with their identity binding in
[received-expectations.json](fixtures/received-expectations.json).

## Controlled fixtures

The required four cases are installed under `tests/samples/controlled-mfsk-v1/`:
MFSK32 text, MFSK64 text, and MFSK64 8x4 grayscale/colour p8 pictures. Override
the samples parent with `GRAMPY_TEST_SAMPLES`, or the controlled directory itself
with `GRAM_PY_MFSK_FIXTURES`.

Their current identities and independently measured timing are in
[`controlled-v1.json`](fixtures/mfsk/controlled-v1.json). The original
`docs/decoder/data/mfsk_fixture_evidence.json` and packaged copy remain historical
wire-spec evidence; they are not silently repinned as new recordings.

The portable archive `archive/distribution/controlled-mfsk-v1-20261012.tar.gz`
is an optional immutable distribution copy. A normal sidecar installation
supplies the extracted `controlled-mfsk-v1/` directory. Its SHA-256 is:

```text
f0cebf1b048b398c8e743216e2594d0e1e2683be871c594530c2ff62ffc0eadb
```

To install into an absent directory, obtain that archive with the sidecar,
verify the SHA-256 above (also recorded in the committed manifest), create
`tests/samples` if needed, and unpack the archive there. Its top-level directory
is `controlled-mfsk-v1`. Do not overwrite a different fixture version. Then run
the strict controlled suite through the managed wrapper. The repository does
not invent or automatically select a remote download location.

The archive contains WAV/IQ/portable metadata plus compact independent receiver
results and its manifest. The committed manifest additionally binds the archive
checksum; that field is omitted inside the archive to avoid a circular hash.

Generation produces candidates, not accepted fixture identities. Follow the
[phase 2 validation record](../docs/operations/test-rationalization-phase2.md)
for the generator/receiver identities, float32 analytic-IQ recipe and independent
source-image timing measurement. Validate known content and provenance before
publishing a new immutable bundle, updating the manifest deliberately, and
running the fixture suite. Do not change hashes merely to obtain a pass.

## Received-IQ corpus

The received-IQ regression corpus is too large for Git and is installed at:

```text
tests/samples/received-corpus/
```

The received tier requires its selected corpus inputs and the
`regression-expectations/` directory, and fails when they are absent or changed.
The unit tier explicitly excludes those methods. The repository does
not select or automatically fetch a corpus.

The picture stutter checks in `test_audio_stutter.py` use independently
generated unit signals and two installed WRMI broadcasts in the received tier.
The received checks use July 22 program 458 picture 7 and July 29 program 459
picture 10. Their IQ and metadata hashes are pinned in the
[broadcast scorecard](fixtures/broadcast-baseline.json).

The 2026-09-23 stored-manifest compatibility case required by the received tier is
`wrmi-20260923-15770000-full-broadcast`. Its canonical CF32 IQ and appliance
capture records live under `received-corpus/sources/wrmi-20260923T133007Z-15770000/`.
The saved GramPy decode manifest, text, nine PNGs, and component evidence are
under the corresponding `received-corpus/references/` directory. These are
decoder reference outputs, not independent truth. The original intake folder,
including diagnostic WAV files, was retired after canonical promotion and
identity checks. The unique content-bearing text manifest remains under
`tests/samples/archive/intake-products/sampleFullRun-20260923/`. Tests refer
to the canonical source and do not depend on intake or optional history. The accepted
compact outputs and quality measurements are documented in the
[`API guide`](../docs/decoder/api.md); the implementation plan and acceptance
record are [archived](../docs/provenance/archive/output-manifests-plan.md).

To archive the complete `tests/samples` sidecar, run `tools/package-corpus`.
No arguments are required: it labels the snapshot with a UTC timestamp and
writes `.local/samples-<timestamp>.tar.zst` under this checkout (`.enc` is added
with `--encrypt`). This label is independent of the GramPy software version;
hashes identify exact contents. Override the label or output path if needed:

```sh
tools/package-corpus \
  --version 1.0 \
  --output /path/to/samples-1.0.tar.zst
```

Existing output files are never overwritten. Remove the exact local export
after it is published and verified if it is no longer needed.

The archive includes controlled fixtures, received data, external expectations
and any installed optional history. Packaging verifies the committed inventory
and adds `samples/sidecar-release.json` with the supplied release version and
inventory identity. It does not change source files or the received corpus
version. It prints the archive SHA-256. Add `--encrypt` to prompt for a
password; no password is retained.

Fetch and install an archive by supplying its URL and SHA-256 explicitly:

```sh
tools/fetch-corpus \
  --url 'https://example.invalid/samples-1.0.tar.zst' \
  --sha256 SHA256_FROM_PACKAGE_COMMAND
```

Add `--encrypted` to prompt for the archive password. The fetch command
verifies the downloaded bytes, validates the archive before extraction, and
replaces the entire installed `tests/samples` using atomic renames only after
release metadata and every included inventory file validate. Failure preserves
the old installation; successful replacement removes local-only files. The URL,
checksum and password are not retained.

Use `--samples-root PATH` to select a different sidecar root; the existing
`--corpus-root` spelling remains an alias. Both commands accept `--manifest PATH`
for the matching inventory of another release. Older archives containing only
`received-corpus/` require `--received-only`, which uses the previous received-only
format and installation scope. They are never installed over the whole sidecar.

Fetching requires `curl`, and packaging or fetching `.tar.zst` archives
requires `zstd`. Optional encryption also requires `openssl`.

The received acquisition checks in `test_received_acquisition.py` use the
December 10 Kiwi intro and extended RSID and the October 22 WINB closing RSID.
Their reviewed expectations and immutable source identities are in the received
sidecar. The same module uses independently generated quiet, MFSK32 and MFSK64
payloads to check when a damaged extended identifier can trigger a switch.

### RRR-33 sideband checks

The received tier runs `test_rrr33.py` on all 900 s of the Knoxville
recording, its 143 s MFSK interval and the weaker Hudson Valley excerpt.
Keep the long tail after MFSK. It triggers signal loss and reacquisition
that would otherwise go untested. The Knoxville tests compare ordered
playlist bytes with the short replay, including UTF-8 flags. The Hudson
Valley test compares titles only. All three require automatic dual-sideband
text and a complete picture. Both Knoxville rasters must have mean absolute
RGB error below 15 levels on a 0–255 scale against a separate FM demodulation.
The isolated replay measured about 6 levels and the corrupt replay over 76.
The text and raster references are receiver comparisons. Independent
transmitter truth is unavailable for this recording.

Use the `20261220-rrr33` sidecar inventory or a later release retaining these
entries. To reconstruct this addition from Radiogram history, start in
`experiments/rrr33-20261220/samples` and verify the supplied checksums.
Copy each SigMF pair unchanged to `received-corpus/sources/<id>/capture.sigmf-*`.
Use `full/win` for `wrmi-20261220T024506Z-5850000` and `mfsk/air` for
`wrmi-20261220T025420Z-5850000`. The Knoxville excerpt is seconds [554, 697)
of the full capture. Copy `Knoxville.txt` and `Knoxville-FM.png` unchanged
to `regression-expectations/rrr33/`. Verify the installed files with
`tools/verify-sidecar`. Publication of an updated bundle is a maintainer step.
