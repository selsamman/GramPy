# SigMF decode command

`tools/mfsk-iq-decode` is GramPy’s command-line adapter for reproducibly
decoding a SigMF IQ recording. The same decoder supplies compact application
products and optional diagnostic evidence.

## Input

Supply the SigMF metadata JSON and its matching binary IQ data explicitly:

```sh
tools/mfsk-iq-decode \
  --in-meta recording.sigmf-meta \
  --in-data recording.sigmf-data \
  --out-text-manifest results/text.manifest.json \
  --out-quality-manifest results/quality.manifest.json \
  --mode MFSK64
```

GramPy currently accepts interleaved little-endian I/Q samples in either of
these SigMF datatypes:

- `ci16_le`: signed 16-bit integer I and Q values;
- `cf32_le`: 32-bit floating-point I and Q values.

The metadata must be JSON with:

```json
{
  "global": {
    "core:datatype": "ci16_le",
    "core:sample_rate": 48000
  },
  "captures": [
    {"core:sample_start": 0}
  ]
}
```

`core:sample_rate` must be finite and positive. At least one capture must have
a valid non-negative `core:sample_start` that establishes the requested input
interval. The binary data size must be aligned to the declared datatype.
`core:datetime` and `core:frequency` are recommended capture fields; their
absence is recorded as a warning, not an input failure.

Use `--start-sample` and `--stop-sample` to decode a half-open interval. Omit
them to decode the whole input. `--block-samples` controls bounded input
inspection and conversion work.

The default, `--mode auto`, detects RSID-governed MFSK32 and MFSK64 segments,
dispatches each segment to its matching text decoder, and decodes pictures from
the MFSK64 segments. Use `--mode MFSK32` or `--mode MFSK64` only to constrain a
diagnostic or compatibility run to one modulation.

For a complete known program, pass `--rsid-guide segments.json`. The file
contains a UTF-8 JSON array of segment starts, including each RSID prefix,
in seconds from recording sample zero. For example, a two-segment program
could use the following guide.

```json
[
  {"mode": "MFSK32", "start_seconds": 65},
  {"mode": "MFSK64", "start_seconds": 312.5}
]
```

Omit this flag if the schedule is incomplete. A missing or mismatched
expected marker triggers full search. An omitted segment outside all
searched blocks can be missed. See the [API guide](api.md#guide-rsid-acquisition-from-a-production-plan)
for timing conventions, fallback and diagnostics.

The default `--text-sideband-mode soft_sum` combines AM sideband evidence for
text decoding. GramPy estimates the carrier automatically and uses two workers
to measure the tone banks. If the carrier cannot be resolved or the mirrored
tone band is unusable, GramPy falls back to single-sideband text decoding.
Use `--text-sideband-mode single` to select that path explicitly,
`--am-carrier-hz` to supply a fixed offset in Hz from IQ zero, or
`--text-sideband-workers 1` to measure the two tone banks sequentially.

Use `--memory-budget-mb 448 --cpu-budget-percent 50` to request a 448 MiB
process target and half the available CPU capacity for this decode.
Either flag enables automatic selection of picture workers, ranges in flight,
range size and text workers, overriding the manual settings. These are soft
targets. See [resource planning](api.md#reserve-capacity-for-other-work)
for how the decoder handles small budgets and reports actual usage.
Run `tools/mfsk-iq-decode --help` for the manual evaluation controls.

## Outputs

The two compact paths must be supplied together in one directory. The command
atomically writes each file. The text file contains readable ordered text and
picture items grouped by MFSK mode interval. The quality file contains
one-second rows of post-AGC signal, noise, and decode-confidence proxy values.
They share a run ID and input identity and are validated against their
[text](../../src/grampy/schemas/grampy-text-manifest-v1.json) and
[quality](../../src/grampy/schemas/grampy-quality-manifest-v1.json) schemas.

`--out-manifest results/decode.json` requests the large
[`grampy-decode-manifest.v1`](../../src/grampy/schemas/mfsk-decode-manifest-v1.json)
diagnostic file. It can be used alone for the prior CLI behavior, or with the
two compact paths; all three then come from one decode. The diagnostic file
is not assembled for a compact-only invocation.

Pictures have two storage forms:

- Small rasters are embedded as `inline_uint8_raster` values in the manifest.
- Large rasters are written beside the compact files under
  `<text-manifest-stem>.artifacts/`, for example:

  ```text
  results/
    text.manifest.json
    quality.manifest.json
    text.manifest.artifacts/
      raster-0001.png
  ```

  The PNG is the rendered decoded raster. During decoding, GramPy also writes
  a NumPy `.npz` file of component evidence to calculate image quality.
  Compact-only output removes that file after quality is calculated. When
  `--out-manifest` is requested, the `.npz` files remain and the diagnostic
  manifest lists them with stable IDs, paths, hashes, sizes, and shapes.

If no large picture is decoded, the artifact directory may not be created. No
persistent IQ intermediates are written.

If input validation or decode startup fails, each requested manifest path still
receives an atomic terminal-failure document. The process exits with a nonzero
status and the document records the input request, configuration, error kind,
message, and exit status.
