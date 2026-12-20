# Decoder design

## Purpose

The direct decoder consumes SigMF IQ recordings or bounded sample intervals
and produces deterministic MFSK32/MFSK64 text and picture results with
manifested provenance. It is an importable library with a thin CLI wrapper.

## Enduring design principles

- Preserve original-IQ sample coordinates and ancestry through derived data.
- Keep protocol interpretation separate from receiver acquisition and DSP.
- Use explicit state and bounded working sets so the implementation can run on
  the target Raspberry Pi.
- Prefer deterministic, reproducible results for identical input, configuration,
  dependency versions, and floating-point architecture.
- Preserve uncertainty and diagnostic evidence where it supports future
  improvement, without making diagnostics silently alter final decisions.
- Use offline look-ahead when it materially improves quality; streaming is a
  future organization, not a requirement for every implementation.
- Keep the decoder compatible with the existing IQ-preprocessor and appliance
  boundaries while those integrations mature.

## Major responsibilities

The decoder separates acquisition and coordinate handling, carrier and timing
tracking, tone evidence, soft bit mapping, deinterleaving and FEC, Varicode and
framing, picture assembly, and artifact publication. Implementations may fuse
or share work internally, but those observable responsibilities and contracts
remain distinct.

The public product path reuses the decoded event and picture results directly.
It assembles ordered text, then makes a sparse read-only spectral pass over
stored post-AGC IQ for signal and noise, and aligns decoder evidence to that
same one-second grid for a quality proxy. The optional large diagnostic
manifest is assembled only when requested. This second IQ pass is separate
from MFSK demodulation and does not change decode decisions.

The compact text receiver can restart after a picture or sustained signal
loss. A loss resets local decoded bit indices while the tone observer's clock
continues. Recovered events use the source intervals of the codeword and its
recognition bit to place the event and any following picture on that clock.
Diagnostic text epochs distinguish these restarts in the merged timeline.

For picture components, the decoder shifts a low-pass FIR to the acquired
modem frequency. Rejecting the mirrored band before measuring each component
prevents interference in short windows. Whole-window and ranged decoding
use the same complex taps and delay compensation. Small inline pictures
retain their unfiltered path when the prologue shows no appreciable mirror.

## Design rationale

This document and the accompanying contracts and validation records preserve
the design decisions needed to maintain GramPy. Archived development material
is intentionally not a repository dependency or implementation instruction.
