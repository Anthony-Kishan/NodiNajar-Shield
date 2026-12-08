"""
Embankment Guard, engine B: millimetres of settlement from NISAR radar interferometry.

An embankment that is about to slide or breach often sinks first. NISAR's L-band
interferograms (GUNW products) measure ground movement along the radar line of
sight to millimetres, and L-band keeps coherence over vegetated, earthen embankments
better than C-band.

This module turns a stack of unwrapped interferograms into a displacement time
series per pixel with the Small BAseline Subset (SBAS) least-squares inversion
(Berardino et al., 2002), then scores each embankment section against its
neighbours. Reading GUNW files and the download are in tools/fetch_gunw.py; this
module is pure numpy and tested on synthetic stacks (tests/test_embankment.py).

Steps
  1. phase_to_mm      unwrapped phase (radians) -> line-of-sight metres -> mm
  2. sbas             invert N interferograms (pairs of dates) for the displacement
                      at every date, minimum-norm velocity regularisation so
                      disconnected subsets do not break the solve
  3. mask             drop pixels with mean coherence below MIN_COHERENCE
  4. velocity         linear rate (mm/yr) per pixel
  5. section_anomaly  per embankment section: median rate inside the section vs the
                      median of the sections around it; red when it sinks at least
                      RATIO x faster and by more than MIN_MM_YR
"""
from __future__ import annotations

import numpy as np

NISAR_L_WAVELENGTH_M = 0.2384   # NISAR L-band, 1.257 GHz
MIN_COHERENCE = 0.35
RATIO = 2.0
MIN_MM_YR = 10.0


def phase_to_mm(phase_rad: np.ndarray, wavelength_m: float = NISAR_L_WAVELENGTH_M) -> np.ndarray:
    """Line-of-sight displacement in mm; positive = toward the satellite (uplift for a vertical motion)."""
    return -phase_rad * wavelength_m / (4 * np.pi) * 1000.0


def design_matrix(pairs: list[tuple[int, int]], t_days: np.ndarray) -> np.ndarray:
    """SBAS design matrix in velocity form: each interferogram = sum of velocity x time over its interval."""
    n_int = len(t_days) - 1
    dt = np.diff(t_days)
    a = np.zeros((len(pairs), n_int))
    for r, (i, j) in enumerate(pairs):
        if not i < j:
            raise ValueError("pairs must be (earlier, later) date indices")
        a[r, i:j] = dt[i:j]
    return a


def sbas(ifg_mm: np.ndarray, pairs: list[tuple[int, int]], t_days: np.ndarray) -> np.ndarray:
    """
    ifg_mm: (n_ifg, ...) displacement per interferogram (mm).
    Returns displacement at every date, (n_dates, ...), first date = 0. Minimum-norm
    least squares (SVD) on velocities, as in Berardino et al. (2002).
    """
    a = design_matrix(pairs, np.asarray(t_days, float))
    shape = ifg_mm.shape[1:]
    d = ifg_mm.reshape(len(pairs), -1)
    v = np.linalg.pinv(a) @ d
    disp = np.vstack([np.zeros((1, d.shape[1])), np.cumsum(v * np.diff(t_days)[:, None], axis=0)])
    return disp.reshape((len(t_days),) + shape)


def mask_low_coherence(disp: np.ndarray, coherence: np.ndarray, min_coh: float = MIN_COHERENCE) -> np.ndarray:
    """NaN where the mean coherence of the stack is below min_coh."""
    m = coherence.mean(axis=0) < min_coh
    out = disp.astype(float).copy()
    out[:, m] = np.nan
    return out


def velocity_mm_yr(disp: np.ndarray, t_days: np.ndarray) -> np.ndarray:
    """Least-squares linear rate per pixel (mm/yr), NaN-safe."""
    t = np.asarray(t_days, float) / 365.25
    d = disp.reshape(len(t), -1)
    ok = np.isfinite(d).all(axis=0)
    v = np.full(d.shape[1], np.nan)
    if ok.any():
        tc = t - t.mean()
        v[ok] = (tc @ (d[:, ok] - d[:, ok].mean(axis=0))) / (tc @ tc)
    return v.reshape(disp.shape[1:])


def section_anomaly(rates: list[float | None], window: int = 4, ratio: float = RATIO,
                    min_mm_yr: float = MIN_MM_YR) -> list[dict]:
    """
    rates: median rate per section along one embankment (mm/yr, negative = sinking / away).
    A section is red when it moves away at least `ratio` times faster than the median of the
    `window` sections either side and by more than min_mm_yr; amber when faster than its
    neighbours and by more than min_mm_yr / 2.
    """
    out = []
    for i, r in enumerate(rates):
        nb = [x for j, x in enumerate(rates[max(0, i - window): i + window + 1], start=max(0, i - window))
              if j != i and x is not None]
        if r is None or not nb:
            out.append({"i": i, "rate": r, "neighbours": None, "status": "unknown"})
            continue
        med = float(np.median(nb))
        sink, nsink = -r, -med
        if sink >= min_mm_yr and sink >= ratio * max(nsink, 0.0) and sink - nsink >= min_mm_yr:
            st = "red"
        elif sink >= min_mm_yr / 2 and sink > nsink:
            st = "amber"
        else:
            st = "green"
        out.append({"i": i, "rate": round(r, 1), "neighbours": round(med, 1), "status": st})
    return out
