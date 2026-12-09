"""Bounded estimation of a residual AM carrier in stored complex IQ."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

import numpy as np
from scipy import fft

from .sigmf import SigmfRecording


_METHOD = "sparse-am-carrier.v1"
_SEARCH_HZ = 200.0
_MAX_SNAPSHOTS = 24
_MIN_SNAPSHOTS = 3
_MATCH_HZ = 0.15
_FIXED_MAX_ERROR_HZ = 3.0
_TRACK_MAX_STEP_HZ = 4.0
_TRACK_MAX_GAP_SECONDS = 120.0
_TRACK_MAX_SINGLE_MISS_SECONDS = 200.0
_TRACK_MAX_SINGLE_MISS_SHIFT_HZ = 1.5
_TRACK_MAX_UNVERIFIED_SECONDS = 360.0
_STARTUP_SECONDS = (0, 12, 28, 50, 79, 120)
_MIN_LINE_MARGIN_DB = 15.0
_MIN_UNVERIFIED_LINE_MARGIN_DB = 20.0
_MIN_MIRROR_MARGIN_DB = 10.0
_MIN_MIRROR_COHERENCE = 0.16
_MIN_SIDEBAND_TO_CARRIER_POWER = 10 ** (-45 / 10)
_MODULATION_LOW_HZ = 600.0
_MODULATION_HIGH_HZ = 2_500.0
_MIN_MODULATION_HIGH_HZ = 1_800.0


@dataclass(frozen=True)
class _Peak:
    signed_bin: int
    frequency_hz: float
    margin_db: float
    power: float


def estimate_am_carrier(recording: SigmfRecording) -> dict[str, Any]:
    """Resolve an AM carrier only when a persistent line and AM symmetry agree.

    Frequencies are relative to the stored IQ center. Windows span the requested
    interval, with extra coverage at the start of longer recordings and at most
    48 seconds of IQ in total. Track anchors use original sample coordinates.
    """
    rate = recording.sample_rate
    start, stop = recording.requested_start, recording.requested_stop
    band_high = min(_MODULATION_HIGH_HZ, rate / 2 - _SEARCH_HZ)
    result: dict[str, Any] = {
        "method": _METHOD,
        "status": "unresolved",
        "carrier_hz": None,
        "carrier_track": None,
        "estimate_kind": None,
        "reason": "insufficient_bandwidth",
        "search_hz": [-_SEARCH_HZ, _SEARCH_HZ],
        "requested_read_samples": 0,
        "maximum_materialized_samples": 0,
        "snapshots": [],
    }
    if band_high < _MIN_MODULATION_HIGH_HZ:
        return result

    length = min(int(2 * rate), (stop - start) // _MIN_SNAPSHOTS)
    if length < rate:
        result["reason"] = "insufficient_samples"
        return result

    count = min(_MAX_SNAPSHOTS, (stop - start) // length)
    spacing = rate / length
    window = np.hanning(length).astype(np.float32)
    band_bins = np.arange(
        math.ceil(_MODULATION_LOW_HZ / spacing), math.floor(band_high / spacing) + 1
    )
    band_fft_size = fft.next_fast_len(2 * int(band_bins[-1]) + 1)
    modulation_spectra = np.zeros((2, band_fft_size), dtype=np.complex64)
    line_lists: list[list[_Peak]] = []
    matched_frequencies: list[list[float]] = []
    result["snapshot_samples"] = length
    positions = _snapshot_positions(start, stop - length, count, rate)
    for position in positions:
        samples = recording.read_complex64(position, position + length)
        result["requested_read_samples"] += length
        result["maximum_materialized_samples"] = length
        snapshot: dict[str, Any] = {"sample_start": position}
        result["snapshots"].append(snapshot)
        if not np.all(np.isfinite(samples)):
            snapshot["status"] = "nonfinite_samples"
            line_lists.append([])
            matched_frequencies.append([])
            continue

        spectrum = fft.fft(samples.astype(np.complex128) * window, overwrite_x=True)
        lines = _spectral_peaks(spectrum, spacing, _SEARCH_HZ, _MIN_LINE_MARGIN_DB)
        line_lists.append(lines)
        snapshot["strongest_line_hz"] = lines[0].frequency_hz if lines else None
        snapshot["strongest_line_margin_db"] = lines[0].margin_db if lines else None
        snapshot["line_peaks"] = [
            {"frequency_hz": peak.frequency_hz, "margin_db": peak.margin_db} for peak in lines[:8]
        ]
        if lines:
            strong_mirrors, verified = _verified_lines(
                spectrum, lines, spacing, band_bins, modulation_spectra,
            )
        else:
            strong_mirrors, verified = [], []
        snapshot["mirror_peaks"] = strong_mirrors
        matched_frequencies.append(verified)

    # Coincident alternatives across snapshots are evidence of multiple
    # possible carriers, even if their offsets would fit within one drift bound.
    minimum_support = max(2, math.ceil(count / 5))
    confirmed = {index: matches[0] for index, matches in enumerate(matched_frequencies) if len(matches) == 1}
    result["mirror_supported_snapshots"] = len(confirmed)
    required_lines = math.ceil(0.75 * count)
    if sum(bool(lines) for lines in line_lists) < required_lines:
        result["reason"] = "no_persistent_carrier_line"
    elif sum(len(matches) > 1 for matches in matched_frequencies) >= 2:
        result["reason"] = "ambiguous_carrier"
    elif len(confirmed) < minimum_support:
        result["reason"] = "insufficient_mirror_evidence"
    else:
        center = float(np.median(list(confirmed.values())))
        result["verified_spread_hz"] = max(confirmed.values()) - min(confirmed.values())
        track = _follow_carrier(positions, line_lists, confirmed, rate)
        result["line_supported_snapshots"] = len(track)
        for index, snapshot in enumerate(result["snapshots"]):
            snapshot["tracked_hz"] = track.get(index)
        if len(track) < required_lines:
            result["reason"] = "unstable_carrier"
            result["track_issue"] = "insufficient_line_support"
            return result
        if not _mirror_evidence_spans(positions, confirmed, rate):
            result.update(reason="unstable_carrier", track_issue="uncorroborated_interval")
            return result

        if (
            max(abs(hz - center) for hz in track.values()) <= _FIXED_MAX_ERROR_HZ
            and min(track) <= 1 and max(track) >= count - 2
        ):
            result.update(status="resolved", reason=None, estimate_kind="fixed", carrier_hz=center)
        else:
            issue = _track_discontinuity(positions, track, rate)
            if issue is None:
                result.update(
                    status="resolved", reason=None, estimate_kind="tracked", carrier_hz=center,
                    carrier_track=[
                        {"input_sample": positions[index] + length // 2, "carrier_hz": hz}
                        for index, hz in sorted(track.items())
                    ],
                )
            else:
                result.update(reason="unstable_carrier", track_issue=issue)
    return result


def _snapshot_positions(start: int, last: int, count: int, rate: float) -> list[int]:
    startup = []
    if (last - start) / (count - 1) > 15 * rate:
        startup = [start + int(seconds * rate) for seconds in _STARTUP_SECONDS[:-1]]
        start += int(_STARTUP_SECONDS[-1] * rate)
        count -= len(startup)
    return startup + [start + index * (last - start) // (count - 1) for index in range(count)]


def _follow_carrier(
    positions: list[int], line_lists: list[list[_Peak]], confirmed: dict[int, float], rate: float,
) -> dict[int, float]:
    track = confirmed.copy()
    verified_indices = list(confirmed)
    for left, right in zip(verified_indices, verified_indices[1:]):
        change = confirmed[right] - confirmed[left]
        for index in range(left + 1, right):
            fraction = (positions[index] - positions[left]) / (positions[right] - positions[left])
            predicted = confirmed[left] + fraction * change
            line = _narrow_line_near(
                line_lists[index], predicted, _FIXED_MAX_ERROR_HZ,
                bracketed=abs(change) <= _TRACK_MAX_STEP_HZ,
            )
            if line is not None:
                track[index] = line

    # Only propagate a spectrally isolated line continuously outward from an
    # AM-confirmed anchor. The denser startup windows resolve receiver warmup.
    first, last = verified_indices[0], verified_indices[-1]
    for edge, indices in ((first, range(first - 1, -1, -1)), (last, range(last + 1, len(positions)))):
        previous = edge
        for index in indices:
            delta = abs(positions[index] - positions[previous]) / rate
            line = _narrow_line_near(line_lists[index], track[previous], _track_step_limit(delta))
            if line is not None:
                track[index] = line
                previous = index
    return track


def _narrow_line_near(
    lines: list[_Peak], predicted: float, tolerance: float, *, bracketed: bool = False,
) -> float | None:
    options = [
        line for line in lines
        if line.margin_db >= _MIN_UNVERIFIED_LINE_MARGIN_DB
        and abs(line.frequency_hz - predicted) <= tolerance
    ]
    if not options:
        return None
    strongest = options[0]
    # A possible DC spur needs AM corroboration. Keep it in the ranking so a
    # weaker neighboring peak cannot stand in for a discarded DC component.
    if abs(strongest.frequency_hz) <= 0.20:
        return None
    comparable = [line for line in options if strongest.margin_db - line.margin_db < 6.0]
    # Closely spaced Doppler components can both be compatible with the same
    # mirror bank. At 2 Hz separation their mirrors differ by at most 4 Hz.
    if any(abs(strongest.frequency_hz - line.frequency_hz) > 2.0 for line in comparable):
        if not bracketed:
            return None
        # Both neighboring AM-confirmed windows constrain the prediction.
        # Require a close line and keep all comparable alternatives within
        # the same 6 Hz reflected-frequency error budget as a fixed estimate.
        nearest = min(comparable, key=lambda line: abs(line.frequency_hz - predicted))
        if (
            abs(nearest.frequency_hz - predicted) > 1.0
            or abs(nearest.frequency_hz) <= 0.20
            or any(abs(nearest.frequency_hz - line.frequency_hz) > _FIXED_MAX_ERROR_HZ for line in comparable)
        ):
            return None
        return nearest.frequency_hz
    return strongest.frequency_hz


def _track_step_limit(seconds: float) -> float:
    return min(_TRACK_MAX_STEP_HZ, 1.25 + 0.18 * seconds)


def _mirror_evidence_spans(positions: list[int], confirmed: dict[int, float], rate: float) -> bool:
    corroborated = sorted(confirmed.keys() | {0, len(positions) - 1})
    return all(
        (positions[right] - positions[left]) / rate <= _TRACK_MAX_UNVERIFIED_SECONDS
        for left, right in zip(corroborated, corroborated[1:])
    )


def _track_discontinuity(
    positions: list[int], track: dict[int, float], rate: float,
) -> str | None:
    indices = sorted(track)
    if indices[0] != 0 or indices[-1] != len(positions) - 1:
        return "unobserved_edge"
    for left, right in zip(indices, indices[1:]):
        delta = (positions[right] - positions[left]) / rate
        shift = abs(track[right] - track[left])
        if shift > _track_step_limit(delta):
            return "frequency_step"
        if delta > _TRACK_MAX_GAP_SECONDS:
            # An isolated fade can be interpolated between closely agreeing
            # measurements. Wider holes cannot establish continuity.
            if (
                right - left != 2 or delta > _TRACK_MAX_SINGLE_MISS_SECONDS
                or shift > _TRACK_MAX_SINGLE_MISS_SHIFT_HZ
            ):
                return "unobserved_interval"
    return None


def _spectral_peaks(
    spectrum: np.ndarray, spacing: float, limit_hz: float, min_margin_db: float
) -> list[_Peak]:
    half_width = math.floor(limit_hz / spacing) + 1
    bins = np.arange(-half_width, half_width + 1)
    power = np.square(np.abs(spectrum[bins]).astype(np.float64))
    floor = max(float(np.median(power)), np.finfo(np.float64).tiny)
    threshold = floor * 10 ** (min_margin_db / 10)
    interior = power[1:-1]
    maxima = np.flatnonzero(
        (interior > power[:-2]) & (interior >= power[2:]) & (interior >= threshold)
    ) + 1
    peaks = []
    for index in maxima:
        left, middle, right = np.log(np.maximum(power[index - 1:index + 2], np.finfo(float).tiny))
        offset = 0.5 * (left - right) / (left + right - 2 * middle)
        frequency = float((bins[index] + offset) * spacing)
        if abs(frequency) <= limit_hz:
            peaks.append(_Peak(
                int(bins[index]), frequency, float(10 * (math.log10(power[index]) - math.log10(floor))),
                float(power[index]),
            ))
    return sorted(peaks, key=lambda peak: peak.power, reverse=True)


def _verified_lines(
    spectrum: np.ndarray,
    lines: list[_Peak],
    spacing: float,
    band_bins: np.ndarray,
    modulation_spectra: np.ndarray,
) -> tuple[list[dict[str, Any]], list[float]]:
    # The product of the isolated sidebands has a component at twice the
    # carrier: ideal AM has conjugate sidebands when shifted to the carrier.
    # A receiver DC spur is outside both filters and cannot corroborate itself.
    band = np.vstack((spectrum[band_bins], spectrum[-band_bins]))
    if not np.any(band[0]) or not np.any(band[1]):
        return [], []
    # Scale before converting to complex64 so unusually large/small float IQ
    # cannot overflow or underflow the sideband-product calculation.
    band_power = float(np.min(np.sum(np.square(np.abs(band)), axis=1)))
    band /= np.max(np.abs(band), axis=1, keepdims=True)
    modulation_spectra[0, band_bins] = band[0]
    modulation_spectra[1, -band_bins] = band[1]
    upper, lower = fft.ifft(modulation_spectra, axis=1)
    normalization = float(np.linalg.norm(upper) * np.linalg.norm(lower))
    product = fft.fft(upper * lower)
    product_peaks = _spectral_peaks(product, spacing / 2, _SEARCH_HZ, _MIN_MIRROR_MARGIN_DB)

    diagnostics: list[dict[str, Any]] = []
    verified: dict[float, float] = {}
    for peak in product_peaks:
        coherence = math.sqrt(peak.power) / normalization
        if coherence < _MIN_MIRROR_COHERENCE:
            break
        center_line = min(lines, key=lambda line: abs(line.frequency_hz - peak.frequency_hz))
        diagnostic: dict[str, Any] = {
            "frequency_hz": peak.frequency_hz,
            "line_hz": center_line.frequency_hz,
            "coherence": coherence,
            "coherence_away_from_strongest_pair": None,
            "verified": False,
        }
        diagnostics.append(diagnostic)
        if abs(center_line.frequency_hz - peak.frequency_hz) > _MATCH_HZ:
            continue
        if band_power < _MIN_SIDEBAND_TO_CARRIER_POWER * center_line.power:
            continue

        partner_bins = band_bins - peak.signed_bin
        pair_mask = (partner_bins >= band_bins[0]) & (partner_bins <= band_bins[-1])
        positive_bins = band_bins[pair_mask]
        pairs = (
            modulation_spectra[0, positive_bins]
            * modulation_spectra[1, -partner_bins[pair_mask]]
        )
        strongest_bin = positive_bins[np.argmax(np.abs(pairs))]
        # One stationary pair of tones can mimic modulation. Require coherent
        # energy outside its narrow frequency neighborhood as well.
        other_bins = abs(positive_bins - strongest_bin) * spacing > 20.0
        residual = float(abs(np.sum(pairs[other_bins]))) / (product.size * normalization)
        diagnostic["coherence_away_from_strongest_pair"] = residual
        if residual >= max(0.05, 0.15 * coherence):
            diagnostic["verified"] = True
            verified.setdefault(center_line.frequency_hz, peak.frequency_hz)
    return diagnostics, list(verified.values())
