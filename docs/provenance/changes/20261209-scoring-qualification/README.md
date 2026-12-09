# Unframed text scoring and AM sideband qualification

Historical phase record: scoring revision authorized by Sam on December 9, 2026
and implemented. The explicit-carrier candidate completed Mac qualification.
Sam subsequently accepted the automatic-carrier text candidate and deferred
bracketing changes; see [production adoption](../20261209-text-sideband-adoption/README.md).
The configuration and pending decisions below describe this earlier phase.

## Decision and provenance

Complete STX/EOT admission was originally useful for tidy reception reports.
It also excluded correctly decoded unclosed messages from truth-based scoring.
Sam approved separating recovery measurement from tidiness after a saved-output
comparison of four complete recordings and the pinned fldigi reference.

The new `unframed-content-v1` scorer retains decoded text regardless of frame
closure, removes NUL/STX/EOT control characters, and keeps the existing
presentation normalization and ordered alignment. Reference coverage is the
primary text gate; extra/unmatched output is explicit and increases require
review. Conventional CER, complete-frame legacy scores and framing diagnostics
remain available. Picture/acquisition limits are unchanged.

The baseline migration uses accepted original single-sideband GramPy outputs
and the pinned fldigi output, not sideband-candidate scores. The committed
baseline's `scoring_migration` records previous baseline identity, old/new
measurements and source-output hashes. Raw outputs and truth remain external.
All legacy scores and the prior unframed experiment must reproduce before
baseline promotion. The product baseline and image identities remain unchanged.

## Scope and validation

The candidate combines normalized mirrored AM tone evidence with `soft_sum`.
It requires an explicit carrier offset and remains opt-in. Serial operation
remains the API default; two tone workers are evaluated on Mac. Ordinary
audio or IQ containing only one received sideband is not equivalent input.
No bracket-recovery retry, invented EOT, or new quality cutoff is included.

Regular tests, migrated baseline identity checks and a fresh four-broadcast
soft-sum run are required for this qualification. Changed raster identities
require candidate-set image review. Native Windows execution and target-Pi
performance are separate from Mac qualification; neither is claimed here.
The 54 focused checks and all 296 regular tests passed, with no excluded test
tiers. The fresh four-broadcast gate used `soft_sum`, two tone workers and the
previously measured per-capture carrier offsets. All numerical checks passed;
there were no unmatched-text-output review triggers. Actual saved manifest
settings were checked against the requested configuration. The gate returned
exit 3 solely because raster identities differ from the accepted baseline.

| Capture | Accepted original coverage, new scorer | Fresh soft-sum coverage | Unmatched output, original → soft sum |
| --- | ---: | ---: | ---: |
| WRMI July 8 | 95.24% | 99.40% | 1,309 → 908 |
| WINB July 18 | 89.64% | 94.20% | 7,507 → 4,768 |
| WRMI July 22 | 98.94% | 99.86% | 705 → 598 |
| WRMI July 29 | 96.65% | 99.91% | 766 → 602 |

Every fresh text score exactly reproduced the prior saved-output unframed
experiment. Every candidate raster matched the previously inspected soft-sum
raster byte-for-byte. WINB recovers two additional pictures, both heavily
damaged. Existing WINB image 3 and July 29 image 6 have small numerical
increases within the unchanged 1% allowance; July 29 image 7 improves. The
candidate-set review contains truth, accepted original, soft sum and fldigi.
Assistant visual inspection is supporting evidence, not human acceptance.

The regular suite and gate ran concurrently; their elapsed times are not an
isolated performance benchmark. The tone/fusion/stateful source identities
match the prior isolated July 22 worker benchmark, which measured 202.8 s for
single sideband versus 210.3 s for two-worker soft sum on the same Mac input.
That single-case 3.7% overhead is supporting evidence, not a universal or Pi
runtime claim. No new decoder passes or marker-recovery retries were added.

After frozen qualification, a gate-only guard was added to prevent unadopted
calibration files from being used as accepted baselines. All 13 targeted gate
and review tests passed after that change. It did not change decoder/scorer
source, candidate settings, score thresholds or the fresh qualification's
outcome against the explicitly adopted baseline.

Current work is retained under the owned December 9 scoring-qualification WIP;
it remains awaiting review rather than closed or deleted. Current supported
scoring behavior is documented in [text scoring](../../../decoder/text-scoring.md)
and [the regression workflow](../../../operations/broadcast-regression.md).
