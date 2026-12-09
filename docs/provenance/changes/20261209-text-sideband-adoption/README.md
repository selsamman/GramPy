# Accepted AM text sidebands

Sam accepted the text improvements on December 9, 2026, explicitly deferred
bracketing changes and asked for production integration. This accepts the
downstream picture changes caused by improved text/header decoding; it does
not adopt the earlier experimental picture-sideband selector. No additional
image acceptance remains outstanding for this candidate.

## Accepted behavior

The public API and CLI default to soft_sum, automatic AM carrier estimation/
tracking and two tone-measurement workers. Both sidebands share input blocks
and one FEC decoder. An unresolved carrier or incompatible mirrored band uses
the earlier single-side decoder. Explicit single and fixed carrier overrides
remain available. Picture sample estimation, RSID and STX/EOT product admission
retain their algorithms. The client's uncertain-item filter is also unchanged.

Truth-based text evaluation uses unframed-content-v1 reference coverage, with
extra output reviewed separately. The historical complete-frame metric is a
diagnostic. The earlier [scoring migration](../20261209-scoring-qualification/README.md)
rescored the original baseline before candidate adoption; it was not a means
of setting candidate-specific quality limits.

## Acceptance evidence

[qualification.json](qualification.json) records the qualified source hashes,
input-manifest identities, old/new metrics and accepted picture hashes.
[integration.json](integration.json) records the integrated source identities,
fresh default-run metrics, package check and representative Pi measurements.
The baseline revision is explicit user acceptance of that qualified candidate,
not calibration to hide a failure. Inputs, truth, fldigi build, scoring contract
and the one-percent per-picture MAE allowance remain unchanged. Candidate text
coverage improves in every selected recording, with less unmatched output.

| Recording | Original coverage | Accepted automatic soft sum |
| --- | ---: | ---: |
| July 8 WRMI | 95.2433% | 99.6209% |
| July 18 WINB | 89.6373% | 94.2346% |
| July 22 WRMI | 98.9412% | 99.8292% |
| July 29 WRMI | 96.6542% | 99.9096% |

Across these four recordings (three distinct approved text programs), the
candidate gains 1,540 matched reference characters and reduces unmatched
output by 3,374. Relative to manually supplied soft-sum offsets it gains 26
matches overall, loses four on July 22 and emits 37 more unmatched characters.
No claim of general or per-case dominance over every manual setting follows.

All candidate rasters are byte-identical to the visually inspected manual-
offset soft-sum outputs. WINB adds two heavily damaged pictures; previously
decoded WINB picture 3 changes slightly within the allowance. July 29 picture
6 changes slightly and picture 7 improves. These effects arise downstream of
text/header/timing decisions, not a new picture pixel-combination algorithm.

The integrated production defaults passed all 318 regular tests and a fresh
four-broadcast gate against the adopted baseline. The gate invokes actual CLI
defaults without sideband flags. Source hashes remained unchanged throughout
the run. The regular suite took 201 seconds and the gate 939 seconds while
running concurrently; these are validation timings, not isolated performance
measurements.

A standard isolated build produced the source distribution and wheel. The
wheel was installed into separate scratch storage and tested outside the
source checkout: all four public-product integration tests and all four CLI
entry-point help checks passed. Packaged source/schema bytes were checked
against the checkout. This is a verification build at the unchanged 0.3.0
version, not a publication. The missing build frontend was installed only into
owned build scratch; the repository runtime environment was unchanged.

The final audit found exact agreement with the accepted automatic candidate:
all four recordings have identical score metrics, text events and raster
hashes. No new picture review is needed for the integration.

On a Raspberry Pi 3 Model B Plus (aarch64, Python 3.13.5), all 32 selected
carrier, tracking and sideband tests passed. These include authored MFSK32/
MFSK64 decoding through picture transitions and automatic AM/SSB handling.
Two received MFSK64 excerpts were measured twice in reversed variant order,
using a fresh process for each measurement and the existing target runtime.
The table reports median wall time in seconds:

| Excerpt | Legacy | Soft sum, one worker | Soft sum, two workers |
| --- | ---: | ---: | ---: |
| Damaged WINB, known carrier | 27.69 | 29.91 | 27.99 |
| July 22 control, automatic carrier | 31.93 | 34.94 | 32.49 |

One and two workers produced exactly identical events, scores and logical
read counts. Combining raised the damaged excerpt from 52/108 to 105/108
matched reference characters; the control remained 131/131. Two workers
reduced combining time by 6.4% and 7.0%; the two-worker paths took 1.1% and
1.8% longer than legacy on these bounded cases. All excerpt processes peaked
below 133 MiB RSS. The device reported no new swap-outs or throttling; eight
swap-ins occurred across the entire test and measurement batch. These are
short-excerpt measurements, not full-broadcast Pi performance guarantees.

The 9.4-second WINB cut lacked sufficient mirrored evidence for automatic
carrier estimation and correctly fell back to the legacy output. Its active
combining measurements therefore used the previously qualified known carrier;
they do not demonstrate automatic improvement on that cut. The 11.1-second
July 22 cut resolved automatically. Automatic handling of the complete WINB
recording is covered by the Mac full-broadcast gate. Carrier estimation adds
bounded input reads, but enabling a second tone worker does not duplicate them.

Native Windows execution is not claimed; static review found the existing
Windows-specific memory and subprocess handling preserved.

## Deferred work and retention

Bracketing changes are deferred. The investigation found real text both before
a late first STX and after a last observed EOT; low FEC confidence also occurs
on correct text. A possible inclusion-only safeguard is retaining a prefix
when an orphan EOT precedes its first STX. It is not a reliable non-data
classifier and is not included in this release scope. Picture-sideband
selection and RSID improvements are also not included.

Only non-content acceptance metadata is retained in this record. Required
validation uses the durable indexed received corpus and the committed gate,
not WIP manifests. Broadcast content remains external. The original inputs
and pinned fldigi references are unchanged, so no sidecar publication is
required to run the new baseline. Reproducible candidate outputs and delivery
artifacts stay in owned WIP until integration/delivery closeout; deferred
bracketing evidence must be preserved before any dependent WIP is deleted.

The exact owned Pi validation scratch was removed after its successful result
was consumed; the installed application was untouched. Managed run state was
consumed and removed. The local integration WIP remains a delivery checkpoint
with logs and the verification build, and earlier investigation WIP remains
for deferred work and disposition. No commit, version bump, publication or
sidecar change was performed.
