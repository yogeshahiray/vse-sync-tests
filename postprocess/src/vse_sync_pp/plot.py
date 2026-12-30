### SPDX-License-Identifier: GPL-2.0-or-later

"""Plot data parsed from log messages from a single source."""

from argparse import ArgumentParser
from bisect import bisect_left

import numpy as np
import matplotlib.pyplot as plt
from collections import namedtuple

from .common import open_input

from .parsers import PARSERS


Axis = namedtuple("Axis", ["desc", "attr", "scale", "scale_kwargs"], defaults=[None, None, None, None])

TIMESERIES = Axis("Time (s)", "timestamp")


class Plotter():
    """Rudimentary plotter of data values against timestamp"""
    def __init__(self, x, y):
        self._x = x
        self._y = y
        self._x_data = []
        self._y_data = []

    @staticmethod
    def _extract_attr(axis, data):
        return getattr(data, axis.attr)

    def _set_yscale(self, ax):
        if self._y.scale is not None:
            ax.set_yscale(self._y.scale, **(self._y.scale_kwargs or {}))
        elif any((abs(v) > 10 for v in self._y_data)):
            ax.set_yscale("symlog", linthresh=10)

    def append(self, data):
        """Append x and y data points extracted from `data`"""
        self._x_data.append(self._extract_attr(self._x, data))
        self._y_data.append(self._extract_attr(self._y, data))

    def _plot_scatter(self, ax):
        ax.axhline(0, color='black')
        self._set_yscale(ax)
        if self._x.scale is not None:
            ax.set_xscale(self._x.scale, **(self._x.scale_kwargs or {}))
        ax.plot(self._x_data, self._y_data, '.')
        ax.grid()
        ax.set_title(f'{self._x.desc} vs {self._y.desc}')

    def _plot_hist(self, ax):
        counts, bins = np.histogram(
            np.array(self._y_data, dtype=float),
            bins='scott'
        )
        ax.hist(bins[:-1], bins, weights=counts)
        self._set_yscale(ax)
        if self._x.scale is not None:
            ax.set_xscale(self._x.scale, **(self._x.scale_kwargs or {}))
        ax.set_title(f'Histogram of {self._y.desc}')

    def plot(self, filename):
        """Plot data to `filename`"""
        fig, (ax1, ax2) = plt.subplots(2, constrained_layout=True)
        fig.set_size_inches(10, 8)
        self._plot_scatter(ax1)
        self._plot_hist(ax2)
        ax3 = ax2.twinx()
        ax3.set_ylabel('CDF')
        ax3.ecdf(np.array(self._y_data, dtype=float), color="black", linewidth=2)
        plt.savefig(filename)
        return fig, (ax1, ax2, ax3)

    def plot_scatter(self, filename):
        fig, ax = plt.subplots(1, constrained_layout=True)
        fig.set_size_inches(10, 4)
        self._plot_scatter(ax)
        plt.savefig(filename)
        return fig, ax

    def plot_histogram(self, filename):
        fig, ax = plt.subplots(1, constrained_layout=True)
        fig.set_size_inches(10, 4)
        self._plot_hist(ax)
        plt.savefig(filename)
        return fig, ax


