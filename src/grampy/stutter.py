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

def instantaneous_frequency(z, rate, center):
    """Zero-delay one-sideband filter followed by an FM discriminator."""
    size = max(9,round(rate*.006)//2*2+1)
    t = np.arange(size)-size//2
    taps = signal.firwin(size, min(760,rate*.4), fs=rate)*np.exp(2j*np.pi*center*t/rate)
    y = signal.oaconvolve(z, taps.astype('c8'), mode='same')
    return np.angle(y[1:]*y[:-1].conj())*(rate/(2*np.pi))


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
    note["reason"] = "flush_unavailable_or_inconclusive"
    if offset is not None and offset > max(.0025*rate,1.15*component) and match>.75:
        # The epoch is the first raster sample, after the protocol prologue.
        warnings = sorted(warnings,key=lambda w:w[1]-w[0],reverse=True)[:8]
        for a,b in sorted(warnings):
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
        if target < max(.0025*rate, .45*component) or not steps or abs(total-target)>max(2.2*component,.002*rate):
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
