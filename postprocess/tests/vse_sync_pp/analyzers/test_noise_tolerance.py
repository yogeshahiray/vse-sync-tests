### SPDX-License-Identifier: GPL-2.0-or-later

"""Test cases for vse_sync_pp.analyzers.noise_tolerance"""

import math
import random
from collections import namedtuple
from decimal import Decimal
from unittest import TestCase

from vse_sync_pp.analyzers.analyzer import Config
from vse_sync_pp.analyzers.noise_tolerance import NoiseToleranceAnalyzer


def noise_tolerance_config(transient=0, min_test_duration=10):
    """Return a `Config` for `NoiseToleranceAnalyzer` under test"""
    return Config(parameters={
        'transient-period/s': transient,
        'min-test-duration/s': min_test_duration,
    })


def _upstream_rows(count, state='s2', rate_hz=1, jitter=0.1, seed=1):
    """Return `count` 6-field ptp4l time-error rows at `rate_hz`, as if from
    the SUT's own upstream-facing port"""
    rng = random.Random(seed)
    return tuple(
        (Decimal(i) / rate_hz, 'master', rng.uniform(-jitter, jitter), state, 0, 12)
        for i in range(count)
    )


def _master_rows(*clock_ids_at):
    """Return SelectedMasterParser-shaped rows from (timestamp, clock_id) pairs"""
    return tuple((Decimal(ts), clock_id) for (ts, clock_id) in clock_ids_at)


