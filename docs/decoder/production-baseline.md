# Accepted decoder baseline

## Identity

The underlying picture-decoder configuration was approved on 2026-08-09 in commit
`68b03b48bb3d511c1ae56e7eb64e3d80a21ab467`.

| Dimension | Accepted value |
|---|---|
| Pipeline organization | `supported_hybrid` |
| Text evidence | `soft_sum`, automatic AM carrier with single-side fallback |
| Text tone workers | `2` |
| Picture filter | `response_matched` |
| Picture estimator | `bounded_correlation` |
| Component window | `full_hann` |
| Picture boundary estimator | `unified_grid` |
| Persistent-tone policy | `measure` |
| Reference decoder | pinned fldigi 4.2.13 Pi build |

The November 30, 2026 change introduced picture-only audio stutter
recovery. The decoder scans for short modem-tone energy drops during sample
inspection and adjusts picture timing after local raster evidence agrees with
the measured post-picture flush. Text decoding uses the prior symbol clock
and receiver. The integrated checkout reproduced the qualified raster hashes
and matched the preceding decoder's scored text on all four broadcasts.
[Historical qualification](../provenance/changes/20261128-audio-stutter-recovery/README.md)

On December 9, 2026, Sam accepted soft-sum text decoding with automatic AM
carrier estimation/tracking and two tone workers as the production default.
The decoder falls back to the earlier single-side path when carrier evidence
or mirrored bandwidth is insufficient. The change applies to text, including
picture headers; the picture component estimator and STX/EOT admission rules
are unchanged. Better headers account for additional recovered pictures.
Bracketing refinements and picture-sideband selection remain deferred.
[Accepted scorecard](../../tests/fixtures/broadcast-baseline.json) ·
[Text acceptance record](../provenance/changes/20261209-text-sideband-adoption/README.md)

## Acceptance evidence

The approved candidate used the received corpus, reviewed image truth, and
the pinned fldigi reference. Relative to the preceding accepted rectangular
bounded-correlation configuration, it reduced hierarchical raw image MAE from
34.3240 to 31.8286 and aligned image MAE from 31.7798 to 29.0702. Picture
recall and text CER were unchanged. The closely matched full-window FFT
candidate was not selected because its quality margin was negligible and its
measured cost was higher.

The detailed decision, diagnostics, scorecards, and visual candidate-set
review were distilled into the versioned contracts and validation guidance in
this repository. They are evidence for this baseline, not normal bootstrap
documentation.

## Use in future changes

The December 9, 2026 [scoring revision](text-scoring.md) measures unframed text
reference coverage, with extra output reviewed separately. It rescored this
then-accepted single-sideband baseline and pinned fldigi output. That scoring
migration did not adopt a sideband candidate. The subsequent accepted text
candidate now supplies the production scorecard; the picture MAE allowance
and acquisition requirements remain unchanged. Both decision identities and
the earlier scoring migration are recorded in the committed scorecard.

Treat this document as the meaning of “accepted production baseline” for
decoder-quality work until a later accepted change replaces it. A candidate
must name its precise delta from this configuration, source revision, corpus
and truth revision, reference decoder, and measured platform. Follow the
repository-wide [change-management process](../operations/change-management-v1.md)
for evaluation and closure.

## Compact-output acceptance (2026-09-24)

The output-only stage 5 change keeps the accepted decoder configuration and
MFSK decode path. `decode_iq_products` and the two compact CLI paths publish
ordered text/pictures and aligned one-second quality data. The large
diagnostic document is opt-in; `decode_iq` and the existing diagnostic-only
CLI invocation remain supported.

On the 1,800-second WRMI capture, the product path preserved the three
MFSK mode intervals and all nine picture artifacts byte-for-byte. It produced
35 ordered text items and 1,800 quality rows. Signal, noise, and confidence
were available in 1,691, 1,800, and 1,621 seconds respectively. Both product
schemas validated and shared the diagnostic baseline's run ID and input hashes.

Paired runs on the same Mac, same input and default configuration:

| Measure | Legacy diagnostic only | Compact products only |
| --- | ---: | ---: |
| Command wall time | 133.19 s | 134.05 s |
| Command user + system CPU | 127.77 s | 124.40 s |
| Maximum resident set size | 398.2 MB | 556.2 MB |
| macOS peak memory footprint | 274.6 MB | 253.7 MB |
| JSON output | 16,073,902 bytes | 131,215 bytes |
| PNG and component artifacts | 6,976,817 bytes | 6,976,817 bytes |
| Total published bytes | 23,050,719 bytes | 7,108,032 bytes |

The compact path took 0.86 s more wall time (0.6%) and 3.37 s less CPU
(2.6%). Its JSON was 99.2% smaller and total published output was 69.2%
smaller. The four-snapshot reception pass reports 235,929,600 logical IQ
bytes read, about 29% on top of the legacy manifest's 816,020,488-byte
diagnostic estimate for the shared decode. The increase in maximum RSS is
explained by mapped IQ pages being resident during the sparse pass: an
isolated four-window-per-second read of the capture raised current RSS from
26.5 MB to 257.0 MB while the mapping itself initially changed RSS by less
than 0.1 MB. That experiment's macOS peak memory footprint was only
19.4 MB. In the paired decode runs, macOS's peak memory-footprint accounting
decreased. These memory
measures are platform-specific and should be checked for the appliance before
deployment. The historical 2,771-second Linux ARM64 run is not a paired
performance comparator.

On 2026-09-25, compact-only output was further reduced by removing component
evidence `.npz` files after the image-quality calculation. Diagnostic output
retains them. For the accepted nine-picture capture, the prior compact run's
artifacts comprised 6,216,123 bytes of component evidence and 760,694 bytes
of PNGs. With the same manifests, compact-only published size would be
891,909 bytes instead of 7,108,032 bytes. The paired runtime and memory
figures above precede this retention change; the decoder and quality
calculations are unchanged.

## Automatic MFSK32 picture correction (2026-10-03)

PM accepted all practical qualification images and the automatic-dispatch
correction in [D-028](auto-mfsk32-pictures-change.md). The pipeline now sends
both acquired MFSK32 and MFSK64 text results to their existing picture paths,
preserving broadcast order and unique artifact/recovery references. Picture
filters, estimators and the accepted configuration above are unchanged.

The accepted pipeline SHA-256 is
`6256a56d5273f98ba02e071ee8582c6a6cafbc7c4302e9825887c3ecebcd6fba`.
All ten unchanged 48-kHz practical cases pass the existing gate, including
three MFSK32 grayscale pictures; the seven previous MFSK64 rasters remain
pixel-identical. The full suite passes (247 tests run, six expected skips),
the retained received broadcast preserves its text and nine PNG hashes, and
the representative Pi subset passes. The [acceptance record](../encoder/data/session9/practical-acceptance.json)
binds the PM decision to those results. Separate fixed-mode acquisition and
nondefault-rate quality limitations remain documented in the change record.
