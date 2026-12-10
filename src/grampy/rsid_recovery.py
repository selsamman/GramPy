"""Local confirmation of extended and mirrored amateur-radio mode IDs."""
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.signal import resample_poly

from .burst_timing import tone_powers
from .rsid import RSID_BAUD, RsidDetection, encode_rsid

RATE = 11025
SYMBOL = 1024
BIN_HZ = RATE / 2048


def measure_word(iq, start, center, orientation):
    block = iq[start:start + 15 * SYMBOL]
    if start < 0 or len(block) != 15 * SYMBOL:
        return None
    base = center - 7 * RSID_BAUD
    oscillator = np.exp((-2j * np.pi * base / RATE) * np.arange(SYMBOL))
    powers = abs(np.fft.fft(block.reshape(15, SYMBOL) * oscillator, axis=1)[:, :16]) ** 2
    if orientation == "reverse":
        powers = powers[:, ::-1]
    return powers / np.maximum(powers.sum(axis=1, keepdims=True), 1e-30)


def align_word(iq, start, center, orientation, code):
    expected = encode_rsid(code)
    best = None
    for shift in range(-SYMBOL, SYMBOL + 1, 128):
        for delta in (-BIN_HZ, -BIN_HZ / 2, 0, BIN_HZ / 2, BIN_HZ):
            hz = center + delta
            p = measure_word(iq, start + shift, hz, orientation)
            if p is None:
                continue
            score = np.log(np.maximum(p[np.arange(15), expected], 1e-12)).mean()
            if best is None or score > best[0]:
                best = score, start + shift, hz, p
    return best