class TestNoiseToleranceAnalyzer(TestCase):
    """Test cases for vse_sync_pp.analyzers.noise_tolerance.NoiseToleranceAnalyzer"""

    def test_no_data(self):
        """No collected upstream data is an error"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect((), ())
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "no data")
        self.assertEqual(analyzer.analysis, {})

    def test_short_test_duration(self):
        """A window shorter than min-test-duration/s fails"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config(min_test_duration=100))
        analyzer.collect(_upstream_rows(20), ())
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "short test duration")

    def test_lost_lock(self):
        """Any state other than the locked set fails as a loss of lock"""
        rows = list(_upstream_rows(1200))
        rows[500] = rows[500][:3] + ('s1',) + rows[500][4:]
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect(tuple(rows), ())
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "lost lock")
        analysis = analyzer.analysis
        self.assertEqual(analysis['Lock loss count'], 1)
        self.assertEqual(analysis['First lock loss']['state'], 's1')

    def test_reference_switch(self):
        """More than one distinct selected master clock id fails"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect(
            _upstream_rows(1200),
            _master_rows((0, 'aaaaaa.fffe.111111'), (600, 'bbbbbb.fffe.222222')),
        )
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "reference switch detected")
        self.assertEqual(
            analyzer.analysis['Selected master clock IDs'],
            ['aaaaaa.fffe.111111', 'bbbbbb.fffe.222222'],
        )

    def test_pass_no_master_events(self):
        """Zero selected-master events (the normal steady-state case) is not
        itself evidence of a reference switch"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect(_upstream_rows(1200), ())
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        analysis = analyzer.analysis
        self.assertEqual(analysis['Selected master clock IDs'], [])
        self.assertEqual(analysis['Lock loss count'], 0)
        self.assertNotIn('first_lock_loss', analysis)
        self.assertIsNone(analysis['Measured output time error (ns)'])

    def test_pass_single_master_event(self):
        """A single selected-master event (the initial selection) is not a switch"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect(
            _upstream_rows(1200),
            _master_rows((0, 'aaaaaa.fffe.111111')),
        )
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertEqual(
            analyzer.analysis['Selected master clock IDs'], ['aaaaaa.fffe.111111'])

    def test_measured_output_te_reported_when_given(self):
        """A downstream capture, when given, is reported but does not affect
        the verdict even when it looks poor"""
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        downstream = tuple(
            (Decimal(i), 'eth0', 1000000, 's0', 0, 12) for i in range(1200)
        )
        analyzer.collect(_upstream_rows(1200), (), downstream_rows=downstream)
        self.assertTrue(analyzer.result)
        output_stats = analyzer.analysis['Measured output time error (ns)']
        self.assertIsNotNone(output_stats)
        self.assertEqual(output_stats['mean'], 1000000)

    def test_missing_samples(self):
        """A gap in the upstream capture fails as missing test samples"""
        rows = list(_upstream_rows(1200))
        rows = [
            (row[0] + Decimal(100), *row[1:]) if i >= 600 else row
            for (i, row) in enumerate(rows)
        ]
        analyzer = NoiseToleranceAnalyzer(noise_tolerance_config())
        analyzer.collect(tuple(rows), ())
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "missing test samples")


# --- bc-tolerance mode: stimulus-applied verdict criteria ---

EPOCH_BASE = 1800000000.0
STATE_LOCKED = 6
STATE_HOLDOVER = 135

ANNOUNCE = namedtuple('ANNOUNCE', ('timestamp', 'clock_class', 'clockAccuracy', 'offsetScaledLogVariance'))
CLOUD_EVENT = namedtuple('CLOUD_EVENT', ('timestamp', 'event_type', 'latency_ns'))

STEPS = (
    (0.05, 400, 100.0),
    (0.2, 400, 80.0),
    (0.5, 400, 60.0),
)


def tolerance_config(**overrides):
    """Return a `Config` with the stimulus-evidence parameter included"""
    parameters = {
        'transient-period/s': 0,
        'min-test-duration/s': 10,
        'stimulus-evidence-floor': 0.5,
    }
    parameters.update(overrides)
    return Config(parameters=parameters)


def tolerance_sweep_events(steps, recovery=0, complete=True):
    """Return sweep event dicts for `steps` as (hz, dwell, amp) triples"""
    events = [{'event': 'sweep_start', 'epoch': EPOCH_BASE}]
    now = EPOCH_BASE
    for hz, dwell, amp in steps:
        events.append({
            'event': 'tone', 'epoch': now, 'hz': hz, 'amp_ns': amp,
            'recovery_s': recovery, 'dwell_s': dwell,
        })
        now += recovery + dwell
    events.append({'event': 'sweep_end', 'epoch': now + 1, 'complete': complete})
    return events


def tolerance_announce_rows(events, pre_roll=120.0, holdover_at=None, holdover_until=None):
    """Return clockClass 6 rows at 8 Hz around the sweep"""
    rows = []
    t = events[0]['epoch'] - pre_roll
    end = events[-1]['epoch'] + 5.0
    while t < end:
        clock_class = STATE_LOCKED
        if holdover_at is not None and holdover_at <= t < (holdover_until or holdover_at + 0.25):
            clock_class = STATE_HOLDOVER
        rows.append(ANNOUNCE(Decimal(str(round(t, 3))), clock_class, '0x21', '0x4E5D'))
        t += 0.125
    return rows


def split_tone_rows(events, steps, rate=16, fc=0.07, seed=2):
    """Return (upstream, downstream) row tuples whose amplitudes decompose a
    per-step stimulus into (1 - H) and H parts for a first-order response
    with corner `fc` - the physical relationship the stimulus-evidence
    criterion relies on"""
    rng = random.Random(seed)
    upstream, downstream = [], []
    t = events[0]['epoch'] - 60.0
    end = events[-1]['epoch'] + 5.0
    tone_windows = [
        (float(e['epoch']), float(e['epoch']) + float(e['dwell_s']), float(e['hz']), float(e['amp_ns']))
        for e in events if e.get('event') == 'tone']
    while t < end:
        up = rng.uniform(-0.5, 0.5)
        down = rng.uniform(-0.5, 0.5)
        for start, end_w, hz, amp in tone_windows:
            if start <= t < end_w:
                gain = 1.0 / math.sqrt(1.0 + (hz / fc) ** 2)
                phase = 2.0 * math.pi * hz * (t - start)
                up += amp * (1.0 - gain) * math.sin(phase)
                down += amp * gain * math.sin(phase)
                break
        upstream.append((Decimal(str(round(t, 6))), 'master', up, 's2', 0, 11))
        downstream.append((Decimal(str(round(t, 6))), 'master', down, 's0', 0, 11))
        t += 1.0 / rate
    return tuple(upstream), tuple(downstream)


class TestNoiseToleranceStimulusAnalyzer(TestCase):
    """Stimulus-applied verdict criteria (bc-tolerance mode)"""

    def collect_full(self, events, upstream, downstream, announce, cloud=()):
        analyzer = NoiseToleranceAnalyzer(tolerance_config())
        analyzer.collect(upstream, (), downstream_rows=downstream,
                         announce_rows=announce, cloud_event_rows=cloud,
                         sweep_events=events)
        return analyzer

    def test_stimulus_pass(self):
        """A tolerated stimulus passes: locked throughout, no events,
        stimulus evidenced by the complementary perceived/measured fits"""
        events = tolerance_sweep_events(STEPS)
        upstream, downstream = split_tone_rows(events, STEPS)
        analyzer = self.collect_full(events, upstream, downstream,
                                     tolerance_announce_rows(events))
        self.assertTrue(analyzer.result, analyzer.reason)
        self.assertIsNone(analyzer.reason)
        steps = analyzer.analysis['Stimulus evidence per step']
        self.assertEqual(len(steps), len(STEPS))
        for step, (hz, _d, amp) in zip(steps, STEPS):
            self.assertEqual(step['Frequency (Hz)'], hz)
            self.assertIsNotNone(step['Perceived TR pk-pk (ns)'])
            self.assertIsNotNone(step['Measured output pk-pk (ns)'])
            self.assertIsNotNone(step['Residual (ns)'])
            # Peak-to-peak values: twice the fitted sine amplitude
            self.assertAlmostEqual(step['Configured pk-pk (ns)'], 2.0 * amp)
            # The windowed fit (option 3) recovers the transferred tone:
            # at the lowest step the T-BC tracks it fully, so the
            # measured-output pk-pk must approach the configured pk-pk
            # without the false amplification a clock-wander-inflated fit
            # would show.
            if hz == STEPS[0][0]:
                self.assertLess(step['Measured output pk-pk (ns)'],
                                1.05 * step['Configured pk-pk (ns)'])

    def test_windowed_fit_ignores_clock_wander(self):
        """The G.8273.2 Amd. 2 appendix VI option 3 per-window fit leaves
        the clock's own noise generation in the residual: a slow wander
        superimposed on a transferred tone must not inflate the measured
        output amplitude (which the alignment-free global fit's
        duration/dwell rescale would multiply by up to 5.5x)"""
        from vse_sync_pp.analyzers.noise_tolerance import (
            _fit_step_amplitudes, _fit_step_amplitudes_windowed)
        from vse_sync_pp.analyzers.ptp4l import _port_dataframe
        hz, dwell, amp = 0.0015, 2000, 284.0
        steps = [{'event': 'tone', 'epoch': 1800000000.0, 'hz': hz,
                  'amp_ns': amp, 'recovery_s': 0, 'dwell_s': dwell}]
        # A tone transferred at unity gain, plus 10 ns of slow clock
        # wander (well inside the class C dTE budget) riding on top.
        rows = []
        t = 1800000000.0
        while t < 1800000000.0 + dwell:
            wander = 10.0 * math.sin(2.0 * math.pi * 0.0002 * (t - 1800000000.0))
            tone = amp * math.sin(2.0 * math.pi * hz * (t - 1800000000.0))
            rows.append((Decimal(str(round(t, 6))), 'master', tone + wander, 's0', 0, 11))
            t += 1.0 / 16.0
        frame = _port_dataframe(rows)
        windowed, residual = _fit_step_amplitudes_windowed(frame, steps)
        self.assertIsNotNone(windowed[0])
        self.assertLess(abs(windowed[0] - amp), 0.02 * amp)
        self.assertLess(residual[0], 15.0)
        # The global fit (with its duration/dwell rescale, here 1.0 since
        # the series is exactly one dwell) is not inflated either in this
        # degenerate case - the regression it guards against appears when
        # the series spans many dwells, as the full-sweep tests cover.
        global_fit = _fit_step_amplitudes(frame, steps)
        self.assertLess(abs(global_fit[0] - amp), 0.05 * amp)

    def test_stimulus_clock_class_change_fails(self):
        """A clockClass change during the sweep fails: holdover entry is
        exactly what a tolerance test must catch"""
        events = tolerance_sweep_events(STEPS)
        upstream, downstream = split_tone_rows(events, STEPS)
        holdover_at = events[2]['epoch']
        analyzer = self.collect_full(events, upstream, downstream,
                                     tolerance_announce_rows(events, holdover_at=holdover_at))
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "clock class left locked during the sweep")
        self.assertEqual(len(analyzer.analysis['Stimulus evidence per step']), len(STEPS))

    def test_stimulus_cloud_event_fails(self):
        """Any CloudEvent published during the sweep fails: cloud-event-proxy
        publishes only on state changes"""
        events = tolerance_sweep_events(STEPS)
        upstream, downstream = split_tone_rows(events, STEPS)
        cloud = (CLOUD_EVENT(Decimal(str(events[2]['epoch'] + 10)),
                             'event.sync.ptp-status.ptp-state-change', 1000),)
        analyzer = self.collect_full(events, upstream, downstream,
                                     tolerance_announce_rows(events), cloud=cloud)
        self.assertEqual(analyzer.result, False)
        self.assertIn("cloud event raised", analyzer.reason)
        self.assertIn('Cloud events during sweep', analyzer.analysis)

    def test_stimulus_not_evidenced_is_error(self):
        """A stimulus the measurements cannot evidence is inconclusive: the
        tolerance verdict would prove nothing about tolerance"""
        events = tolerance_sweep_events(STEPS)
        # No tone content in either stream: only noise
        upstream = _upstream_rows(6000)
        downstream = _upstream_rows(6000, seed=3)
        # But the timestamps must still span the sweep window
        upstream = tuple((Decimal(EPOCH_BASE - 60 + i / 16.0), r[1], r[2], r[3], r[4], r[5])
                         for i, r in enumerate(upstream))
        downstream = upstream
        analyzer = self.collect_full(events, upstream, downstream,
                                     tolerance_announce_rows(events))
        self.assertEqual(analyzer.result, "error")
        self.assertIn("stimulus not evidenced", analyzer.reason)

    def test_stimulus_no_downstream_is_error(self):
        """Stimulus evidence needs the downstream capture"""
        events = tolerance_sweep_events(STEPS)
        upstream, _downstream = split_tone_rows(events, STEPS)
        analyzer = self.collect_full(events, upstream, (),
                                     tolerance_announce_rows(events))
        self.assertEqual(analyzer.result, "error")
        self.assertIn("no downstream capture", analyzer.reason)

    def test_stimulus_not_locked_before_sweep_is_error(self):
        """A T-BC not locked before the sweep is an error, not a fail"""
        events = tolerance_sweep_events(STEPS)
        upstream, downstream = split_tone_rows(events, STEPS)
        # Holdover covering the whole pre-roll window: the last Announce
        # before the sweep start is not class 6.
        announce = tolerance_announce_rows(events, holdover_at=EPOCH_BASE - 119,
                                           holdover_until=EPOCH_BASE)
        analyzer = self.collect_full(events, upstream, downstream, announce)
        self.assertEqual(analyzer.result, "error")
        self.assertEqual(analyzer.reason, "T-BC not locked before the sweep")

    def test_stimulus_incomplete_sweep_is_error(self):
        """An interrupted sweep is an error"""
        events = tolerance_sweep_events(STEPS, complete=False)
        upstream, downstream = split_tone_rows(events, STEPS)
        analyzer = self.collect_full(events, upstream, downstream,
                                     tolerance_announce_rows(events))
        self.assertEqual(analyzer.result, "error")
        self.assertIn("incomplete sweep", analyzer.reason)

    def test_truncated_sweep_class_change_fails(self):
        """A sweep cut short mid-run still fails when a criterion already
        fired: the failure happened during stimulus the sweep did apply"""
        events = [e for e in tolerance_sweep_events(STEPS)
                  if e.get('event') != 'sweep_end']
        upstream, downstream = split_tone_rows(events, STEPS)
        holdover_at = events[2]['epoch']
        analyzer = self.collect_full(events, upstream, downstream,
                                     tolerance_announce_rows(events, holdover_at=holdover_at))
        self.assertEqual(analyzer.result, False)
        self.assertEqual(analyzer.reason, "clock class left locked during the sweep")
        self.assertIsNotNone(analyzer.analysis['Sweep start'])
        self.assertFalse(analyzer.analysis['Sweep']['complete'])

    def test_truncated_sweep_clean_is_error(self):
        """A clean but interrupted sweep is inconclusive: the remaining
        steps of the mask were never applied"""
        events = [e for e in tolerance_sweep_events(STEPS)
                  if e.get('event') != 'sweep_end']
        upstream, downstream = split_tone_rows(events, STEPS)
        analyzer = self.collect_full(events, upstream, downstream,
                                     tolerance_announce_rows(events))
        self.assertEqual(analyzer.result, "error")
        self.assertIn("incomplete sweep", analyzer.reason)
        self.assertIn("interrupted", analyzer.reason)
        self.assertFalse(analyzer.analysis['Sweep']['complete'])

    def test_truncated_step_marked(self):
        """The step the interruption cut short is marked in the analysis:
        its fit understates the amplitude (rescaled by the full dwell)"""
        events = [e for e in tolerance_sweep_events(STEPS)
                  if e.get('event') != 'sweep_end']
        upstream, downstream = split_tone_rows(events, STEPS)
        # Cut every stream 100 s into the last step's 400 s dwell
        last_tone = [e for e in events if e.get('event') == 'tone'][-1]
        cutoff = float(last_tone['epoch']) + 100.0
        announce = tuple(r for r in tolerance_announce_rows(events)
                         if float(r[0]) <= cutoff)
        upstream = tuple(r for r in upstream if float(r[0]) <= cutoff)
        downstream = tuple(r for r in downstream if float(r[0]) <= cutoff)
        analyzer = self.collect_full(events, upstream, downstream, announce)
        self.assertEqual(analyzer.result, "error")
        steps = analyzer.analysis['Stimulus evidence per step']
        self.assertTrue(steps[-1]['Truncated'])
        self.assertFalse(steps[0]['Truncated'])
        # The verdict short-circuited before the evidence gate, but the
        # fits are still reported as evidence.
        self.assertIsNotNone(steps[0]['Perceived TR pk-pk (ns)'])
        self.assertIsNotNone(steps[0]['Measured output pk-pk (ns)'])

    def test_legacy_mode_unchanged(self):
        """Without sweep events the legacy (bc-mode) verdict applies: no
        announce/cloud/evidence criteria"""
        analyzer = NoiseToleranceAnalyzer(tolerance_config())
        analyzer.collect(_upstream_rows(1200), ())
        self.assertTrue(analyzer.result)
        self.assertIsNone(analyzer.reason)
        self.assertNotIn('stimulus', analyzer.analysis)
