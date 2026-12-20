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

#### PTP Sync message rate (G.8275.1)

`tests/sync/G.8275.1/sync-message-rate` verifies that the PTP engine transmits
Sync messages at the configured rate (default 16/s, `logSyncInterval = -4`) on
every active master port. ptp4l does not log individual Sync transmissions,
so the rate can only be confirmed by observing traffic on the wire:

- The opt-in `SyncRate` collector (`collection_tools/pkg/collectors/sync_rate_collector.go`)
  discovers which ports are genuinely acting as master by combining two
  independent signals — link `carrier` state from sysfs and `portState`
  reported by `pmc` — since either signal alone can be misleading.
- It then runs `tcpdump` in a short-lived, privileged, host-networked debug
  pod (`registry.redhat.io/rhel9/support-tools`) to capture Sync messages
  (L2 PTP, ethertype `0x88f7`, messageType 0) on each live master port for
  the duration of the test.
- `postprocess`'s `ptp4l_sync_rate` parser/analyzer then checks that the
  interval between consecutive Sync messages on every port stays within
  tolerance of the configured rate throughout the test.

Select it explicitly with `--collector=all,SyncRate` on the `collect`
subcommand (already wired into `cmd/e2e.sh` for T-GM runs).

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
