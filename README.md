# vse-sync-tests

Monorepo for synchronization testing of PTP (Precision Time Protocol) on OpenShift clusters.
This repository consolidates the test framework, data collection tools, and report generation
into a single codebase.

## Directory Layout

```
.
├── tests/              Test specifications and reference implementations
├── postprocess/        Python modules for analyzing sync test results (vse-sync-pp)
├── testdrive/          Test runner framework
├── cmd/                Entry point scripts (e2e.sh)
├── collection_tools/   Go-based data collection tools (formerly vse-sync-collection-tools)
├── reporting/          PDF test report generation (formerly vse-sync-test-report)
├── doc/                Contributing guides and documentation
└── hack/               Build and import scripts
```

## Components

### Test Specifications (`tests/`)

Synchronization test cases organized by ITU-T standard (G.8272, G.8273.2, G.8275.1).
Each test case directory contains a `testspec.adoc` (specification) and `testimpl.py`
(reference implementation). See [README.adoc](README.adoc) for the full test specification
documentation.

### Collection Tools (`collection_tools/`)

Go application that collects synchronization data from a running OpenShift cluster.
Connects to PTP-enabled nodes to gather DPLL, GNSS, PHC, and PTP4L data.
See [collection_tools/README.md](collection_tools/README.md).

#### PTP Sync/Announce message rate (G.8275.1)

`tests/sync/G.8275.1/sync-message-rate` and `tests/sync/G.8275.1/announce-message-rate`
verify that the PTP engine transmits Sync (default 16/s, `logSyncInterval = -4`)
and Announce (default 8/s, `logAnnounceInterval = -3`) messages at the
configured rate on every active master port. ptp4l does not log individual
Sync/Announce transmissions, so the rate can only be confirmed by observing
traffic on the wire:

- The opt-in `SyncRate` collector (`collection_tools/pkg/collectors/sync_rate_collector.go`)
  discovers which ports are genuinely acting as master by combining two
  independent signals — link `carrier` state from sysfs and `portState`
  reported by `pmc` — since either signal alone can be misleading.
- It then runs `tcpdump` in a short-lived, privileged, host-networked debug
  pod (`registry.redhat.io/rhel9/support-tools`) to capture both Sync
  (L2 PTP, ethertype `0x88f7`, messageType 0) and Announce (messageType 11)
  messages on each live master port, in one pass, for the duration of the
  test. Capture is written as raw binary pcap (`tcpdump -w`) rather than a
  text hex dump, since formatting a hex dump of every packet proved too
  CPU-heavy to keep up with the combined Sync+Announce rate across several
  interfaces and silently dropped packets; the collector parses the pcap
  records directly.
- `postprocess`'s `ptp4l_sync_rate`/`ptp4l_announce_rate` parsers/analyzers
  then check that the interval between consecutive messages of each type on
  every port stays within tolerance of the configured rate throughout the
  test.

Select it explicitly with `--collector=all,SyncRate` on the `collect`
subcommand (already wired into `cmd/e2e.sh` for T-GM runs).

#### PTP Delay_Req/Delay_Resp end-to-end delay mechanism (G.8275.1)

`tests/sync/G.8275.1/delay-request-response` verifies that the PTP engine
answers Delay_Req messages from downstream clients, per the end-to-end delay
mechanism mandated by G.8275.1. This reuses the same `SyncRate` collector
and capture pod as the Sync/Announce rate tests above, rather than a new
collector, with one addition: Delay_Req (messageType 1) is sent by the
downstream client, so it only ever arrives at this node, never transmitted
by it. Sync/Announce/Delay_Resp are all transmitted by this node, so they
are captured `tcpdump -Q out` (egress only, to avoid the kernel looping a
locally-transmitted multicast frame back onto the receive path and being
counted twice); Delay_Req must instead be captured `tcpdump -Q in` (ingress
only), since a single filter can't apply both directions to different
message types — the collector runs two tcpdump processes per interface to
capture both.

- `postprocess`'s `ptp4l_delay_req`/`ptp4l_delay_resp` parsers extract each
  message's sequence ID and the requesting client's PortIdentity (from
  Delay_Req's `sourcePortIdentity` field, or Delay_Resp's
  `requestingPortIdentity` field, which echoes it).
- `DelayResponseAnalyzer` (`vse_sync_pp.analyzers.delay_response`) matches
  each Delay_Req to a Delay_Resp by requester PortIdentity and sequence ID
  (not sequence ID alone, since multiple downstream clients could in
  principle share the sequence ID space) and checks every observed
  Delay_Req is answered. Response latency and the delay value a response
  reports are out of scope.

#### PHC synchroniser offset update rate (G.8272)

