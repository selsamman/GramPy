# Picture-only audio stutter recovery

Historical qualification record for the accepted November 30, 2026 revision.
The integrated decoder measures brief modem-band power dips during sample
inspection. The picture path confirms a lasting step using local raster
evidence and agrees with the measured post-picture flush before changing the
component clock. The received IQ and original sample coordinates are preserved.
The accepted text receiver and symbol clock source files match prior production
byte for byte.

The maintained corpus has two independently verified picture examples.
July 22 WRMI program 458 picture 7 improved raw MAE from 34.67 to 11.39 while
aligned MAE rose from 10.68 to 11.39. Sam reviewed the visible alignment repair
and accepted the aligned-MAE finding under the preceding scorecard. July 29
WRMI program 459 picture 10 improved raw MAE from 20.35 to 8.89. The wider
candidate confirmed a step of 1,099 samples in that picture at 48 kHz.
Nine maintained rasters changed. The four complete scored text outputs
exactly matched the preceding production decoder. Both October WRMI leaves
showed improved alignment and the two WINB leaves matched the preceding
decoder. The October recordings remain development inputs.

The integrated checkout reproduced all scores and raster identities from the
qualified picture-only source. Twelve focused tests and 269 regular tests
passed. The separate full-broadcast gate against the previous baseline
reported the one reviewed aligned-MAE finding. The newly adopted baseline
records the fresh integrated scores and image hashes. The qualification
record binds that snapshot to its source hashes, unchanged inputs, and
score contracts. The recorded Git revision identifies the starting checkout.
File hashes identify the evaluated source.

Paired serial benchmarks used three fresh processes per variant and input.
The affected RGB control took 5.9% longer on Mac and 2.9% longer on Pi.
The clean RGB control took 7.8% longer on Mac and 0.6% longer on Pi.
Clean WINB text was within 0.4% on both platforms. All measured pairs retained
the same full-pass counts. The performance file contains CPU time, peak RSS,
logical IQ access, and warning and confirmation counts.

## Evidence for future text timing work

In the October 28 WRMI MFSK64 development replay, a symbol spans 256 samples
at 16 kHz. The two measured steps were 156 and 78 samples. Adding the first
step to a coarse clock already near the post-step phase left the clock
about 80 samples off after the jump. In the full passage, production
differed from the WINB repeat at 2 characters and the original correction
at 36. Anchoring the corrected grid to the observed tone transitions gave
an exact match across all 1,974 characters.

The July 22 WRMI phase-anchored replay later emitted an extra EOT at
input sample 39,774,946. The decoded marker had 0.757 normalized Viterbi
confidence and no damage flag. It closed the frame 8.832 seconds early.
Removing just that event for diagnostic scoring cut the broadcast from
345 to 180 errors, compared with 236 for production. Short replays at phase
226 modulo the 768-sample symbol reproduced the extra marker. At phases
179 and 348 they retained only the expected EOT. The measured phase
near the event was weak. This case distinguishes clock tracking over
long stretches from the framing consequences of a single control error.

The framing cross-check fell back to uncorrected text on July 22 and in
the October passage. It retained the aggregate July 29 improvement
(340 to 192 errors), with two 200-character windows worsening by 2 and
10 errors. Future text work should measure local errors and changes in
STX/EOT decisions alongside whole-broadcast scores. These are historical
measurements. The accepted candidate confines recovery to pictures.

[Current decoder baseline](../../../decoder/production-baseline.md) ·
[Adopted scorecard](../../../../tests/fixtures/broadcast-baseline.json) ·
[Qualification identities](qualification.json) · [Paired performance](performance.json)