def plot_holdover_time_error(filename, offsets, classes, fault_timestamp, title, budget=None):
    """Plot an externally-measured holdover time-error line chart to `filename`.

    This renders the chart the T-BC holdover tests report: the jumphost's
    free-running `ptp4l` monitor's measured time error (ns) over time
    (seconds relative to the upstream-PTP-loss event), with every
    clockClass change observed in the downstream Announce dump marked and
    annotated - so the real offset at which, and the time after the fault
    at which, each announced clockClass change happened is visible at a
    glance.

    `offsets` is a sequence of (timestamp, time-error) pairs, `classes` a
    sequence of (timestamp, clockClass) pairs (both on the same absolute
    timeline), `fault_timestamp` the absolute timestamp of the
    upstream-PTP-loss event, and `budget` optionally a max |time error| to
    draw target lines at.
    """
    fault = float(fault_timestamp)
    sorted_offsets = sorted((float(ts), float(te)) for (ts, te) in offsets)
    offset_timestamps = [ts for (ts, _) in sorted_offsets]

    def nearest_offset(timestamp):
        """Return the measured time error nearest `timestamp`, or None"""
        if not offset_timestamps:
            return None
        idx = bisect_left(offset_timestamps, timestamp)
        candidates = [c for c in (idx - 1, idx) if 0 <= c < len(offset_timestamps)]
        best = min(candidates, key=lambda c: abs(offset_timestamps[c] - timestamp))
        return sorted_offsets[best][1]

    fig, ax = plt.subplots(1, constrained_layout=True)
    fig.set_size_inches(12, 6)

    xs = [ts - fault for (ts, _) in sorted_offsets]
    ys = [te for (_, te) in sorted_offsets]
    if xs:
        ax.plot(xs, ys, '.', markersize=1, label='externally-measured time error (ns)')
    ax.axvline(0, color='red', linestyle='--', label='upstream PTP loss')

    if budget is not None:
        budget = float(budget)
        ax.axhline(+budget, color='black', linestyle=':', label='holdover budget')
        ax.axhline(-budget, color='black', linestyle=':')

    # Mark and annotate every clockClass change at/after the fault, at the
    # measured offset nearest to it. A transition between two Announce
    # samples is attributed to the first sample carrying the new class.
    previous_class = None
    for (ts, clock_class) in classes:
        ts = float(ts)
        if ts < fault:
            previous_class = clock_class
            continue
        if clock_class != previous_class:
            x = ts - fault
            y = nearest_offset(ts)
            ax.axvline(x, color='gray', linestyle=':')
            if y is not None:
                ax.plot([x], [y], 'o', color='purple', markersize=5,
                        label='announced clockClass change')
                ax.annotate(
                    f'class {clock_class}\n{y:.0f} ns',
                    (x, y), textcoords='offset points', xytext=(5, 5),
                    fontsize=8,
                )
        previous_class = clock_class

    ax.set_xlabel('time since upstream PTP loss (s)')
    ax.set_ylabel('time error (ns)')
    ax.set_title(title)
    ax.grid(True)
    # Suppress duplicate legend entries (multiple transitions, two budget lines)
    handles, labels = ax.get_legend_handles_labels()
    deduplicated = dict(zip(labels, handles))
    ax.legend(deduplicated.values(), deduplicated.keys())
    plt.savefig(filename)
    return fig, ax


def plot_transfer_bandwidth(filename, tones, dc_gain_db, bandwidth_hz, uncertainty_hz,
                            window, title, passband_limit_db=None, clean_passband_limit_db=None):
    """Plot the measured noise transfer characteristic to `filename`.

    The chart the noise-transfer tests report: per-tone measured
    gain (dB) against tone frequency (log scale), the fitted first-order
    low-pass model, the fitted G0 - 3 dB reference, the target bandwidth
    window, and the fitted bandwidth with its uncertainty U.
    `tones` is a sequence of dicts with 'hz' and 'gain/db' (entries without
    a gain are plotted as absent); `window` is the (min, max) target
    bandwidth in Hz; `passband_limit_db` optionally draws the passband
    gain target as a horizontal limit with the fitted DC gain marked
    against it (PERF-TBC003-R2).
    """
    measured = [(tone['hz'], tone['gain/db']) for tone in tones if 'gain/db' in tone]

    fig, ax = plt.subplots(1, constrained_layout=True)
    fig.set_size_inches(10, 6)

    if measured:
        freqs = np.array([hz for hz, _ in measured])
        gains = np.array([gain for _, gain in measured])
        ax.plot(freqs, gains, 'o', markersize=6, label='measured gain')
        if bandwidth_hz is not None and dc_gain_db is not None:
            model_freqs = np.geomspace(freqs.min() * 0.8, freqs.max() * 1.25, 200)
            ax.plot(model_freqs, dc_gain_db - 10.0 * np.log10(1.0 + (model_freqs / bandwidth_hz) ** 2),
                    '-', label='fitted transfer characteristic')
            ax.axhline(dc_gain_db - 3.0, color='gray', linestyle='--',
                       label='fitted DC gain - 3 dB')
    if passband_limit_db is not None and dc_gain_db is not None:
        if (clean_passband_limit_db is not None
                and clean_passband_limit_db != passband_limit_db):
            ax.axhline(clean_passband_limit_db, color='red', linestyle=':',
                       alpha=0.6,
                       label=f'clean target ({clean_passband_limit_db:g} dB)')
        ax.axhline(passband_limit_db, color='red', linestyle='-.',
                   label=f'passband gain target ({passband_limit_db:g} dB)')
        ax.axhline(dc_gain_db, color='purple', linestyle='--',
                   label=f'fitted passband gain = {dc_gain_db:.3f} dB')
    if bandwidth_hz is not None:
        ax.axvline(bandwidth_hz, color='purple', linestyle=':',
                   label=f'fitted bandwidth = {bandwidth_hz:.4g} Hz')
        if uncertainty_hz is not None:
            ax.axvspan(bandwidth_hz - uncertainty_hz, bandwidth_hz + uncertainty_hz,
                       color='purple', alpha=0.15,
                       label=f'U = ±{uncertainty_hz:.4g} Hz')
    if window is not None:
        ax.axvspan(window[0], window[1], color='green', alpha=0.15,
                   label=f'target window {window[0]:g}-{window[1]:g} Hz')

    ax.set_xscale('log')
    ax.set_xlabel('tone frequency (Hz)')
    ax.set_ylabel('noise transfer gain (dB)')
    ax.set_title(title)
    ax.grid(True, which='both', alpha=0.3)
    # Suppress duplicate legend entries (two uncertainty artists share a label)
    handles, labels = ax.get_legend_handles_labels()
    deduplicated = dict(zip(labels, handles))
    ax.legend(deduplicated.values(), deduplicated.keys())
    plt.savefig(filename)
    return fig, ax


