"""Reject short, returning interior-edge excursions; never rewrite observed edges."""
import math


def unreliable_spans(t, upper, lower, states, config):
    from contour_metrology import modules, stretches, median_filter, line_fit
    _, np = modules()
    t, a, b = (np.asarray(v, dtype=float) for v in (t, upper, lower))
    valid = np.isfinite(a) & np.isfinite(b) & (b > a) & np.array([s == 'valid' for s in states],dtype=bool)
    rejected = np.zeros(len(t), dtype=bool)
    evidence = []
    for start, end in stretches(valid):
        if end-start < 15:
            continue
        width = float(np.median(b[start:end]-a[start:end]))
        window = min(51, max(15, int(width)*2+1))
        window += 1-window % 2
        radius = window//2
        for side, edge, sign in (('upper', a, 1), ('lower', b, -1)):
            y = edge[start:end]
            vx, vy, x0, y0 = line_fit(t[start:end], y)
            detrended = y-(t[start:end]-x0)*vy/max(abs(vx), 1e-9)
            windows = np.lib.stride_tricks.sliding_window_view(np.pad(detrended, (radius, radius), mode='edge'), window)
            baseline = np.percentile(windows, 20 if sign == 1 else 80, axis=1)
            delta = sign*(detrended-baseline)
            differences = np.diff(detrended)
            noise = 1.4826*float(np.median(abs(differences-np.median(differences))))
            threshold = max(config['spike_floor_px'], width*.15, config['mad_factor']*noise)
            suspicious = delta > threshold
            for left, right in stretches(suspicious):
                if left == 0 or right == len(y) or right-left > min(31, max(9, width*.5)):
                    continue
                local = detrended[left:right]
                # A supported plateau is real thickness variation, not an isolated bad branch.
                level = float(np.median(local))
                if len(local) >= 9 and float(np.mean(abs(local-level) <= max(1.5, width*.03))) >= .75:
                    continue
                jump = max(abs(detrended[left]-detrended[left-1]), abs(detrended[right]-detrended[right-1]))
                step = max(1e-6, float(np.median(np.diff(t[start:end]))))
                if math.atan(jump/step) < math.radians(config['corner_angle_deg']):
                    continue
                # Stop expanding once an observed stable face resumes; dense grain noise
                # must not erase a sound face merely because fixed guards overlap.
                lo=left;hi=right
                while lo>0 and left-lo<config['gap_guard_px']:
                    lo-=1
                    if delta[lo]<=threshold*.5:
                        lo+=1;break
                while hi<len(y) and hi-right<config['gap_guard_px']:
                    hi+=1
                    if delta[hi-1]<=threshold*.5:
                        hi-=1;break
                lo+=start;hi+=start
                rejected[lo:hi] = True
                evidence.append(dict(side=side, start=float(t[start+left]), end=float(t[start+right-1]),
                                     excluded_start=float(t[lo]), excluded_end=float(t[hi-1]),
                                     reason='short_returning_interior_edge', peak_px=float(delta[left:right].max())))
    return rejected, evidence