`tests/sync/G.8272/phc/update-rate` verifies that the PHC synchroniser
(`ts2phc`, which disciplines the PTP Hardware Clock from the GNSS reference)
logs a new PHC-to-reference offset measurement at least once per second
throughout the test. It reuses the existing `ts2phc` log parser
(`postprocess`'s `vse_sync_pp.parsers.ts2phc.TimeErrorParser`, fed from the
linuxptp-daemon container log already collected for the other `ts2phc`
time-error tests) with a new `UpdateRateAnalyzer`
(`vse_sync_pp.analyzers.ts2phc.UpdateRateAnalyzer`) that checks the interval
between consecutive logged offsets never exceeds the configured maximum — no
new collector is needed.

#### T-GM holdover tests

`tests/sync/T-GM-Holdover/` verifies T-GM behaviour after losing its GNSS
reference. Unlike the other T-GM KPI tests, these need the test harness to
deliberately break GNSS reception part way through collection, so they
cannot be run alongside a regular T-GM run: the other T-GM KPI tests
(`clock-class-locked`, `cpu-overhead-ptp4l`, `ts2phc-offset-to-gnss`, ...)
assume an uninterrupted locked window and would fail against a dataset
containing an intentional outage. Eight tests share one collection run:

* `holdover-entry-time` - how quickly the clock leaves the locked state
  after GNSS loss
* `holdover-clock-class` - that the clock legally progresses from holdover
  to freerun once its holdover budget is exhausted, rather than staying
  falsely "in spec" indefinitely
* `holdover-time-error` - that the DPLL's own physics-model-projected time
  error (there is no independent reference during the outage to measure
  against directly) stays within target by the configured holdover duration
* `holdover-performance-metrics` - informational, not pass/fail: actual
  holdover drift performance depends on the SUT's own oscillator quality, so
  this reports the observed offset statistics, holdover duration and drift
  rate for operators to judge against their own deployment's requirements,
  rather than grading them against a fixed target
* `holdover-in-spec-offset` - that, specifically while the clock is
  classified holdover in-spec, the DPLL's projected time error stays within
  the tighter in-spec offset budget (as opposed to `holdover-time-error`'s
  looser out-of-spec threshold checked over the whole holdover duration).
  Like `holdover-entry-time`, this only needs the short default fault
  injection window, not the full configured holdover duration
* `holdover-in-spec-offset-external` - the same in-spec offset check as
  `holdover-in-spec-offset`, but against a jumphost's externally-measured
  downstream time error instead of the DPLL's self-reported offset. Only
  present when a jumphost is configured (see "T-GM/T-BC downstream capture"
  below) - one instance per SUT downstream port it's wired to
* `holdover-performance-metrics-external` - the same informational metrics as
  `holdover-performance-metrics`, but computed from a jumphost's
  externally-measured downstream time error instead of the DPLL's
  self-reported offset. Only present when a jumphost is configured - one
  instance per SUT downstream port it's wired to
* `state-change-event-latency` - how quickly `cloud-event-proxy` publishes a
  CloudEvent after the state change it reports actually occurred. This isn't
  holdover-specific (it applies to any published CloudEvent), but it runs
  here because GNSS fault injection is the only reliable way in this suite
  to produce state changes - and therefore events - to measure

They have their own `e2e.sh` test mode, `gm-holdover`, which collects data
as normal but also disables the GNSS antenna (via `ubxtool`, run against the
`linuxptp-daemon` pod) partway through the collection window, then restores
it, and only runs the holdover tests against the result:

```bash
./cmd/e2e.sh -d 600s -m gm-holdover -n <nodeName> ~/kubeconfig
```