def plot_noise_transfer_offsets(filename, times, offsets, tones, title):
    """Plot the measured time-error series through a noise transfer sweep.

    The report's raw-evidence chart (analog of the reference
    analyze_noise_transfer.py offsets plot): the fixed-delay corrected
    monitor series over the sweep, each tone's measurement window shaded
    and labelled, and the fitted sine overlaid. Tones excluded from the
    fit (e.g. T-BC lock loss) are shaded red and labelled as such.
    `times`/`offsets` are sweep-relative seconds and ns; `tones` is the
    per-tone result list from NoiseTransferBandwidthAnalyzer.
    """
    fig, ax = plt.subplots(1, constrained_layout=True)
    fig.set_size_inches(14, 6)
    ax.plot(times, offsets, '.', markersize=1, color='steelblue',
            label='measured time error (ns)')
    fitted_label_added = False
    for tone in tones:
        start = tone.get('start/s', tone.get('start'))
        if start is None:
            continue
        recovery = tone['recovery_s']
        dwell = tone['dwell_s']
        excluded = 'error' in tone
        ax.axvspan(start, start + recovery, color='gray', alpha=0.08)
        ax.axvspan(start + recovery, start + recovery + dwell,
                   color='red' if excluded else 'green', alpha=0.12)
        label = f"{tone['hz']:g} Hz" + (' (lock lost)' if excluded else '')
        ax.annotate(label, (start + recovery + dwell / 2, 1.02),
                    xycoords=('data', 'axes fraction'), ha='center',
                    fontsize=8, rotation=45 if len(tones) > 8 else 0,
                    color='red' if excluded else 'black')
        if not excluded and 'amplitude/ns' in tone:
            t = np.linspace(start + recovery, start + recovery + dwell, 400)
            y = (tone['dc/ns'] + tone['amplitude/ns']
                 * np.sin(2.0 * np.pi * tone['hz'] * (t - start - recovery)
                          + tone['fit-phase/rad']))
            ax.plot(t, y, '-', color='darkorange', linewidth=1.2,
                    label='fitted tone' if not fitted_label_added else None)
            fitted_label_added = True
    ax.set_xlabel('time since sweep start (s)')
    ax.set_ylabel('time error (ns)')
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    handles, labels = ax.get_legend_handles_labels()
    deduplicated = dict(zip(labels, handles))
    ax.legend(deduplicated.values(), deduplicated.keys(),
              loc='upper right', fontsize=8)
    plt.savefig(filename)
    return fig, ax


def plot_noise_transfer_phase(filename, times, offsets, tones, title):
    """Plot the per-tone phase-averaged response to a noise transfer sweep.

    The report's shape-verification chart (analog of the reference
    analyze_noise_transfer.py phase plot): for each fitted tone, the
    measured samples binned by tone phase (5-degree bins) and averaged,
    with the fitted sine overlaid - a sinusoidal response traces the
    fit, deviations show harmonics or transients. `times`/`offsets` are
    sweep-relative seconds and ns; `tones` is the per-tone result list;
    only tones with a fit are plotted.
    """
    fitted = [tone for tone in tones if 'amplitude/ns' in tone]
    if not fitted:
        return None, None
    ncols = min(4, len(fitted))
    nrows = (len(fitted) + ncols - 1) // ncols
    fig, axes = plt.subplots(nrows, ncols, squeeze=False, constrained_layout=True)
    fig.set_size_inches(4.2 * ncols, 3.2 * nrows)
    bins = np.linspace(0.0, 2.0 * np.pi, 73)  # 5 degrees per bin
    centers = np.degrees((bins[:-1] + bins[1:]) / 2.0)
    for ax, tone in zip(axes.flat, fitted):
        start = tone['start/s'] + tone['recovery_s']
        mask = (times >= start) & (times < start + tone['dwell_s'])
        phase = (2.0 * np.pi * tone['hz'] * (times[mask] - start)) % (2.0 * np.pi)
        idx = np.digitize(phase, bins) - 1
        averaged = np.full(len(centers), np.nan)
        for i in range(len(centers)):
            samples = offsets[mask][idx == i]
            if len(samples):
                averaged[i] = samples.mean()
        ax.plot(centers, averaged, '.', color='steelblue',
                label='measured (5° bins)')
        theta = np.linspace(0.0, 360.0, 200)
        ax.plot(theta, tone['dc/ns'] + tone['amplitude/ns']
                * np.sin(np.radians(theta) + tone['fit-phase/rad']),
                '-', color='darkorange', label='fit')
        ax.set_title(f"{tone['hz']:g} Hz", fontsize=10)
        ax.set_xlabel('tone phase (°)', fontsize=8)
        ax.set_ylabel('time error (ns)', fontsize=8)
        ax.tick_params(labelsize=7)
        ax.grid(True, alpha=0.3)
    for ax in axes.flat[len(fitted):]:
        ax.set_visible(False)
    fig.suptitle(title, fontsize=11)
    plt.savefig(filename)
    return fig, axes


