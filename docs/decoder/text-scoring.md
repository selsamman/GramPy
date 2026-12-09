# Text recovery and framing

The primary full-broadcast text measure is **reference coverage**: the fraction
of approved reference characters matched in order in the decoder output.
Missing STX or EOT must not exclude otherwise decoded text from this measure.
This policy is identified as `unframed-content-v1` in each scorecard.

Both GramPy and the pinned fldigi reference use the same text scorer. It
removes only NUL, STX and EOT control characters, then applies the existing
line-ending and presentation-space normalization. The ordered character
alignment remains `python-difflib-sequence-matcher-v1`. GramPy's established
picture-interval exclusions remain in place; the comparison does not decode
picture samples as text or reconstruct information missing from saved output.

## Separate recovery from unwanted output

| Measure | Meaning | Broadcast gate treatment |
| --- | --- | --- |
| `reference_coverage` | Matched reference characters / reference length | Must not decrease from the accepted baseline |
| `insertions` | Surplus output assigned by the alignment | Reported separately |
| `total_unmatched_output` | Insertions + substitutions | Increases require review, independently of numerical coverage success |
| `matched_output_fraction` | Matched characters / decoded length | Diagnostic |
| `character_error_rate` | (Substitutions + deletions + insertions) / reference length | Diagnostic; does not override recovered-text coverage |
| `framing_diagnostics` | Complete and unmatched markers, material excluded by the legacy rule | Diagnostic; does not decide which text enters the primary score |
| `legacy_framed` | Previous complete-STX/EOT text score | Historical comparison only |

“Unmatched” does not establish that text is noise. An announcement absent from
the approved reference can also be unmatched. Reference coverage and unwanted
output are complementary measures: neither should conceal the other. Missing
or nonfinite measurements still fail validation. Picture and acquisition
limits are unchanged by this scoring policy.

## Interpretation and boundaries

The alignment counts reference content at most once and in order. It is not a
calibrated proof that each short character match represents received text;
long noise stretches and repeated phrases can change its choices. Inspect
coherent passages and gained/lost reference positions when interpreting a
damaged recording or a small improvement. Four corpus recordings contain only
three distinct programs; aggregate character counts are not four independent
message samples.

The `text` accuracy command defaults to this recovery policy. Explicit
`--decoded-framing stx-eot` retains complete-frame scoring for legacy work.
Explicit `none` now uses this content policy and removes the three protocol
controls; it no longer measures literal transport-control characters.
Full-program direct/fldigi scores identify their policy so an old framed
baseline cannot silently be used with new unframed scores. Historical planning
reports remain explicitly separate from the current broadcast regression gate.

Scoring is not a reception-report cleanup rule. The raw event stream and
compact product can retain incomplete or uncertain text. A display may use
framing to organize or hide likely inter-message noise, but such decisions
must not feed back into the primary recovery measurement. No new confidence
cutoff or marker-recovery algorithm is introduced by this change.

See [full-broadcast regression](../operations/broadcast-regression.md) for
execution and review outcomes, and the
[scoring migration record](../provenance/changes/20261209-scoring-qualification/README.md)
for baseline conversion and qualification evidence.
