from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import math
from typing import Callable

import numpy as np


def validate_text_sideband_options(
    text_sideband_mode: str,
    am_carrier_hz: float | None,
    text_sideband_workers: int,
    *,
    allow_automatic: bool = False,
    am_carrier_track: list[dict[str, int | float]] | None = None,
    sample_rate: float | None = None,
) -> list[dict[str, int | float]] | None:
    if text_sideband_mode not in ("single", "soft_sum", "peak_contrast"):
        raise ValueError("unsupported text sideband mode")
    if am_carrier_hz is None:
        if text_sideband_mode != "single" and not allow_automatic:
            raise ValueError("combined text sidebands require an explicit AM carrier offset")
    elif not math.isfinite(am_carrier_hz):
        raise ValueError("AM carrier offset must be finite")
    if type(text_sideband_workers) is not int or text_sideband_workers not in (1, 2):
        raise ValueError("text sideband workers must be 1 or 2")
    if am_carrier_track is not None:
        if text_sideband_mode == "single" or am_carrier_hz is None:
            raise ValueError("an AM carrier track requires combined sidebands and a carrier offset")
        if sample_rate is not None and abs(am_carrier_hz) >= sample_rate / 2:
            raise ValueError("AM carrier offset must lie within the IQ Nyquist band")
    return validate_am_carrier_track(am_carrier_track, sample_rate=sample_rate)


def validate_am_carrier_track(
    track: list[dict[str, int | float]] | None,
    *,
    sample_rate: float | None = None,
) -> list[dict[str, int | float]] | None:
    """Validate and copy carrier anchors in absolute IQ input-sample coordinates."""
    if track is None:
        return None
    if not isinstance(track, list) or not track:
        raise ValueError("AM carrier track must be a nonempty list of anchors")
    previous_sample = -1
    anchors = []
    for anchor in track:
        if not isinstance(anchor, dict) or anchor.keys() != {"input_sample", "carrier_hz"}:
            raise ValueError("AM carrier track anchors require input_sample and carrier_hz")
        input_sample = anchor["input_sample"]
        carrier_hz = anchor["carrier_hz"]
        if type(input_sample) is not int or input_sample <= previous_sample:
            raise ValueError("AM carrier track input samples must be nonnegative and strictly increasing")
        try:
            finite_hz = type(carrier_hz) in (int, float) and math.isfinite(carrier_hz)
        except OverflowError:
            finite_hz = False
        if not finite_hz:
            raise ValueError("AM carrier track frequencies must be finite numbers")
        if sample_rate is not None and abs(carrier_hz) >= sample_rate / 2:
            raise ValueError("AM carrier track frequencies must lie within the IQ Nyquist band")
        anchors.append({"input_sample": input_sample, "carrier_hz": float(carrier_hz)})
        previous_sample = input_sample
    return anchors


def am_carrier_frequency_at(
    input_samples: np.ndarray,
    reference_hz: float,
    track: list[dict[str, int | float]] | None,
) -> float | np.ndarray:
    if track is None:
        return reference_hz
    return np.interp(
        input_samples,
        [anchor["input_sample"] for anchor in track],
        [anchor["carrier_hz"] for anchor in track],
    )


def mirrored_tone_frequencies(
    frequencies: np.ndarray, am_carrier_hz: float | np.ndarray, sample_rate: float
) -> np.ndarray:
    """Mirror a tone bank around a fixed carrier or one carrier per symbol row."""
    if isinstance(am_carrier_hz, np.ndarray):
        am_carrier_hz = am_carrier_hz[:, None]
    nyquist_hz = sample_rate / 2
    if not np.all(np.abs(frequencies) < nyquist_hz):
        raise ValueError("primary MFSK tones must lie within the IQ Nyquist band")
    if not (np.all(frequencies > am_carrier_hz) or np.all(frequencies < am_carrier_hz)):
        raise ValueError("primary MFSK tones must lie on one side of the AM carrier")
    if not np.all(np.abs(am_carrier_hz) < nyquist_hz):
        raise ValueError("AM carrier offset must lie within the IQ Nyquist band")
    mirrored = am_carrier_hz + (am_carrier_hz - frequencies)
    if not np.all(np.abs(mirrored) < nyquist_hz):
        raise ValueError("mirrored MFSK tones must lie within the IQ Nyquist band")
    return mirrored


def observe_tone_banks(
    observe: Callable[[np.ndarray], np.ndarray],
    primary_frequencies: np.ndarray,
    mirrored_frequencies: np.ndarray,
    workers: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Correlate one bounded block with each bank in primary logical order."""
    if workers == 1:
        return observe(primary_frequencies), observe(mirrored_frequencies)
    with ThreadPoolExecutor(max_workers=2) as executor:
        primary = executor.submit(observe, primary_frequencies)
        mirrored = executor.submit(observe, mirrored_frequencies)
        return primary.result(), mirrored.result()