def plot_noise_tolerance_output(filename, times, offsets, steps, title):
    """Plot the externally captured output time error through a noise
    tolerance sweep.

    The tolerance test's raw-evidence chart: the downstream monitor series
    across the sweep, each stimulus step shaded and labelled with its
    frequency and configured peak amplitude. `times`/`offsets` are
    sweep-relative seconds and ns; `steps` is the per-step record list
    (each with 'start/s', 'dwell/s', 'hz' and 'configured-peak/ns'), and
    may be empty when the series' timebase could not be aligned to the
    sweep (the epoch offset file was not supplied).
    """
    fig, ax = plt.subplots(1, constrained_layout=True)
    fig.set_size_inches(14, 6)
    ax.plot(times, offsets, '.', markersize=1, color='steelblue',
            label='measured output time error (ns)')
    for step in steps:
        start = step['start/s']
        dwell = step['dwell/s']
        ax.axvspan(start, start + dwell, color='green', alpha=0.12)
        label = f"{step['hz']:g} Hz @ {step['configured-peak/ns']:g} ns"
        ax.annotate(label, (start + dwell / 2, 1.02),
                    xycoords=('data', 'axes fraction'), ha='center',
                    fontsize=8, rotation=45)
    ax.set_xlabel('time since sweep start (s)')
    ax.set_ylabel('time error (ns)')
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    handles, labels = ax.get_legend_handles_labels()
    deduplicated = dict(zip(labels, handles))
    ax.legend(deduplicated.values(), deduplicated.keys(),
              loc='upper right', fontsize=8)
    plt.savefig(filename)
    return fig, ax


def plot_noise_tolerance_evidence(filename, steps, title):
    """Compare each stimulus step's configured peak amplitude against its
    measured upstream and downstream fitted amplitudes.

    The tolerance test's stimulus-evidence chart: the upstream series
    measures the stimulus minus what the clock tracked, the downstream
    capture what it tracked, so their magnitudes jointly reach the
    configured amplitude at every frequency. `steps` is the per-step
    record list (each with 'hz', 'configured-peak/ns',
    'upstream-amplitude/ns' and 'downstream-amplitude/ns').
    """
    fig, ax = plt.subplots(1, constrained_layout=True)
    fig.set_size_inches(14, 6)
    x = np.arange(len(steps))
    width = 0.27
    configured = [float(step['configured-peak/ns']) for step in steps]
    upstream = [float(step.get('upstream-amplitude/ns') or 0.0) for step in steps]
    downstream = [float(step.get('downstream-amplitude/ns') or 0.0) for step in steps]
    ax.bar(x - width, configured, width, color='gray',
           label='configured peak (G.8271.1 limit)')
    ax.bar(x, upstream, width, color='steelblue',
           label='measured upstream (input-referred)')
    ax.bar(x + width, downstream, width, color='darkorange',
           label='measured downstream (output)')
    ax.set_xticks(x)
    ax.set_xticklabels([f"{step['hz']:g}" for step in steps], fontsize=8)
    ax.set_xlabel('stimulus step frequency (Hz)')
    ax.set_ylabel('amplitude (ns)')
    ax.set_title(title)
    ax.grid(True, axis='y', alpha=0.3)
    ax.legend(fontsize=8)
    plt.savefig(filename)
    return fig, ax


def main():
    """Plot data parsed from log messages from a single source.

    Plot data parsed from the log messages in input to an image file.
    """
    aparser = ArgumentParser(description=main.__doc__)
    aparser.add_argument(
        '-c', '--canonical', action='store_true',
        help="input contains canonical data",
    )
    aparser.add_argument(
        'input',
        help="input file, or '-' to read from stdin",
    )
    aparser.add_argument(
        'parser', choices=tuple(PARSERS),
        help="data to parse from input",
    )
    aparser.add_argument(
        'output',
        help="output image filename",
    )
    args = aparser.parse_args()
    parser = PARSERS[args.parser]()
    plotter = Plotter(TIMESERIES, Axis(parser.y_name, parser.y_name))
    with open_input(args.input) as fid:
        method = parser.canonical if args.canonical else parser.parse
        for parsed in method(fid):
            plotter.append(parsed)
    plotter.plot(args.output)


if __name__ == '__main__':
    main()