The default fault injection timing above (`HOLDOVER_INJECT_DELAY`/
`HOLDOVER_WINDOW`, default 120s/90s) is only long enough for
`holdover-entry-time`. `holdover-clock-class` and `holdover-time-error` need
GNSS to stay down for at least the SUT's configured holdover timeout
(`HardwareConfig`'s `localHoldoverTimeout`, several hours by default) to
produce a meaningful result, so for a full run override `HOLDOVER_WINDOW`
(and `-d`) accordingly, e.g. for a 4-hour `localHoldoverTimeout`:

```bash
HOLDOVER_WINDOW=14700 ./cmd/e2e.sh -d 15000s -m gm-holdover -n <nodeName> ~/kubeconfig
```

`e2e.sh` validates that `-d`'s duration comfortably exceeds the fault
injection timing before starting collection. Getting the full picture of a
T-GM therefore takes two separate runs:

```bash
./cmd/e2e.sh -d 2000s -n <nodeName> ~/kubeconfig                               # T-GM steady-state KPIs (mode: gm, the default)
HOLDOVER_WINDOW=14700 ./cmd/e2e.sh -d 15000s -m gm-holdover -n <nodeName> ~/kubeconfig  # T-GM holdover tests
```

#### T-GM/T-BC downstream capture (jumphost)

Some T-GM and T-BC KPIs can't be verified from inside the SUT itself - in
particular, a downstream master port's actual time error can only be
measured independently, by an external device wired to that port.
`tests/sync/T-GM-KPI/downstream-master-port-time-error` (PRTC-A/PRTC-B
variants), `tests/sync/T-BC-KPI/downstream-master-port-time-error`,
`tests/sync/T-BC-KPI/downstream-master-port-filtered-time-error`,
`tests/sync/T-BC-KPI/downstream-master-port-constant-time-error`,
`tests/sync/T-BC-KPI/downstream-master-port-dynamic-time-error`,
`tests/sync/T-BC-KPI/downstream-master-port-high-pass-dynamic-time-error`,
`tests/sync/T-BC-KPI/downstream-master-port-relative-constant-time-error`,
`tests/sync/T-BC-KPI/downstream-master-port-relative-dynamic-time-error`,
`tests/sync/T-GM-Holdover/holdover-in-spec-offset-external`,
`tests/sync/T-GM-Holdover/holdover-performance-metrics-external`,
`tests/sync/T-GM-KPI/downstream-sync-message-rate`,
`tests/sync/T-GM-KPI/downstream-announce-message-rate` and
`tests/sync/T-GM-KPI/downstream-delay-request-response` do this with a
jumphost: a separate host wired to the SUT's downstream ports, running its
own `ptp4l` in free-running monitor mode on each one (so it observes offset
without disciplining its own clock - the raw offset it measures is then the
port's actual time error, not a self-reported value from the SUT; the same
monitor log also reveals the interval between received Sync messages, used
by `downstream-sync-message-rate` to verify the configured rate as seen by
an independent downstream receiver, not just what the SUT believes it
sent). Announce messages aren't logged by that monitor, so
`downstream-announce-message-rate` instead runs its own `tcpdump` capture
on the jumphost, filtering for PTP Announce messages, to verify their
reception rate the same way. In `-m bc-holdover` mode that same Announce
capture (run with `-vv`, so `tcpdump` also decodes the clockClass each
Announce carries) is the clock-class data source for the
`T-BC-Holdover` tests - see the T-BC holdover tests section below.
`downstream-delay-request-response` likewise
runs its own `tcpdump` captures, filtering separately for Delay_Req and
Delay_Resp messages, to verify every Delay_Req the jumphost sends is
answered - since the jumphost is the sole requester on the link it
captures, this is checked by arrival order rather than by matching
PortIdentity/sequence ID the way the SUT-side `delay-request-response`
test does. `downstream-master-port-filtered-time-error` reuses the same
capture as `downstream-master-port-time-error`, low-pass filters it (first
order, 0.1Hz bandwidth), and checks the peak against the G.8273.2 Table 7-2
max|TEL| limit - a limit that applies to Class D only. Its verdict therefore
depends on the T-BC's declared compliance class, read from the applied
`PtpConfig`'s `ptpSettings.complianceClass` (or `CAMPAIGN_COMPLIANCE_CLASS`
as a fallback): Class C gets a baseline report with no verdict, and an
undeclared class is reported as inconclusive rather than assumed.
`downstream-master-port-constant-time-error` also reuses that same capture,
estimating constant time error (cTE) as the arithmetic mean of the time
error over the test window (per ITU-T G.8260) and checking it against the
G.8273.2 Class C +/-10ns limit; the signed mean is reported, not just its
magnitude, since a consistent one-sided cTE is diagnostically significant.
`downstream-master-port-dynamic-time-error` also reuses that same capture,
low-pass filtering it the same way as `downstream-master-port-filtered-time-error`
to get the dTEL sequence, then computing MTIE and TDEV over it for tau from
1s up to 1000s and checking both against the G.8273.2 Table 7-4
constant-temperature masks (MTIE <= 10ns, TDEV <= 2ns) - not the separate,
out-of-scope 10,000s variable-temperature mask. TDEV's confidence interval
needs roughly 12 observation windows per tau, so a capture shorter than
12000s evaluates TDEV over a correspondingly shorter range of tau; the
longest tau actually evaluated is reported rather than overclaiming
coverage. `downstream-master-port-high-pass-dynamic-time-error` also reuses
that same capture, applying the high-pass filter complementary to the same
0.1Hz low-pass (raw time error minus its own low-pass filtered version,
which cancels both cTE and dTEL) to get the dTEH sequence, and checks its
peak-to-peak amplitude against the G.8273.2 Class C 30ns limit - peak-to-peak,
not peak absolute value, since the latter would be roughly twice as strict
for a symmetric signal and would fail conforming hardware.
`downstream-master-port-relative-constant-time-error` is different from the
rest of this family: it compares cTE *between* ports rather than judging one
port alone, so it needs every PTP port's capture at once rather than one per
test instance - it relies on the per-port jumphost captures above already
running simultaneously, sharing the jumphost's own clock, to satisfy the
"relative" measurement's simultaneity requirement without a dedicated
multi-channel analyser. It checks the worst-case cTE difference across every
port pair against the G.8273.2 Class C 12ns limit. It covers PTP output
ports only - the equivalent requirement across 1PPS ports needs
multi-channel time-interval analyser hardware this harness doesn't have.
`downstream-master-port-relative-dynamic-time-error` reuses that same
simultaneous multi-port capture, forming the time error difference sequence
for every port pair, low-pass filtering it the same way as
`downstream-master-port-filtered-time-error`, and checking the MTIE of each
filtered difference over tau from 1s up to 1000s against the G.8273.2
Class C 14ns limit. A constant per-port offset cancels in the difference
before filtering, so this result is independent of
`downstream-master-port-relative-constant-time-error` - a cTER failure
there does not by itself imply a failure here, and the two are reported
separately. Like cTER, it covers PTP output ports only.

