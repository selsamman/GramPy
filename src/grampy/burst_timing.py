"""Find a change of MFSK32 symbol phase across an on-air burst boundary."""

import numpy as np
from scipy.ndimage import maximum_filter1d, median_filter


def tone_powers(samples, center, rate, period, phase=0):
    """Squared coherent power in each of the 16 tones for successive symbols."""
    count = (len(samples) - phase) // period
    rows = samples[phase:phase + count * period].reshape(count, period)
    lowest_hz = center - 7.5 * rate / period
    mixer = np.exp(-2j * np.pi * lowest_hz * np.arange(period) / rate)
    # A whole bounded text window can span several million samples. Limit the
    # complex FFT scratch to a small batch even on low-memory receivers.
    powers = np.empty((count, 16))
    for start in range(0, count, 128):
        batch = rows[start:start + 128] * mixer
        powers[start:start + len(batch)] = abs(np.fft.fft(batch, axis=1)[:, :16] / period) ** 2
    return powers


def _local_phase(samples, center, rate, period):
    phases = range(0, period, max(1, period // 32))
    scores = []
    for phase in phases:
        power = tone_powers(samples, center, rate, period, phase)
        scores.append(np.mean(power.max(1) / np.maximum(power.sum(1), 1e-30)))
    return phases[int(np.argmax(scores))], max(scores) - min(scores)


def _has_carrier(winner, purity):
    for start in range(len(winner) - 5):
        stable = np.count_nonzero(winner[start:start + 6] == winner[start]) >= 5
        if stable and np.median(purity[start:start + 6]) > 0.65:
            return True
    return False


def burst_boundaries(samples, center, rate):
    """Return cuts in quiet gaps with carriers and a reliable phase on each side."""
    period = round(rate / 31.25)
    if len(samples) < 12 * rate:
        return []
    powers = tone_powers(samples, center, rate, period)
    energy = powers.sum(1)
    winner = powers.argmax(1)
    purity = powers.max(1) / np.maximum(energy, 1e-30)
    level = median_filter(energy, size=5)
    quiet = level < 0.16 * maximum_filter1d(level, size=95)
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
    boundaries = []
    for left, right in edges:
        if not 8 <= right - left <= 125 or left < 160 or right + 160 >= len(powers):
            continue
        tail = slice(left - 24, left)
        preamble = slice(right, right + 24)
        if not (_has_carrier(winner[tail], purity[tail])
                and _has_carrier(winner[preamble], purity[preamble])):
            continue
        before = samples[(left - 152) * period:(left - 24) * period]
        after = samples[(right + 24) * period:(right + 152) * period]
        old_phase, old_contrast = _local_phase(before, center, rate, period)
        new_phase, new_contrast = _local_phase(after, center, rate, period)
        shift = abs((old_phase - new_phase + period // 2) % period - period // 2)
        if min(old_contrast, new_contrast) > 0.12 and shift >= period / 8:
            boundaries.append(int((left + right) // 2 * period))
    return boundaries


def text_windows(recording, start, stop, core, context, center, mode):
    for core_start in range(start, stop, core):
        core_stop = min(core_start + core, stop)
        read_start = max(recording.requested_start, core_start - context)
        read_stop = min(recording.requested_stop, core_stop + context)
        samples = recording.read_complex64(read_start, read_stop)
        cuts = []
        if mode == "MFSK32" and center is not None:
            cuts = [read_start + cut for cut in burst_boundaries(samples, center, recording.sample_rate)]
        for left, right in zip([read_start, *cuts], [*cuts, read_stop]):
            owned_start, owned_stop = max(left, core_start), min(right, core_stop)
            if owned_start < owned_stop:
                yield (owned_start, owned_stop, left, right,
                       samples[left - read_start:right - read_start], len(samples))
