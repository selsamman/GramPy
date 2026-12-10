# Received MFSK timing and mode acquisition, December 10, 2026

The starting GramPy revision was `d864b1276582f28bcb27d257fb22c158a3372f68`. The Kiwi and WINB 30-minute recordings and their three reviewed cases are in the received sidecar. The inventory binds the original SigMF files and the external expectations by SHA-256. Four existing scorecard identity entries in the corpus catalog were reconciled against their files and the previous inventory. Both the corpus verifier and the full 310-file sidecar verifier passed.

## Independent qualification

| Case | Evidence used by the receiver | Observed result |
| --- | --- | --- |
| December 10 WRMI intro and article | A carrier on each side of a quiet gap around 176.6 s, with different symbol phases in the adjacent MFSK32 text | Independent decoding on each side retained both reviewed passages on four-minute and longer input. The timing check passed with both supplemental RSID paths disabled. |
| December 10 WRMI extended ID | A strict escape followed at the expected time and frequency by an MFSK64 word with six symbol disagreements, corroborated by the following payload | The receiver entered MFSK64 at 464.0 s and recovered the reviewed passage. The test passed with burst timing and lower-sideband recovery disabled. |
| October 22 WINB closing ID | A strict lower-sideband MFSK32 word at 1648.514 s, with corresponding upper-sideband tones | The receiver acquired the closing MFSK32 segment at 1649.9 s. The test passed with burst timing and extended-ID recovery disabled. |

A generated two-burst recording produced a timing cut for a half-symbol phase step. The same pause with phase continuity produced zero cuts. A damaged extended identifier with generated MFSK64 payload triggered recovery. Silence and continuing MFSK32 after the same identifier both produced zero switches.

## Behavior and limits

The bounded MFSK32 text path measures timing on both sides of a candidate restart. Each phase comparison uses 128 symbol periods beyond the adjoining carrier region. A new lock requires measurable phase contrast on both sides and an offset of at least one eighth of a symbol. This qualifies reacquisition across carrier–quiet–carrier boundaries. Arbitrary in-text sample slips and continuous drift require separate evidence.

The extended-ID fallback requires the escape, a secondary word within six symbol differences, and support from at least three two-second payload windows forming a majority of those tested. Each supporting window must favor the MFSK64 grid by over 4 dB and show at least four tones and adequate concentration. Strict upper-sideband IDs retain precedence within the block. Received-case coverage is one example of each recovery mechanism; it does not estimate a field false-switch probability.

## Integrated Mac qualification

The complete regular suite passed all 323 tests. All nine full captures produced MFSK32 → MFSK64 → MFSK32. On the four existing scored broadcasts the fresh automatic GramPy/fldigi comparison passed with zero missed and zero false acquisitions in GramPy, identical picture hashes to the accepted baseline, and no increases in unmatched text or picture MAE. The three other existing broadcasts were checked for their mode sequence.

The integrated decoder reproduced the candidate's mode segments, text and raster hashes on the full Kiwi and October WINB replays. Nine Kiwi and twelve WINB PNGs were marked complete, and their on-disk hashes were verified. Pixel accuracy on these two new cases does not have an independent reference score.

The [qualification data](qualification.json) identify the exact decoder sources, suite result and mode sequence for each replay.

## Radiogram Pi worker

The deployed Radiogram worker decoded the 30-minute Kiwi capture with the isolated candidate on its import path. The replay took 2,768 seconds (46 min 8 s) at low scheduling priority. The three segment starts matched the Mac. The independently reviewed intro, article and MFSK64 passage were present. All nine PNGs passed file hash and dimension checks against the Pi manifest. Five file hashes matched the Mac. Across the remaining four images, five 8-bit channel values differed by one level. This run measured end-to-end elapsed time; it did not measure the incremental cost of the fallback.

## Disposition

The two immutable capture pairs and three case definitions were promoted to the installed sidecar. The decoder, tests, inventory and content-free qualification record are in the GramPy working tree. All 323 tests and the final four-broadcast gate used the integrated source and durable corpus paths. Package release, sidecar publication and installation on deployed receivers are separate steps.

After verifying the durable replacements, the two owned local work directories, the completed Pi command state and the isolated remote replay directory were removed. The original occurrence exports were preserved.
