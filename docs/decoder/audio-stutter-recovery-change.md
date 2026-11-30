# Shared audio stutter recovery

- **Status** — picture-only recovery integrated and baseline adopted, 2026-11-30
- **Work mode** — sidecar/alternative evaluation against the accepted decoder
- **Change ID** — `20261128-audio-stutter-recovery`

## Request and baseline

The final accepted scope is picture timing recovery. Text timing and framing
were evaluated and deferred. The integrated build passed focused and regular
tests, reproduced the qualified raster hashes and preserved the scored text.
The previously reviewed aligned-MAE finding for July 22 picture 7 is recorded
with the fresh scorecard. [Qualification and source identities](../provenance/changes/20261128-audio-stutter-recovery/README.md)

Recover text and picture alignment when the received audio briefly goes quiet
and then resumes late. Run candidate detection during an existing sample pass.
Keep the normal path cheap for recordings with no confirmed timing changes.
The first candidate should cover MFSK32 and MFSK64 through the existing
automatic and fixed-mode decoder paths. Wire formats, encoder changes and
appliance deployment are outside this change.

Use the accepted [decoder baseline](production-baseline.md), the
[broadcast gate and score limits](../../tests/fixtures/broadcast-baseline.json),
and the [pinned policy](../../tests/fixtures/broadcast-regression.json).
The definition checkout is `3262d7e839f91b2d3a385adccc41fa9968566201`.
Freeze the actual baseline and candidate source hashes, effective decoder
configuration, input and truth identities, pinned fldigi 4.2.13 reference,
and runtime environment for each paired run. Use fresh baseline and candidate
outputs on the same IQ, scorer and platform.

## 1. Establish the cases

- Reproduce the October investigation with the four leaf-image captures,
  two WRMI and two WINB. Use the leaf images and long MFSK64 text excerpt
  as known development cases.
  WINB waveform matches independently establish about 10 ms of added time in
  the Oct 24 leaf, two steps of about 7 and 9 ms in the Oct 28 leaf, and about
  10 ms during Oct 28 text. Keep the October recordings as local development
  evidence. The decoder under evaluation receives one capture at a time.
- Find the reported corpus image by ranking existing raw-versus-aligned
  score differences and changes in the component alignment path. Start with
  program 458, Jul 22 WRMI, picture 7. Its baseline raw MAE is 34.67/255 and
  aligned MAE is 10.68/255, the largest gap in the maintained full-broadcast
  scorecard. This is a priority for inspection. Verify a timing step in the
  IQ before treating it as a stutter case. Keep the other suspect pictures
  available if the first case has a different source of distortion.
- Inventory the broader received sidecar for similar events. Its installed
  index has six WRMI captures and one WINB capture. The frozen gate selects
  three WRMI and one WINB. Treat station, fade and timing annotations as
  evidence to measure on each recording. Include independently verified clean
  controls and ordinary fades, since the maintained WINB case is itself
  reception-damaged.

## 2. Build a minimal candidate

1. Add a streaming candidate detector to an existing shared sample pass.
   Evaluate the sample-inspection pass first. Carry filter state and pending
   intervals across blocks. Use modem-band energy, local signal level and
   near-carrier energy where the carrier is observable. Refine with acquisition
   estimates on IQ already in use if needed. Emit bounded warning intervals
   in original input-sample coordinates and record which were investigated.
   Keep an empty-warning fast path with no extra full read, no IQ copy and
   no retry. Bound confirmation work on noisy recordings with many warnings.
   Measure the cost of this detection path before widening it.
2. Confirm text warnings using tone transitions on both sides of the warning.
   Compare continuous timing with a positive timing step, and require a
   consistent fit after the warning. Reuse the existing erasure handling for
   insufficient symbol evidence near a confirmed gap. Preserve symbol order,
   FEC state where valid, and original input coordinates.
3. Confirm picture warnings using an independently measured post-picture
   flush onset to constrain total delay. Test the location and size of each
   proposed step against local component and raster alignment, including
   color-plane seams where supported. An end offset alone cannot apportion
   several gaps. Leave weak cases on the original timing and record why.
