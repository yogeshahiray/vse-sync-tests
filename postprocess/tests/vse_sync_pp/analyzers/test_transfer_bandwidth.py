### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.transfer_bandwidth"""

import math
from collections import namedtuple
from decimal import Decimal
from unittest import TestCase

import numpy as np

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.transfer_bandwidth import (
    NoiseTransferBandwidthAnalyzer,
    NoiseTransferPassbandGainAnalyzer,
)

MONITOR = namedtuple(
    'MONITOR', ('timestamp', 'interface', 'terror', 'state', 'freq', 'path_delay'))
ANNOUNCE = namedtuple(
    'ANNOUNCE', ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance'))

EPOCH_BASE = 1800000000.0
STATE_LOCKED = 6
STATE_HOLDOVER = 135


def config(**overrides):
    """Return a `Config` for `NoiseTransferBandwidthAnalyzer` under test"""
    parameters = {
        'min-bandwidth-hz': 0.05,
        'max-bandwidth-hz': 0.1,
        'min-tones': 6,
        'bootstrap-samples': 40,
        'bootstrap-seed': 20261229,
    }
    parameters.update(overrides)
    return Config(parameters=parameters)


def passband_config(**overrides):
    """Return a `Config` for `NoiseTransferPassbandGainAnalyzer` under test"""
    parameters = {
        'max-passband-gain/db': 0.1,
        'min-passband-tones': 2,
        'min-tones': 6,
        'bootstrap-samples': 40,
        'bootstrap-seed': 20261229,
        'noise-allowance/ns': 0,
    }
    parameters.update(overrides)
    return Config(parameters=parameters)


def sweep_events(tones, recovery=10, amp_ns=100, complete=True):
    """Return sweep event dicts for `tones` as (hz, dwell) pairs"""
    events = [{'event': 'sweep_start', 'epoch': EPOCH_BASE}]
    now = EPOCH_BASE
    for hz, dwell in tones:
        events.append({
            'event': 'tone', 'epoch': now, 'hz': hz, 'amp_ns': amp_ns,
            'recovery_s': recovery, 'dwell_s': dwell,
        })
        now += recovery + dwell
    events.append({'event': 'sweep_end', 'epoch': now + 1, 'complete': complete})
    return events


def announce_rows(events, locked_before=True, holdover_at=None):
    """Return clockClass 6 rows at 8 Hz around the sweep"""
    rows = []
    t = events[0]['epoch'] - 120.0
    end = events[-1]['epoch'] + 5.0
    while t < end:
        clock_class = STATE_LOCKED
        if not locked_before and t < events[0]['epoch']:
            clock_class = STATE_HOLDOVER
        if holdover_at is not None and holdover_at <= t < holdover_at + 0.25:
            clock_class = STATE_HOLDOVER
        rows.append(ANNOUNCE(Decimal(str(round(t, 3))), clock_class, '0x21', '0x4E5D'))
        t += 0.125
    return rows


def monitor_rows(events, fc, amp_ns=100.0, rate=16, noise=0.5):
    """Return monitor rows for a first-order response to the sweep's tones

    Within each tone's dwell window the time error is the tone attenuated
    by a first-order low-pass gain of corner frequency `fc`, plus noise;
    elsewhere (pre-sweep and each tone's recovery) it is noise only.
    """
    rng = np.random.default_rng(42)
    tones = [event for event in events if event['event'] == 'tone']
    rows = []
    t = events[0]['epoch'] - 60.0
    end = events[-1]['epoch'] + 5.0
    while t < end:
        terror = noise * rng.standard_normal()
        for tone in tones:
            dwell_start = tone['epoch'] + tone['recovery_s']
            dwell_end = dwell_start + tone['dwell_s']
            if dwell_start <= t < dwell_end:
                gain = 1.0 / math.sqrt(1.0 + (tone['hz'] / fc) ** 2)
                terror = (amp_ns * gain
                          * math.sin(2.0 * math.pi * tone['hz'] * (t - dwell_start))
                          + noise * rng.standard_normal())
        rows.append(MONITOR(Decimal(str(round(t, 6))), 'master',
                            int(round(terror)), 's0', 0, 11))
        t += 1.0 / rate
    return rows


# A compact version of the e2e.sh grid (recovery is per-test): brackets
# 0.05-0.1 Hz on both sides with dwell long enough per frequency.
TONES = (
    (0.02, 150), (0.03, 100), (0.04, 80), (0.05, 60), (0.0625, 50),
    (0.08, 50), (0.1, 40), (0.125, 40), (0.16, 30), (0.2, 30), (0.3, 30),
)


class TestNoiseTransferBandwidthAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.transfer_bandwidth.NoiseTransferBandwidthAnalyzer"""

    def analyze(self, events, fc, **announce_kwargs):
        """Run the analyzer over synthetic data for response corner `fc`"""
        analyzer = NoiseTransferBandwidthAnalyzer(config())
        analyzer.collect(
            announce_rows(events, **announce_kwargs),
            monitor_rows(events, fc),
            events,
        )
        return analyzer

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = NoiseTransferBandwidthAnalyzer(config())
        analyzer.collect((), (), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_incomplete_sweep(self):
        """A sweep without its final injection-off event is an error"""
        events = sweep_events(TONES, complete=False)
        analyzer = NoiseTransferBandwidthAnalyzer(config())
        analyzer.collect(
            announce_rows(events), monitor_rows(events, 0.07), events)
        self.assertEqual(analyzer.result, "error")
        self.assertIn("incomplete sweep", analyzer.reason)

    def test_sweep_error_event(self):
        """A sweep aborted by the stimulus script is reported as its reason"""
        events = sweep_events(TONES)
        events.insert(1, {'event': 'sweep_error', 'epoch': EPOCH_BASE + 1,
                          'reason': 'GM rejected tone'})
        analyzer = NoiseTransferBandwidthAnalyzer(config())
        analyzer.collect(
            announce_rows(events), monitor_rows(events, 0.07), events)
        self.assertEqual(analyzer.result, "error")
        self.assertIn("GM rejected tone", analyzer.reason)

    def test_not_locked_before_sweep(self):
        """A T-BC not locked before the sweep is an error"""
        events = sweep_events(TONES)
        analyzer = self.analyze(events, 0.07, locked_before=False)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "T-BC not locked before the sweep")

    def test_lost_lock_excludes_only_affected_tones(self):
        """Lock loss during one tone excludes that tone only; the verdict
        survives on the remaining locked tones"""
        events = sweep_events(TONES)
        # Holdover during the 0.2 Hz tone (index 9)
        holdover_at = events[10]['epoch']
        analyzer = self.analyze(events, 0.07, holdover_at=holdover_at)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        excluded = [tone for tone in analysis['Tone fits']
                    if tone.get('error') == 'T-BC lock lost during tone']
        self.assertEqual([tone['Frequency (Hz)'] for tone in excluded], [0.2])
        self.assertEqual(len(analysis['Lock loss tones']), 1)
        self.assertEqual(analysis['Lock loss tones'][0]['Frequency (Hz)'], 0.2)
        # 10 locked tones still fitted, including points above the crossing
        self.assertEqual(
            len([tone for tone in analysis['Tone fits'] if 'Gain (dB)' in tone]),
            len(TONES) - 1)

    def test_lost_lock_on_all_high_tones_still_resolves(self):
        """Lock loss on every tone above the crossing still leaves enough
        bracketing points (the reference behaviour for this SUT, which
        flaps under 0.2-0.3 Hz tones)"""
        events = sweep_events(TONES)
        # Holdover from the 0.2 Hz tone onward, with brief re-locks the
        # analyzer still sees as lossy: one long stretch.
        holdover_at = events[10]['epoch']
        announce = []
        t = events[0]['epoch'] - 120.0
        end = events[-1]['epoch'] + 5.0
        while t < end:
            clock_class = STATE_LOCKED
            if t >= holdover_at and t < events[-1]['epoch']:
                clock_class = STATE_HOLDOVER
            announce.append(ANNOUNCE(Decimal(str(round(t, 3))),
                                     clock_class, '0x21', '0x4E5D'))
            t += 0.125
        analyzer = NoiseTransferBandwidthAnalyzer(config())
        analyzer.collect(announce, monitor_rows(events, 0.07), events)
        self.assertTrue(analyzer.result)
        analysis = analyzer.analysis
        excluded = {tone['Frequency (Hz)'] for tone in analysis['Tone fits']
                    if tone.get('error') == 'T-BC lock lost during tone'}
        self.assertEqual(excluded, {0.2, 0.3})
        # 0.16 Hz and below still bracket the ~0.07 Hz crossing
        self.assertLess(analysis['Resolution (Hz)'], 0.05)

    def test_lost_lock_below_min_tones_is_error(self):
        """Lock loss excluding so many tones that fewer than min-tones
        remain is an error"""
        events = sweep_events(TONES)
        # Holdover from the third tone onward excludes 9 of 11 tones
        holdover_at = events[3]['epoch']
        announce = []
        t = events[0]['epoch'] - 120.0
        end = events[-1]['epoch'] + 5.0
        while t < end:
            clock_class = STATE_LOCKED
            if t >= holdover_at and t < events[-1]['epoch']:
                clock_class = STATE_HOLDOVER
            announce.append(ANNOUNCE(Decimal(str(round(t, 3))),
                                     clock_class, '0x21', '0x4E5D'))
            t += 0.125
        analyzer = NoiseTransferBandwidthAnalyzer(config())
        analyzer.collect(announce, monitor_rows(events, 0.07), events)
        self.assertEqual(analyzer.result, "error")
        self.assertIn("insufficient valid tones", analyzer.reason)

    def test_insufficient_tones(self):
        """Fewer valid tones than min-tones is an error"""
        events = sweep_events(TONES[:4])
        analyzer = self.analyze(events, 0.07)
        self.assertEqual(analyzer.result, "error")
        self.assertIn("insufficient valid tones", analyzer.reason)

    def test_bandwidth_inside_window_passes(self):
        """A -3 dB bandwidth inside the window passes and is fitted accurately"""
        for fc in (0.05, 0.07, 0.1):
            analyzer = self.analyze(sweep_events(TONES), fc)
            self.assertTrue(analyzer.result, f"fc={fc}")
            self.assertIsNone(analyzer.reason)
            analysis = analyzer.analysis
            fitted = analysis['Fitted bandwidth (Hz)']
            self.assertAlmostEqual(fitted, fc, delta=fc * 0.15)
            self.assertAlmostEqual(
                analysis['Interpolated bandwidth (Hz)'], fc, delta=fc * 0.25)
            self.assertLess(analysis['Uncertainty (Hz)'], 0.05)
            self.assertEqual(len(analysis['Tone fits']), len(TONES))
            self.assertEqual(len(analysis['Frequency grid (Hz)']), len(TONES))

    def test_bandwidth_below_window_fails(self):
        """A -3 dB bandwidth below the window fails"""
        analyzer = self.analyze(sweep_events(TONES), 0.03)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "noise transfer bandwidth outside target window")

    def test_bandwidth_above_window_fails(self):
        """A -3 dB bandwidth above the window fails"""
        analyzer = self.analyze(sweep_events(TONES), 0.15)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "noise transfer bandwidth outside target window")

    def test_bandwidth_at_grid_edge_is_inconclusive(self):
        """A bandwidth at the grid's edge cannot be bracketed: inconclusive,
        not pass/fail - the same treatment as a bandwidth beyond the grid"""
        analyzer = self.analyze(sweep_events(TONES), 0.02)
        self.assertEqual(analyzer.result, "error")
        self.assertIn("outside the measured frequency grid", analyzer.reason)

    def test_bandwidth_outside_grid_is_inconclusive(self):
        """A bandwidth beyond the measured grid is inconclusive, not a pass/fail"""
        analyzer = self.analyze(sweep_events(TONES), 10.0)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(
            analyzer.reason, "noise transfer bandwidth outside the measured frequency grid")

    def test_coarse_grid_is_inconclusive(self):
        """A grid that cannot resolve the window is inconclusive regardless of fit"""
        coarse = ((0.01, 40), (0.02, 40), (0.03, 40), (0.04, 40),
                  (0.05, 40), (0.3, 40))
        analyzer = self.analyze(sweep_events(coarse), 0.08)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(
            analyzer.reason, "frequency grid too coarse to resolve the bandwidth window")


class TestNoiseTransferPassbandGainAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.transfer_bandwidth.NoiseTransferPassbandGainAnalyzer"""

    def analyze(self, events, fc, amp_ns=100.0, noise=0.5, parameters=None,
                **announce_kwargs):
        """Run the passband-gain analyzer over synthetic data for response
        corner `fc` and output amplitude scale `amp_ns`"""
        analyzer = NoiseTransferPassbandGainAnalyzer(
            passband_config(**(parameters or {})))
        analyzer.collect(
            announce_rows(events, **announce_kwargs),
            monitor_rows(events, fc, amp_ns=amp_ns, noise=noise),
            events,
        )
        return analyzer

    def test_no_data(self):
        """No collected data produces 'no data'"""
        analyzer = NoiseTransferPassbandGainAnalyzer(passband_config())
        analyzer.collect((), (), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_not_locked_before_sweep(self):
        """A T-BC not locked before the sweep is an error"""
        events = sweep_events(TONES)
        analyzer = self.analyze(events, 0.07, locked_before=False)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "T-BC not locked before the sweep")

    def test_no_passband_coverage_is_inconclusive(self):
        """A grid with no tones below the fitted corner cannot constrain G0"""
        high_only = ((0.1, 40), (0.125, 40), (0.16, 40), (0.2, 40),
                     (0.3, 40), (0.5, 40))
        analyzer = self.analyze(sweep_events(high_only), 0.01)
        self.assertEqual(analyzer.result, "error")
        self.assertIn("no passband coverage", analyzer.reason)

    def test_unity_gain_passes(self):
        """A unity-gain passband (0 dB) passes the 0.1 dB target"""
        analyzer = self.analyze(sweep_events(TONES), 0.07)
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertLess(analysis['Fitted passband gain (dB)'], 0.1)
        self.assertLess(analysis['Uncertainty (dB)'], 0.1)
        # Passband tones: below half the fitted corner
        corner = analysis['Fitted bandwidth (Hz)']
        self.assertTrue(all(t['Frequency (Hz)'] < corner / 2 for t in analysis['Passband tones']))
        self.assertGreaterEqual(len(analysis['Passband tones']), 2)

    def test_amplifying_passband_fails(self):
        """A passband gain above the target fails: the T-BC amplifies
        tracked input errors (outputs 105 ns for a 100 ns input = +0.4 dB)"""
        analyzer = self.analyze(sweep_events(TONES), 0.07, amp_ns=105.0)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "passband gain exceeds target")
        self.assertGreater(analyzer.analysis['Fitted passband gain (dB)'], 0.1)

    def test_noise_allowance_widens_the_target(self):
        """Table VI.4's noise allowance N widens the amplitude limit the
        gain target is derived from: an amplifying response that fails
        the clean target (+0.42 dB > 0.1 dB) passes with N = 10 ns on a
        200 ns peak-to-peak input (adjusted target ~+0.52 dB)"""
        analyzer = self.analyze(
            sweep_events(TONES), 0.07, amp_ns=105.0,
            parameters={'noise-allowance/ns': 10})
        self.assertTrue(analyzer.result, analyzer.reason)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertEqual(analysis['Noise allowance (ns)'], 10)
        self.assertEqual(analysis['Clean max passband gain (dB)'], 0.1)
        self.assertAlmostEqual(analysis['Adjusted max passband gain (dB)'],
                               0.518, places=2)
        self.assertGreater(analysis['Fitted passband gain (dB)'],
                           analysis['Clean max passband gain (dB)'])
        self.assertLess(analysis['Fitted passband gain (dB)'],
                        analysis['Adjusted max passband gain (dB)'])

    def test_noise_allowance_default_is_clean(self):
        """Without the noise-allowance parameter the clean target applies
        (backward compatible), and the analysis records the allowance"""
        analyzer = self.analyze(sweep_events(TONES), 0.07, amp_ns=105.0)
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.analysis['Noise allowance (ns)'], 0)
        self.assertEqual(analyzer.analysis['Adjusted max passband gain (dB)'], 0.1)

    def test_allowance_cannot_rescue_everything(self):
        """An amplification beyond even the adjusted target still fails:
        130 ns output on 100 ns input (+2.3 dB) vs ~+0.52 dB adjusted"""
        analyzer = self.analyze(
            sweep_events(TONES), 0.07, amp_ns=130.0,
            parameters={'noise-allowance/ns': 10})
        self.assertFalse(analyzer.result)
        self.assertEqual(analyzer.reason, "passband gain exceeds target")

    def test_unresolvable_gain_is_inconclusive(self):
        """A gain whose bootstrap uncertainty straddles the target is
        inconclusive, not pass/fail: outputs 101 ns (+0.09 dB) with
        noise large enough that the confidence band crosses 0.1 dB"""
        analyzer = self.analyze(sweep_events(TONES), 0.07, amp_ns=101.0, noise=40.0)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(
            analyzer.reason, "passband gain not resolvable against the target")
