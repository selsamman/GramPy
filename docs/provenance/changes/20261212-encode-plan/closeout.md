# Encode plan release closeout

Commit `8690cae` includes the timing API, its regression test and the version
bump to 0.3.3. The [encoder API guide](../../../encoder/api.md) describes the
supported interface. This record preserves the validation and timings used
to assess the cost of a separate planning pass for an operator's TOC.

The managed Mac encoder regression passed all 69 tests. Its command uses
only repository paths and the repository virtualenv.

```sh
PYTHONPATH="$PWD/src" PATH="$PWD/.venv/bin:$PATH" \
  .venv/bin/python -m unittest discover -s tests -p 'test_mfsk_encod*.py'
```

Median wall times from three local runs at 48 kHz on arm64 macOS with Python
3.14.3 follow. Each run timed the two API calls on identical synthetic inputs
and checked the timeline against the encode result and WAV duration.

| Input | Plan | Full encode | Plan / encode |
| --- | ---: | ---: | ---: |
| 2 KiB text, MFSK32 | 14 ms | 1.88 s | 0.75% |
| Same text, MFSK64 | 14 ms | 0.98 s | 1.43% |
| Same text and 240×180 RGB image at 8 samples/pixel, MFSK64 | 16 ms | 2.55 s | 0.62% |

The release commit retains the source, test and guide. The work log,
one-off Mac commands, timing script and raw measurements were designated
for local cleanup. The owned `.local/wip/20261212-encode-plan/` directory
was removed on December 12, 2026 after the managed runs finished. All
scratch belonged to the Mac checkout.
