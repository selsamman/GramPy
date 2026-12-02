"""Single-capture timing evidence for the alternative decoder."""
from dataclasses import dataclass, field
import time

import numpy as np
from scipy import ndimage, signal

from .wire import StatefulPictureFlushEncoder

PICTURE_STEP_SEARCH_SECONDS = 0.025
PICTURE_WARNING_SLACK_SECONDS = 0.012


class EnergyMonitor:
    """Two sideband projections in 1 ms bins, with bounded overlap between calls."""

    def __init__(self, rate, origin=0, center=1500):
        self.rate = rate
        self.hop = max(4, round(rate * .001))
        t = np.arange(self.hop) / rate
        weight = np.hanning(self.hop + 2)[1:-1]
        wave = np.exp(-2j * np.pi * abs(center) * t)
        # Reject constant carrier even for bins containing a fractional cycle.
        self.kernel = (weight * (wave - np.average(wave, weights=weight))).astype('c8')
        self.remainder = np.empty(0, 'c8')
        self.history = np.empty((0, 2))
        self.origin = origin
        self.open = None
        self.warnings = []
        self.total = 0

    def push(self, samples):
        if len(self.remainder):
            take = min(self.hop - len(self.remainder), len(samples))
            self.remainder = np.concatenate((self.remainder, samples[:take]))
            samples = samples[take:]
            if len(self.remainder) == self.hop:
                self._bins(self.remainder.reshape(1, -1))
                self.remainder = np.empty(0, 'c8')
        count = len(samples) // self.hop
        if count:
            self._bins(samples[:count*self.hop].reshape(count, self.hop))
        if len(samples) > count*self.hop:
            self.remainder = samples[count*self.hop:].copy()

    def _bins(self, rows):
        upper = np.einsum('ij,j->i', rows, self.kernel)
        lower = np.einsum('ij,j->i', rows, self.kernel.conj())
        power = np.abs(upper)**2 + np.abs(lower)**2
        carrier = np.abs(rows.sum(axis=1))**2
        features = np.nan_to_num(np.column_stack((power, carrier)), nan=0., posinf=0.)
        bins = np.vstack((self.history, features))
        guard = 32
        if len(bins) > 2*guard:
            bg = ndimage.uniform_filter1d(bins, size=16, axis=0)
            p, c = bins[guard:-guard].T
            left, right = bg[guard-20:-guard-20], bg[guard+20:-guard+20]
            ref, cref = np.minimum(left, right).T
            depth = p / np.maximum(ref, 1e-28)
            quiet = ((depth < .34) & (ref > 1e-25)
                     & ((cref < 2*ref) | (c > .32*np.maximum(left[:,1], right[:,1]))))
            edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
            base = self.origin + guard*self.hop
            for i, j in edges:
                a, b = base + int(i)*self.hop, base + int(j)*self.hop
                mass = float(np.sum(-np.log(np.maximum(depth[i:j], 1e-12))))
                if self.open and a - self.open[1] <= 2*self.hop:
                    self.open[1] = b
                    self.open[2] += mass
                else:
                    self.finish_interval()
                    self.open = [a,b,mass]
            scanned = base + len(quiet)*self.hop
            if self.open and scanned - self.open[1] > 2*self.hop:
                self.finish_interval()
        drop = max(0, len(bins)-2*guard)
        self.origin += drop*self.hop
        self.history = bins[drop:].copy()

    def finish_interval(self):
        if self.open:
            a,b,mass = self.open
            if 4*self.hop <= b-a <= 50*self.hop and mass >= 6:
                self.total += 1
                # Keep at most four strongest warnings per ten seconds.
                bucket = int(a // (10*self.rate))
                entries = self.warnings
                start = len(entries)
                while start and entries[start-1][0] == bucket:
                    start -= 1
                entries.append((bucket,a,b,mass))
                if len(entries)-start > 4:
                    del entries[min(range(start,len(entries)),key=lambda k:entries[k][3])]
            self.open = None


@dataclass
class Recovery:
    warnings: list
    total: int
    evidence: list = field(default_factory=list)
    extra_samples: int = 0
    extra_reads: int = 0
    seconds: float = 0.

    def within(self, a, b):
        return [(i,j) for _,i,j,_ in self.warnings if a <= i and j <= b]

    def read(self, reader, a, b, disk):
        if disk:
            self.extra_reads += 1
            self.extra_samples += b-a
        return reader(a,b)

    def report(self):
        return dict(warning_count=self.total, retained_warnings=[list(w[1:3]) for w in self.warnings],
                    checks=self.evidence, confirmation_seconds=self.seconds,
                    extra_iq_read_calls=self.extra_reads, extra_iq_read_samples=self.extra_samples,
                    decoder_retries=0)

def _sideband_signal(z, rate, center):
    size = max(9,round(rate*.006)//2*2+1)
    t = np.arange(size)-size//2
    taps = signal.firwin(size, min(760,rate*.4), fs=rate)*np.exp(2j*np.pi*center*t/rate)
    return signal.oaconvolve(z, taps.astype('c8'), mode='same')


def _discriminate(y, rate):
    return np.angle(y[1:]*y[:-1].conj())*(rate/(2*np.pi))


def instantaneous_frequency(z, rate, center):
    """Zero-delay one-sideband filter followed by an FM discriminator."""
    return _discriminate(_sideband_signal(z, rate, center), rate)


def flush_offset(reader, end, stop, start, rate, center, mode, reverse):
    tones = np.array(StatefulPictureFlushEncoder().predict_flush(mode),float)
    spacing = 62.5 if mode=='MFSK64' else 31.25
    symbol = round(rate/spacing)
    # Match known tone changes, including the neutral-state interleaver tail.
    template = np.repeat((tones[:48]-7.5)*spacing, symbol)
    radius = round(.12*rate)
    if end-radius < start or end+len(template)+radius+2 > stop:
        return None, 0.
    f = instantaneous_frequency(reader(end-radius,end+len(template)+radius+2),rate,center)-center
    if reverse:
        f = -f
    f = np.clip(f,-9*spacing,9*spacing)
    template -= template.mean()
    score = signal.correlate(f,template,mode="valid",method="fft")
    energy = np.r_[0.,np.cumsum(f.astype(float)**2)]
    sums = np.r_[0.,np.cumsum(f,dtype=float)]
    variance = energy[len(template):]-energy[:-len(template)]-(sums[len(template):]-sums[:-len(template)])**2/len(template)
    scores = score / np.maximum(np.linalg.norm(template)*np.sqrt(np.maximum(0,variance)),1e-10)
    i = int(np.argmax(scores))
    return i-radius,float(scores[i])


def row_delay(reader, midpoint, row_samples, rate, center, component, start, stop):
    """Match two halves of the straddling row against neighbouring scanlines."""
    row = round(row_samples)
    radius = round(PICTURE_STEP_SEARCH_SECONDS * rate)
    guard = round(.05*rate)
    a,b = midpoint-row-radius-guard, midpoint+row+radius+guard
    if a<start or b>stop or row<6*radius:
        return 0, {}
    f = instantaneous_frequency(reader(a,b),rate,center)
    # Row-to-row differences in brightness cancel in horizontal edge profiles.
    smooth = ndimage.gaussian_filter1d(f,max(1,component*.8))
    edge = np.gradient(smooth)
    half = row//2-guard
    if half < radius:
        return 0, {}
    m = midpoint-a
    lags, strengths, gains = [],[],[]
    for x0 in (m-row+guard,m-row//2):
        x = edge[x0:x0+half]
        y0 = x0+row-radius
        y = edge[y0:y0+half+2*radius]
        corr = signal.correlate(y,x,mode='valid',method='fft')
        ss = np.r_[0.,np.cumsum(y.astype(float)**2)]
        corr /= np.maximum(1e-12,np.linalg.norm(x)*np.sqrt(np.maximum(0,ss[half:]-ss[:-half])))
        k = int(np.argmax(corr))
        lags.append(k-radius)
        strengths.append(float(corr[k]))
        gains.append(float(corr[k]-corr[radius]))
    evidence = dict(row_lags=lags,row_correlations=strengths,row_gains=gains)
    if min(strengths)>.35 and abs(lags[0]-lags[1])<component:
        return round(np.mean(lags)),evidence
    if max(strengths)>.55 and max(gains)>.25:
        return lags[int(np.argmax(strengths))],evidence
    if min(strengths)<.19 or min(gains)<.09 or abs(lags[0]-lags[1])>max(2*component,.0035*rate):
        return 0,evidence
    return round(np.average(lags,weights=np.square(strengths))),evidence


def seam_phase(reader, midpoint, epoch, width, component, rate, center, bounds):
    """Locate the persistent color-plane edge before and after the warning."""
    stride = width*component
    radius = round(.028*rate)
    first = int((midpoint-epoch)/stride)
    phases=[]
    contrasts=[]
    for lo,hi in ((first-15,first),(first+2,first+17)):
        centers = [round(epoch+i*stride) for i in range(lo,hi) if i>0
                   and bounds[0]+radius<epoch+i*stride<bounds[1]-radius]
        if len(centers)<6:
            return None
        a,b=centers[0]-radius,centers[-1]+radius+1
        f=instantaneous_frequency(reader(a,b),rate,center)
        smooth=ndimage.gaussian_filter1d(f,max(1,.65*component))
        edge=np.abs(np.gradient(smooth))
        composite=np.median([edge[c-a-radius:c-a+radius] for c in centers],axis=0)
        med=np.median(composite)
        j=int(np.argmax(composite))
        phases.append(j-radius)
        contrasts.append(float(composite[j]/max(med,1e-10)))
    return phases,contrasts


def sustained_dip_depth(reader, warning, monitor, bounds):
    """The lowest five-bin median of relative modem-band power within the dip."""
    start, stop = warning
    hop = monitor.hop
    context = 36 * hop
    first, last = start - context, stop + context
    if first < bounds[0] or last > bounds[1]:
        return float("inf")
    samples = reader(first, last).reshape(-1, hop)
    positive = np.einsum("ij,j->i", samples, monitor.kernel)
    negative = np.einsum("ij,j->i", samples, monitor.kernel.conj())
    power = np.abs(positive)**2 + np.abs(negative)**2
    neighborhood = ndimage.uniform_filter1d(power, size=16)
    inside = np.arange(36, len(power) - 36)
    reference = np.minimum(neighborhood[inside - 20], neighborhood[inside + 20])
    ratio = power[inside] / np.maximum(reference, 1e-28)
    windows = np.lib.stride_tricks.sliding_window_view(ratio, min(5, len(ratio)))
    return float(np.min(np.median(windows, axis=1)))


def partial_row_step(reader, warning, row_samples, component, rate, center, bounds, local_lag, offset):
    """Corroborate an under-budget row shift over several rows on both sidebands."""
    start, stop = warning
    midpoint = (start + stop) // 2
    row = round(row_samples)
    radius = round(PICTURE_STEP_SEARCH_SECONDS * rate)
    guard = max(round(.035 * rate), stop - midpoint + radius)
    length = row - 2 * guard
    pairs = [(midpoint - (before + 1) * row + guard, midpoint + after * row + guard)
             for before, after in ((0, 0), (1, 0), (0, 1), (1, 1), (2, 0), (0, 2))]
    lo = min(x for x, _ in pairs) - radius
    hi = max(y for _, y in pairs) + length + radius + 2
    if length <= 2 * radius or lo < bounds[0] or hi > bounds[1]:
        return None
    iq = reader(lo, hi)
    sidebands = [_sideband_signal(z, rate, center) for z in (iq, iq.conj())]
    powers = [float(np.median(np.abs(z)**2)) for z in sidebands]
    if min(powers) <= max(1e-28, .01 * max(powers)):
        return None

    lags, peaks, gains = [], [], []
    for sideband in sidebands:
        frequency = _discriminate(sideband, rate)
        edge = np.gradient(ndimage.gaussian_filter1d(frequency, max(1., .65 * component)))
        profiles = []
        for x, y in pairs:
            template = edge[x - lo:x - lo + length]
            search = edge[y - lo - radius:y - lo + length + radius]
            corr = signal.correlate(search, template, mode="valid", method="fft")
            power = np.r_[0., np.cumsum(search.astype(float)**2)]
            norm = np.linalg.norm(template) * np.sqrt(np.maximum(0., power[length:] - power[:-length]))
            profiles.append(corr / np.maximum(1e-10, norm))
        joint = np.median(profiles, axis=0)
        best = int(np.argmax(joint))
        lags.append(best - radius)
        peaks.append(float(joint[best]))
        gains.append(float(joint[best] - joint[radius]))

    lag = round(np.mean(lags))
    limit = min(radius, stop - start + PICTURE_WARNING_SLACK_SECONDS * rate)
    if not (max(.0015 * rate, .45 * component) < min(lags)
            and max(lags) < min(limit, offset)
            and abs(lags[0] - lags[1]) <= .65 * component
            and abs(lag - local_lag) <= component
            and min(peaks) >= .28 and min(gains) >= .09):
        return None
    return lag, dict(sideband_lags=lags, sideband_correlations=peaks, sideband_gains=gains)


def color_plane_step(reader, warning, epoch, width, count, component, rate, center, delay, bounds):
    """Test a single proposed gap against repeated boundaries of each color plane."""
    start, stop = warning
    stride = width * component
    row_length = 3 * stride
    height = count // (3 * width)
    tolerance = max(3, round(1.25 * component))
    if delay <= 2 * tolerance:
        return None
    radius = delay + 2 * tolerance
    # A boundary must be clear of the warning even on the shifted clock.
    row = int((start - epoch) / row_length)
    planes = []
    for plane in range(3):
        centers = [
            round(epoch + index * row_length + plane * stride)
            for index in range(max(1, row - 6), min(height, row + 7))
        ]
        before = [x for x in centers if x + delay + tolerance < start][-5:]
        after = [x for x in centers if x - tolerance > stop][:5]
        if len(before) == len(after) == 5:
            planes.append((plane, before, after))
    if not planes:
        return None
    lo = min(before[0] for _, before, _ in planes) - radius
    hi = max(after[-1] for _, _, after in planes) + radius + 2
    if lo < bounds[0] or hi > bounds[1]:
        return None
    iq = reader(lo, hi)
    sidebands = tuple(_sideband_signal(z, rate, center) for z in (iq, iq.conj()))
    powers = [float(np.median(np.abs(z)**2)) for z in sidebands]
    if min(powers) <= max(1e-28, .01 * max(powers)):
        return None
    edges = tuple(
        np.abs(np.gradient(ndimage.gaussian_filter1d(
            _discriminate(sideband, rate), max(1, .65 * component)
        )))
        for sideband in sidebands
    )

    def phase_vote(x):
        votes = []
        phases = []
        for edge in edges:
            i = x - lo
            floor = max(float(np.median(edge[i - radius:i + radius + 1])), 1e-10)
            peaks = []
            for expected in (0, delay):
                a = i + expected - tolerance
                band = edge[a:a + 2 * tolerance + 1]
                peak = int(np.argmax(band))
                peaks.append((float(band[peak]) / floor, a + peak - i))
            winner = int(peaks[1][0] > peaks[0][0])
            strong = peaks[winner][0] >= max(4.0, 1.7 * peaks[1 - winner][0])
            votes.append(winner if strong else None)
            phases.append(peaks[winner][1])
        return (votes[0], phases) if votes[0] is not None and votes[0] == votes[1] else (None, [])

    for plane, before, after in planes:
        left = [phase_vote(x) for x in before]
        right = [phase_vote(x) for x in after]
        old = [phases for vote, phases in left if vote == 0]
        shifted = [phases for vote, phases in right if vote == 1]
        if len(old) < 3 or len(shifted) < 3:
            continue
        if 1 in [vote for vote, _ in left] or 0 in [vote for vote, _ in right]:
            continue
        if not any(vote == 0 for vote, _ in left[-2:]) or not any(vote == 1 for vote, _ in right[:2]):
            continue
        jumps = np.median(shifted, axis=0) - np.median(old, axis=0)
        agreement = max(.9 * component, .12 * delay)
        if np.all(np.abs(jumps - delay) <= agreement):
            return dict(plane=plane, old_rows=len(old), shifted_rows=len(shifted),
                        sideband_delays=list(map(float, jumps)))
    return None


def picture_steps(recovery,reader,bounds,epoch,count,width,color,component,rate,center,mode,reverse,disk):
    end = round(epoch+count*component)
    warnings = recovery.within(epoch,end)
    if not warnings:
        return ()
    t = time.perf_counter()
    read = lambda a,b: recovery.read(reader,a,b,disk)
    offset,match = flush_offset(read,end,bounds[1],bounds[0],rate,center,mode,reverse)
    note = dict(source="picture_flush_and_rows",epoch=epoch,flush_offset=offset,flush_match=match,
                investigated=[],skipped=0)
    recovery.evidence.append(note)
    steps = []
    partial = None
    note["reason"] = "flush_unavailable_or_inconclusive"
    if offset is not None and offset > max(.0025*rate,1.15*component) and match>.75:
        # The epoch is the first raster sample, after the protocol prologue.
        longest = sorted(warnings, key=lambda w: w[1] - w[0], reverse=True)
        for a,b in sorted(longest[:8]):
            lag,evidence = row_delay(read,(a+b)//2,width*(3 if color else 1)*component,
                                     rate,center,component,*bounds)
            if color and not lag:
                seam = seam_phase(read,(a+b)//2,epoch,width,component,rate,center,
                                  (max(bounds[0],round(epoch)),min(bounds[1],end)))
                if seam:
                    phases,contrasts = seam
                    evidence.update(seam_phases=phases,seam_contrasts=contrasts)
                    jump=phases[1]-phases[0]
                    agrees = [x for x,strength,gain in zip(evidence.get('row_lags',[]),evidence.get('row_correlations',[]),evidence.get('row_gains',[]))
                              if abs(x-jump)<1.8*component and strength>.18 and gain>.10]
                    if min(contrasts)>2.0 and agrees:
                        lag=round(np.median([jump,*agrees]))
            # The energy threshold can mark a shorter interval than the timing
            # step. Still require agreement with the measured flush below.
            limit = min(PICTURE_STEP_SEARCH_SECONDS * rate,
                        b - a + PICTURE_WARNING_SLACK_SECONDS * rate)
            note['investigated'].append(dict(start=a,stop=b,local_delay=lag,
                                             local_delay_limit_samples=limit,**evidence))
            if max(.0015 * rate, .45 * component) < lag < limit:
                steps.append((a,b,lag))
        note["reason"] = "no_consistent_local_step" if not steps else "local_steps_disagree_with_flush"
        total=sum(s[2] for s in steps)
        target = offset
        tolerance = max(2.2 * component, .002 * rate)
        if target < max(.0025*rate, .45*component) or not steps or abs(total-target)>tolerance:
            if color and len(steps) == 1 and total < target - tolerance:
                partial = steps[0]
            steps=[]
        elif abs(total-target)<1.3*component:
            # Local row fits apportion the jumps. Constrain their sum by the
            # independent flush, distributing its small residual by duration.
            previous=0
            cumulative=0
            refined=[]
            for a,b,lag in steps:
                cumulative+=lag
                fitted=round(cumulative*target/total)
                refined.append((a,b,fitted-previous))
                previous=fitted
            steps=refined
    if steps:
        note["reason"] = "local_raster_shift_confirmed_by_flush"
    elif color and note["reason"] == "no_consistent_local_step":
        # Keep the original confirmation path first. Use the full delay only
        # if one bounded warning brackets a lasting transition in one plane.
        monitor = EnergyMonitor(rate, center=center)
        extra = sorted(longest[6:], key=lambda warning: sustained_dip_depth(read, warning, monitor, bounds))[:2]
        tested = longest[:6] + extra
        supported = []
        note["plane_checks"] = []
        for a,b in tested:
            if offset >= min(PICTURE_STEP_SEARCH_SECONDS * rate, b - a + PICTURE_WARNING_SLACK_SECONDS * rate):
                continue
            evidence = color_plane_step(read, (a,b), epoch, width, count, component, rate, center,
                                        offset, (max(bounds[0], round(epoch)), min(bounds[1], end)))
            note["plane_checks"].append(dict(start=a, stop=b, evidence=evidence))
            if evidence is not None:
                supported.append((a,b,offset))
        if len(supported) == 1:
            steps = supported
            note["reason"] = "color_plane_step_confirmed_by_flush"
        elif supported:
            note["reason"] = "ambiguous_color_plane_steps"
    elif partial is not None:
        # Only corroborate the single existing local fit. The flush bounds
        # the correction, and the unexplained remainder is left in the IQ.
        a, b, local_lag = partial
        fit = partial_row_step(read, (a, b), 3 * width * component, component, rate, center,
                               (max(bounds[0], round(epoch)), min(bounds[1], end)),
                               local_lag, offset)
        if fit is not None:
            lag, evidence = fit
            steps = [(a, b, lag)]
            note["partial_confirmation"] = dict(unexplained_flush_samples=offset - lag, **evidence)
            note["reason"] = "partial_raster_shift_confirmed_by_both_sidebands"
    note['steps'] = steps
    note['skipped'] = sum(s[2] for s in steps)
    recovery.seconds += time.perf_counter()-t
    return tuple(steps)


def index_steps(epoch, period, steps):
    """Assign each step once to the first logical slot beyond the damaged edge."""
    total = 0
    indexed = []
    for a,b,lag in steps:
        if a < epoch:
            continue
        index = max(0,int(np.ceil(((a+b-lag)/2-epoch-total)/period)))
        indexed.append((index,lag))
        total += lag
    return tuple(indexed)