This is entirely optional and off by default - a dataset collected without
it simply won't include this test. It's also entirely configured via
environment variables rather than flags, since the primary use case is
running the container with the variables passed via `-e`:

| Variable | Default | Purpose |
|---|---|---|
| `JUMPHOST_IP` | _(unset)_ | Jumphost address. Unset skips downstream capture and its tests entirely in `-m gm`/`-m gm-holdover`/`-m bc`; required in `-m bc-holdover` |
| `JUMPHOST_SSH_USER` | `kni` | SSH user for the jumphost |
| `JUMPHOST_SSH_KEY` | _(unset)_ | Path to an SSH identity file. Omit to use the default identity/agent |
| `JUMPHOST_PORT_MAP` | `-m gm`/`-m gm-holdover`: `eno8803np1=eno2np1,enp108s0f1np1=eno2np3,enp110s0f2np2=eno2np2,eno8703np0=eno1np1`; `-m bc`/`-m bc-holdover`: same minus `eno8703np0=eno1np1` (that port must stay free for the jumphost's own `ptp4l-gm.service`) | Comma-separated `sut-iface=jumphost-iface` pairs describing which jumphost port is wired to which SUT downstream port |
| `JUMPHOST_PTP_DOMAIN` | `24` | PTP `domainNumber` the monitor instances must match to parse the SUT's downstream PTP traffic - this must match whichever `PtpConfig` profile is active (T-GM and T-BC profiles may use different domains) |
| `CAMPAIGN_COMPLIANCE_CLASS` | _(unset)_ | `-m bc` only. Declared T-BC G.8273.2 compliance class ("C" or "D"), used by `downstream-master-port-filtered-time-error` as a fallback only when no PtpConfig `ptpSettings.complianceClass` can be read (e.g. no cluster present). Unset means undeclared |

```bash
JUMPHOST_IP=10.6.6.10 ./cmd/e2e.sh -d 2000s -m gm ~/kubeconfig             # T-GM, with downstream capture
JUMPHOST_IP=10.6.6.10 ./cmd/e2e.sh -d 600s -m gm-holdover ~/kubeconfig     # T-GM holdover, with downstream capture
JUMPHOST_IP=10.6.6.10 ./cmd/e2e.sh -d 2000s -m bc ~/kubeconfig             # T-BC, with downstream capture
```

Passwordless SSH to the jumphost must already work for whichever user/key is
configured. Running from a container, mount the identity file in read-only
and point `JUMPHOST_SSH_KEY` at its in-container path:

```bash
podman run \
  -v ~/kubeconfig:/usr/vse/kubeconfig:Z \
  -v ~/data:/usr/vse/data:Z \
  -v ~/.ssh/jumphost_id_rsa:/keys/jumphost_id_rsa:ro,Z \
  -e PTPTESTMODE=bc \
  -e JUMPHOST_IP=10.6.6.10 \
  -e JUMPHOST_SSH_KEY=/keys/jumphost_id_rsa \
  vse-sync-test
```

#### Jumphost reference setup

The jumphost fills two roles in the downstream-capture and
`bc-holdover` tests: it is the T-BC's upstream grandmaster, and the
independent, GNSS-traceable measurement reference the external tests
assert against. This section documents the reference configuration
behind that - the clock chain, the deployed `ts2phc`/`ptp4l`/`phc2sys`
configurations, and the two properties the tests silently depend on.
Interface names and serial devices match the current lab wiring;
adapt them per deployment (`JUMPHOST_PORT_MAP` maps them to the SUT's
ports).

**Hardware and wiring**

* Two Intel E825-C network cards, four ports each, enumerated as two
  PCI functions: `eno1np0-3` and `eno2np0-3`. All eight ports share a
  single physical PTP hardware clock (`/dev/ptp0`), even across the two
  PCI functions, so a `ptp4l` instance on any port hardware-timestamps
  against the same clock.
* A GNSS receiver provides NMEA (here `/dev/ttyS2` at 38400 baud) and
  a 1PPS signal wired to the first card's `eno1np0` SDP0 pin.
* `eno1np1` (first card) is wired to the SUT's upstream port;
  `eno2np1`, `eno2np2` and `eno2np3` (second card) are wired to the
  SUT's downstream ports under test.

**Clock chain**

GNSS is the root of every timestamp the harness takes on the jumphost,
and - crucially for `bc-holdover` - it stays the root *while the fault
is active*, because the harness stops the grandmaster service, not the
GNSS discipline:

```
GNSS ──1PPS/NMEA──► ts2phc ──► /dev/ptp0 (the shared E825-C PHC)
                                 │
             ┌──────────────────┼─────────────────────┐
       ptp4l-gm            monitors             phc2sys-gm
       (grandmaster on     (free-running,       (system clock:
        the SUT-facing     hardware-timestamped  tcpdump timestamps)
        port)              against the PHC)
```

Three systemd services implement this. `ts2phc.service` disciplines the
shared PHC from the GNSS 1PPS:

```systemd
[Unit]
Description=Synchronize PTP hardware clock to GNSS 1PPS via ts2phc
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStartPre=/bin/sh -c 'echo "0 0" > /sys/class/ptp/ptp0/pins/SDP0 || true'
ExecStart=/usr/sbin/ts2phc -f /etc/ptp/ts2phc.cfg -m
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

with `/etc/ptp/ts2phc.cfg`:

```ini
[nmea]
ts2phc.master           1

[global]
use_syslog              0
verbose                 1
logging_level           6
ts2phc.pulsewidth       100000000
ts2phc.nmea_serialport  /dev/ttyS2
ts2phc.nmea_baudrate    38400
leapfile                /usr/share/zoneinfo/leap-seconds.list

[eno1np0]
ts2phc.extts_polarity   falling
ts2phc.extts_correction 0
ts2phc.master           0
ts2phc.channel          0
ts2phc.pin_index        1
```

`ptp4l-gm.service` serves grandmaster time on the SUT-facing port - a
G.8275.1 Layer-2 ordinary clock in `serverOnly` mode, announcing
`clockClass 6` from the GNSS-disciplined PHC:

```systemd
[Unit]
Description=PTP Grandmaster (G.8275.1) on eno1np1
After=network-online.target ts2phc.service
Wants=ts2phc.service

[Service]
Type=simple
ExecStart=/usr/sbin/ptp4l -f /etc/ptp/ptp4l-gm.cfg -2 --summary_interval -4 -m
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

with `/etc/ptp/ptp4l-gm.cfg` (its `domainNumber` must match
`JUMPHOST_PTP_DOMAIN` and the SUT's PtpConfig):

```ini
[eno1np1]
serverOnly 1

[global]
twoStepFlag             1
priority1               128
priority2               128
domainNumber            24
clockClass              6
clockAccuracy           0x21
offsetScaledLogVariance 0x4E5D
free_running            0
freq_est_interval       1
dataset_comparison      G.8275.x
G.8275.defaultDS.localPriority 128

logAnnounceInterval     -3
logSyncInterval         -4
logMinDelayReqInterval  -4
announceReceiptTimeout  3
delayAsymmetry          0
fault_reset_interval    4
serverOnly              0
G.8275.portDS.localPriority 128

logging_level           6
tx_timestamp_timeout    50
use_syslog              1
verbose                 0
summary_interval        -4
kernel_leap             1

clock_type              OC
network_transport       L2
delay_mechanism         E2E
time_stamping           hardware
tsproc_mode             filter
delay_filter            moving_median
delay_filter_length     10
timeSource              0x20
uds_address             /var/run/ptp4l
```

`phc2sys-gm.service` disciplines the jumphost's system clock from the
PHC, which keeps `tcpdump`'s packet timestamps on the GNSS timeline:

```systemd
[Unit]
Description=Synchronize system clock to eno1np1 PHC
After=ptp4l-gm.service
Wants=ptp4l-gm.service

[Service]
Type=simple
ExecStart=/usr/sbin/phc2sys -r -u 0 -m -O -37 -N 8 -R 16 -n 24 -s eno1np1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

**Two properties the tests depend on**

*chronyd must not steer the system clock.* Two servos fighting over
`CLOCK_REALTIME` (chronyd syncing to internet NTP on one side, phc2sys
pushing GNSS time on the other) shows up as hundreds of nanoseconds of
wander in anything software-timestamped - and, once the disagreement
grows, as a tug-of-war slewing the clock at maximum rate while each
side undoes the other's corrections. Keep phc2sys as the single
authority and disable chronyd's time sync
(`systemctl disable --now chronyd`); if the jumphost must serve NTP,
run chronyd with the `local` directive and no upstream sources so it
serves the GNSS-aligned system time without steering it.

*Monitors must force `time_stamping hardware`.* Although all eight
E825-C ports share `/dev/ptp0`, `ptp4l` auto-detects a `phc_index` of
`-1` on the second card's ports and silently falls back to software
timestamping against `CLOCK_REALTIME` - reintroducing the wander
above. The monitor configuration `e2e.sh` generates per downstream
port therefore sets `time_stamping hardware` explicitly, making the
free-running monitor's measured offset a direct comparison against the
GNSS-disciplined PHC, independent of the system clock:

```ini
[global]
domainNumber 24            # JUMPHOST_PTP_DOMAIN
network_transport L2
delay_mechanism E2E
transportSpecific 0x0
dataset_comparison G.8275.x
free_running 1
time_stamping hardware
uds_address /var/run/vse-sync-ptp4l-monitor-<jumphost-iface>.sock
```

`tcpdump` (4.99 or later decodes the Announce body with `-vv`) and the
standard linuxptp tools are the only other software the harness runs
on the jumphost.

#### T-BC Class C noise tolerance

`tests/sync/T-BC-KPI/noise-tolerance` verifies the T-BC/T-TSC tolerates
dynamic time error noise at its PTP input matching the G.8271.1 clause 7.3
network limit without losing lock, switching upstream reference, or
raising an alarm (PERF-TBC002-R1). Its sibling test
`noise-tolerance-no-alarms` covers PERF-TBC002-R2 (No Alarms or Holdover
Under Tolerance): G.8273.2 clause 7.2.2 sets the class C PTP-input
tolerance by reference to that same G.8271.1 clause 7.3 network limit, so
both tests share one `bc-tolerance` collection run and differ only in
their acceptance criteria framing - R2 checks no state changes, no
alarms, and no reference switches.

It runs in two modes. In `-m bc` mode it judges only the SUT's response,
from the SUT's own already-collected daemon log (the same log
`ptp4l-offset-to-grandmaster` uses) for lock-state and
reference-selection evidence; if a jumphost is also configured, it reports
the primary downstream port's output time error alongside, for context
only - G.8273.2 sets no output limit under tolerance conditions. In `-m
bc-tolerance` mode the harness applies the stimulus itself: the jumphost
grandmaster (a noise-capable linuxptp build, see the jumphost setup
above) injects the G.8271.1 §7.3.1 regular-reference-point Class C step
table (`NOISE_TOLERANCE_STEPS` in `cmd/e2e.sh`, ~3 h) via its
`NOISE_GEN_NP` management ID, and the test additionally verifies that the
T-BC stays locked externally (every downstream Announce during the sweep
carries clockClass 6 - a class change is a holdover entry), that no
CloudEvent was published during the sweep (cloud-event-proxy publishes
only on state changes, so any event is an alarm/state change), and that
the applied stimulus is evidenced by analysis of both series: each
step's tone is fit on the SUT-internal perceived TR offset (the
instantaneous master-minus-local-clock difference its TR port reports
each sync - not a measurement of the input, but exactly what the
controller's in-spec evaluation consumes) and on the externally
measured output, whose fitted amplitudes must jointly reach the
configured amplitude - the local clock appears in the two series with
opposite signs, so their sum equals the applied stimulus at every
frequency, whatever the servo bandwidth. The per-step configured and
fitted amplitudes, and charts of the output time error through the
sweep and the per-step stimulus evidence, are recorded with the result.
Like the other noise modes it requires `JUMPHOST_IP` and cannot be
combined with the regular T-BC KPI tests (the deliberate input
disturbance breaks their locked-window assumptions).

The `bc-tolerance` test runs once per downstream port (the same per-port
pattern as the noise transfer tests): each port's test independently
verifies that port's clockClass relay and output time error, while the
node-level criteria (servo state, BMCA reference selection, cloud events)
come from the same SUT daemon log and cloud-event-proxy log in every
per-port test. The SUT has different servo paths downstream (ptp4l's PI
servo on the primary port's PHC, DPLL → ts2phc on the others), so each
port can behave differently under the same stimulus.

#### T-BC network rearrangement transient baseline

`tests/sync/T-BC-KPI/rearrangement-transient` reports a baseline (not a
pass/fail verdict - PERF-TBC004-R1's requirement is FFS in G.8273.2) for
the T-BC/T-TSC's transient response whenever its BMCA (re)selects a best
master clock, whether from an upstream switchover or the relock this
harness's own holdover/port-failover tests already induce. It requires a
jumphost (unlike noise-tolerance, its downstream capture is not optional),
and reports the downstream port's time-error excursion, the time to settle
back within PERF-TBC001-R1's 30 ns Class C limit, and the SUT's own
servo-state timeline across the event.

IMPORTANT: Measuring the 1PPS output's excursion, and independently
calibrating the PTP output excursion measurement against a traceable time
reference, both need hardware this harness does not have; see its
testspec.adoc for the full scope and gap.

#### T-BC holdover tests

`tests/sync/T-BC-Holdover/` verifies T-BC behaviour after losing its
upstream PTP reference (a T-BC's reference is a PTP master, not GNSS, so
this requires the jumphost from the previous section rather than `ubxtool`).
Like T-GM holdover tests, these need the test harness to deliberately break
the reference part way through collection, so they cannot be run alongside
a regular `-m bc` run. Ten tests share one collection run:

* `holdover-entry-time` - how quickly the clock leaves the locked state
  after upstream PTP loss, measured off the wire: the jumphost dumps the
  T-BC's downstream Announce messages via `tcpdump`, and the test measures
  the gap between the recorded fault timestamp and the first dumped
  Announce carrying a clockClass other than locked (a T-BC's own
  `GRANDMASTER_SETTINGS_NP` reflects local-GM settings, not what it is
  relaying downstream, so unlike the T-GM equivalent, this can't be measured
  from the SUT itself). The analysis and its line chart also report the
  real, externally-measured offset at each announced clockClass transition
* `holdover-clock-class` - that the clockClass the T-BC relays/self-declares
  downstream stays within a configurable holdover ladder and eventually
  reaches a configurable freerun value, measured the same way (from the
  Announce dump). Unlike T-GM's fixed GNSS-loss state machine, the exact
  IEEE 1588/ITU-T G.8275.1 values a deployment's profile uses are
  configurable (`config.yaml`), since this project doesn't assert a single
  universal ladder
* `holdover-time-error` and `holdover-performance-metrics` - reuse the same
  DPLL physics-model mechanism as their T-GM counterparts unchanged: the
  DPLL's self-reported holdover offset doesn't depend on whether the node is
  acting as a T-GM or T-BC
* `holdover-time-error-external` - the same budget check as
  `holdover-time-error`, but asserted against the jumphost's
  independently-measured downstream port time error instead of the DPLL's
  self-reported projection. The jumphost stays synchronized to the GNSS
  constellation throughout the run (its GNSS discipline is independent of
  the `ptp4l-gm.service` the harness stops to induce the fault), so while
  the fault is active the free-running monitor's offset is still a
  measurement against real time. The holdover window is identified from
  the announced clockClass ladder, and the plot draws the measured error
  against the budget
* `holdover-performance-metrics-external` - the same informational metrics
  as `holdover-performance-metrics`, but computed from the jumphost's
  independently-measured downstream port time error instead of the DPLL's
  self-reported projection, with the holdover window identified from the
  same Announce-dump clockClass `holdover-entry-time` uses (the
  deployment's configurable ladder, not T-GM's fixed GNSS-loss classes),
  and a line chart of the measured drift through the ladder
* `holdover-model-conservatism` - whether the DPLL's self-reported holdover
  time-error model is conservative relative to that same externally-measured
  time error (i.e. the model never under-reports the real error by more
  than a configured measurement uncertainty), the one part of a G.8273.2
  Class C holdover accuracy requirement that's assertable today even though
  its MTIE mask is still FFS
* `holdover-mtie` - a baseline-only Maximum Time Interval Error report
  (no pass/fail verdict) of that same externally-measured time error during
  holdover, for future specification compliance once a Class C holdover
  MTIE mask is defined
* `state-change-event-latency` - same `cloud-event-proxy` publish-latency
  check as the T-GM equivalent, run here because the upstream PTP fault
  injection is this suite's only reliable way to produce state changes to
  measure
* `cpu-overhead-ptp4l` - same `ptp4l` CPU overhead check as `T-BC-KPI`'s
  test of the same name, included here too so `bc-holdover` runs get the
  same coverage; unrelated to the upstream PTP outage itself

They have their own `e2e.sh` test mode, `bc-holdover`, which requires
`JUMPHOST_IP` (see above) and stops the jumphost's `ptp4l-gm.service`
partway through the collection window, then restores it, and only runs the
holdover tests against the result:

```bash
JUMPHOST_IP=10.6.6.10 ./cmd/e2e.sh -d 600s -m bc-holdover ~/kubeconfig
```

As with `gm-holdover`, `HOLDOVER_INJECT_DELAY`/`HOLDOVER_WINDOW` control the
fault injection timing (shared across both holdover modes), and the default
(120s/90s) is only long enough for `holdover-entry-time` -
`holdover-clock-class` and `holdover-time-error` (and their external
counterparts) need the outage to last at least the SUT's configured
holdover timeout to produce a meaningful result:

```bash
JUMPHOST_IP=10.6.6.10 HOLDOVER_WINDOW=14700 ./cmd/e2e.sh -d 15000s -m bc-holdover ~/kubeconfig
```

### T-BC noise transfer bandwidth test

`tests/sync/T-BC-KPI/noise-transfer-bandwidth/` (PERF-TBC003-R1) verifies
that the T-BC's noise transfer bandwidth - the frequency where its output
response to a sinusoidal input time error falls 3 dB below its DC gain -
lies between 0.05 Hz and 0.1 Hz. Like the holdover modes, it has its own
`e2e.sh` mode (`bc-noise`) because the deliberate input disturbance breaks
the regular T-BC KPI tests' locked-window assumptions, and it requires
`JUMPHOST_IP`.

The stimulus applies sinusoidal time-error tones to the T-BC's PTP input
via the jumphost grandmaster's `NOISE_GEN_NP` management ID, at a
frequency grid bracketing the 0.05-0.1 Hz window with points on both
sides (0.02-0.3 Hz), each held long enough to fit several cycles. The
harness verifies every `SET` against the GM's response, requires the
T-BC to be locked before starting, and always disables injection on
completion, interruption or failure. The response is measured on each
downstream port by the same external machinery the holdover tests use -
the jumphost's free-running monitors, hardware-timestamped against the
GNSS-disciplined PHC the transmitter references - and each port's test
fits its tones, computes the per-tone gain, fits a first-order low-pass
transfer characteristic, and locates the -3 dB bandwidth by
interpolation across the grid. The result is inconclusive if the grid
cannot resolve the bandwidth to better than the target window. The
report includes the frequency grid, the dwell per point, the fitted
bandwidth and its uncertainty U. One test pair per port (the SUT has
different servo paths downstream: ptp4l's PI servo and DPLL → ts2phc).
The passband gain target is applied with G.8273.2 Table VI.4's noise
allowance N (10 ns peak-to-peak, the Calnex Paragon Neo value for
least-squares estimation, which the reference implementation also uses)
added to the clean maximum output amplitude - with a 200 ns peak-to-peak
injected passband amplitude this widens the 0.1 dB clean target to
roughly +0.52 dB; the analysis records both targets and the chart draws
both.

**Jumphost prerequisites** (beyond the standard downstream-capture
setup): the grandmaster must be a noise-capable
[linuxptp](https://github.com/openshp/linuxptp) build (`NOISE_GEN_NP`
implemented) - arm it in place of the stock `ptp4l-gm.service` via a
systemd drop-in or similar - and its matching `pmc` must be staged at
`/opt/linuxptp-test/pmc` (override with `NOISE_PMC_BIN`). The GM's
writable UDS defaults to `/var/run/ptp4l` (override with
`NOISE_GM_UDS`). `e2e.sh` verifies both before collection starts.

The sweep takes ~37 minutes plus `NOISE_SWEEP_DELAY` (120 s) monitor
settling; the minimum `DURATION` is validated at startup (~40 min):

```bash
JUMPHOST_IP=10.6.6.10 ./cmd/e2e.sh -d 2500s -m bc-noise ~/kubeconfig
```

### Post-Processing (`postprocess/`)

Python library (`vse_sync_pp`) for parsing, demuxing, analyzing, and plotting
collected synchronization data. See [postprocess/README.adoc](postprocess/README.adoc).

### Test Runner (`testdrive/`)

Python framework for executing test cases against collected data and producing
JUnit XML results.

### Report Generation (`reporting/`)

Generates PDF test reports from JUnit XML results using Asciidoctor.
See [reporting/README.md](reporting/README.md).

## Quick Start

### Container (recommended)

Build and run the full test suite in a container:

```bash
podman build -t vse-sync-test -f Containerfile .

podman run \
  -v ~/kubeconfig:/usr/vse/kubeconfig:Z \
  -v ~/data:/usr/vse/data:Z \
  vse-sync-test
```

### Local

Run the end-to-end test pipeline directly:

```bash
./cmd/e2e.sh -d 2000s ~/kubeconfig
```

Omit the kubeconfig to skip data collection and re-analyze existing data:

```bash
./cmd/e2e.sh
```

By default this runs the T-GM steady-state KPI suite (`-m gm`). Boundary
clock testing uses `-m bc`. Holdover tests are separate runs, `-m
gm-holdover` and `-m bc-holdover` - see [T-GM holdover
tests](#t-gm-holdover-tests) and [T-BC holdover
tests](#t-bc-holdover-tests) above for why they can't be combined with the
regular steady-state runs.

See [README.adoc](README.adoc) for detailed usage instructions including MNO
cluster support and boundary clock testing.
