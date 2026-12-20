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

See [README.adoc](README.adoc) for detailed usage instructions including MNO
cluster support and boundary clock testing.