def payload_scores(iq, center):
    """Count two-second windows supporting the faster of the two physical grids."""
    data = resample_poly(iq, 640, 441)
    support = []
    for start in range(0, len(data) - 31999, 32000):
        block = data[start:start + 32000]
        energies = []
        for period in (512, 256):
            grids = (tone_powers(block, center, 16000, period, phase)
                     for phase in range(0, period, period // 16))
            best = max(grids, key=lambda power: power.max(1).mean())
            energies.append(best.max(1).mean())
        # Tone order is immaterial to grid energy and diversity.
        fast_purity = best.max(1) / np.maximum(best.sum(1), 1e-30)
        advantage_db = 10 * np.log10(max(energies[1], 1e-30) / max(energies[0], 1e-30))
        diverse = len(np.unique(best.argmax(1))) >= 4
        support.append(diverse and np.median(fast_purity) > 0.30 and advantage_db > 4)
    return int(sum(support)), len(support)


def extended_candidate(iq, start, center, orientation):
    escape = align_word(iq, start, center, orientation, 6)
    if escape is None:
        return None
    _, onset, hz, powers = escape
    if np.count_nonzero(powers.argmax(1) != encode_rsid(6)) > 2:
        return None
    secondary = onset + 25 * SYMBOL
    p = measure_word(iq, secondary, hz, orientation)
    if p is None:
        return None
    tones = p.argmax(1)
    distance = int(np.count_nonzero(tones != encode_rsid(620)))
    # Within the unique-decoding radius of the RS(15,3) identifier,
    # conditioned on the escape's time, orientation and frequency.
    if distance > 6:
        return None
    after = secondary + 15 * SYMBOL
    payload = iq[after:after + 14 * RATE]
    if len(payload) < 6 * RATE:
        return None
    votes, total = payload_scores(payload, hz)
    if votes < 3 or votes <= total / 2:
        return None
    return secondary, hz, tones, distance, {"mfsk64_payload_windows": votes,
                                             "payload_windows": total}


def lower_words(iq, base_bins, threshold_db):
    # Work on batches to bound FFT and tone-bin storage on a Pi.
    hop = 512
    rows = sliding_window_view(iq, SYMBOL)[::hop]
    words = [(code, np.array(encode_rsid(code))) for code in (147, 6, 620)]
    matches = []
    for lo in range(0, len(rows) - 28, 96):
        batch = rows[lo:lo + 96 + 28]
        power = abs(np.fft.fft(batch, n=2048, axis=1)) ** 2
        bank = power[:, -(base_bins[:, None] + 2 * np.arange(16))]
        winners = bank.argmax(2).astype(np.uint8)
        ratios = bank.max(2) / np.maximum(np.median(bank, axis=2), 1e-18)
        histories = sliding_window_view(winners, 29, axis=0)[:, :, ::2]
        for code, word in words:
            for orient, ref in (("normal", word), ("reverse", 15 - word)):
                # A strict 15-tone match with <=2 errors matches at least
                # one of the first three tones. Prune before a full comparison.
                seed = np.any(histories[:, :, :3] == ref[:3], axis=2)
                t, b = np.nonzero(seed)
                dist = np.count_nonzero(histories[t, b] != ref, axis=1)
                for i in np.flatnonzero(dist <= 2):
                    ti, bi = t[i], b[i]
                    db = 10 * np.log10(max(1e-18, ratios[ti:ti+29:2, bi].mean()))
                    if db >= threshold_db:
                        tones = histories[ti, bi].astype(int)
                        matches.append(((lo+ti)*hop, (base_bins[bi]+14)*BIN_HZ,
                                        orient, code, int(dist[i]), db,
                                        tones if orient=="normal" else 15-tones))
    return matches


def supplements(iq, base_bins, threshold, escapes, originals, origin, rate, own_lo, own_hi):
    proposals = []
    def add(start, hz, orientation, code, tones, distance, db, evidence):
        sample = origin + round(start * rate / RATE)
        if not own_lo <= sample < own_hi:
            return
        if any(abs(item.sample_start - sample) < 1.5 * rate for item in originals):
            return
        det = RsidDetection(sample_start=sample, sample_count=round(15*SYMBOL*rate/RATE),
                            mode="MFSK32" if code==147 else "MFSK64", center_hz=float(hz),
                            confidence_db=float(db), uncertainty_hz=BIN_HZ/2,
                            tones=tones.tolist(), orientation=orientation, rsid_code=code,
                            rsid_code_distance=distance, recovery_evidence=evidence)
        proposals.append(det)

    for start, hz, orient, db in escapes:
        predicted = origin + round((start + 25*SYMBOL) * rate / RATE)
        if any(abs(d.sample_start - predicted) < 1.5*rate for d in originals):
            continue
        validated = extended_candidate(iq, start, hz, orient)
        if validated is not None:
            pos, center, tones, dist, evidence = validated
            add(pos, center, orient, 620, tones, dist, db,
                dict(method="escape_aligned_payload_confirmation", **evidence))

    words = lower_words(iq, base_bins, threshold)
    for start, lower, orient, code, dist, db, tones in sorted(words, key=lambda w: (w[4], -w[5])):
        if code == 6:
            continue
        if code == 620 and not any(c == 6 and o == orient and abs(f-lower) <= 2*BIN_HZ
                and abs(start-s-25*SYMBOL) <= SYMBOL for s,f,o,c,*_ in words):
            continue
        at = origin + round(start*rate/RATE)
        if not own_lo <= at < own_hi or any(abs(d.sample_start-at)<1.5*rate for d in originals+proposals):
            continue
        # Locate the matching primary-side tones: the two received sidebands
        # can be offset from zero by the AM carrier tuning error.
        window = iq[start:start+15*SYMBOL]
        spectrum = abs(np.fft.fft(window.reshape(15,SYMBOL),n=2048,axis=1))**2
        expected = np.array(encode_rsid(code))
        physical = expected if orient=="normal" else 15-expected
        banks = spectrum[:,base_bins[:,None]+2*np.arange(16)]
        obs = banks.argmax(2)
        distances = np.count_nonzero(obs != physical[:,None],axis=0)
        idx = int(np.argmin(distances))
        if distances[idx] > 6:
            continue
        upper = (base_bins[idx]+14)*BIN_HZ
        add(start, upper, orient, code, tones, dist, db,
            dict(method="lower_sideband_rsid", lower_center_hz=float(-lower),
                 upper_code_distance=int(distances[idx])))
    return proposals