4. Apply confirmed steps through shared timing or sample mapping that keeps
   the original IQ and public timestamps intact. Advance the IQ position
   without advancing the logical symbol or component count. Use bounded
   remeasurement and keep uncertain boundary samples or actual losses
   visible in damage or erasure evidence. Record warning and confirmed-step
   intervals, skipped sample counts and confirmation source. Verify that
   short, bounded and automatic reads do not apply a step twice.

## 3. Qualify correctness, scorecards and cost

| Evidence | What to establish |
| --- | --- |
| Independently generated fixtures | Encode project-authored text and tall, distinctive RGB and grayscale patterns with known expected output. Inject known added gaps into text and pictures, including multiple gaps, sub-symbol and sub-component offsets, and a gap crossing a processing-block or range boundary. Pair these with clean IQ, same-duration fades or mutes, and actual input loss. Verify skip size and timing on positive cases, zero invented skips on negatives, image and text recovery, and original-sample coordinate mapping. |
| Focused development replay | Compare the October WRMI/WINB pairs and the verified suspect corpus picture. Check before-and-after raw raster seams and the beginning of the post-picture flush. On the October text example, compare decoded output with the reviewed or repeated-reception reference and distinguish timing recovery from a demonstrable character improvement. |
| Full broadcast gate | Run the regular `all` suite and the separate `tools/broadcast-regression` workflow with unchanged input selection, truth, scorer and limits. Compare per-capture text CER and coverage, acquisition, and per-picture recall, completion and raw/aligned MAE. Expect raw MAE and alignment offsets to improve on verified stutter cases with truth. Treat aligned MAE as a companion measure because alignment can mask the defect. Preserve the frozen per-case and per-picture limits. |
| Human A/B | Use `tools/mfsk-image-review` with the baseline score root and one `--candidate LABEL=ROOT` per surviving candidate. Produce a local HTML page with truth where available, production before, candidate after, and pinned fldigi. Prioritize changed images, the suspected corpus image, and clean controls. Include the leaf as a supplemental before/after with the clean WINB decode explicitly labeled as a reception reference. Keep the unwarped rasters at matching scale and link score deltas and gap observations. Require visual review of changed images even when scores pass. |
| Paired performance | Measure integrated baseline versus candidate on the same clean and affected recordings, on the Mac and on a representative Pi subset. Repeat runs and report CPU, wall time, peak memory, IQ reads and bytes, warning count and number and cost of confirmations and retries. Verify no additional full sweep, no confirmation work when there are no warnings, and bounded checks when ordinary fades produce warnings. Include an affected and a normal case on Pi, and exercise both modes in the qualification set. |

Use managed Mac and Pi command files from the owned work directory. The
[regular test tiers](../operations/test-maintenance.md) and
[full-broadcast workflow](../operations/broadcast-regression.md) are separate.
Generate the candidate-set page from fresh score roots in addition to the gate's
default report. A numerical pass with changed PNGs can return status 3 and
still requires review.

## Fixtures and artifact disposition

Keep broadcast IQ, source material, decoded text and images, rendered
comparisons and other content-bearing derivatives outside Git. This applies
even if original broadcaster artwork is found. Use existing reviewed corpus
truth where available. A clean repeat reception can support waveform and
visual comparison when the original is missing. Keep such images unscored
for pixel truth under the existing rules unless independent truth is later
established. Repository tests may reference approved sidecar inputs by path.
Checkout-only tests use independently authored content and expectations.

Keep the four October downloads, exploratory outputs and supplemental
image-review assets in owned WIP during development. Qualify the change with
independently authored fixtures and the existing received corpus. Keep the
October captures out of the maintained test corpus unless development uncovers
an essential regression case those inputs cannot cover. Treat any proposed
addition as a separate decision and follow the
[sidecar intake process](../operations/sidecar-maintenance.md). Verify that
required validation runs with the October inputs unavailable. Preserve compact
non-content evidence and reusable tooling through the normal closeout.

## Acceptance and integration

Review the paired scorecards, HTML A/B and clean-path overhead together.
Accept the candidate only if it demonstrates recovery on verified timing
steps, preserves clean and fade controls, and passes the maintained numerical
and target checks. Record unresolved ambiguities and the chosen threshold and
performance tradeoffs. Product acceptance precedes changing the decoder or
scorecard baseline. Follow the [change-management cycle](../operations/change-management-v1.md)
for integration, final regression and exact owned-work cleanup. Git checkpoints
require explicit commit authorization.
