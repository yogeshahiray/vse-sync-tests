#!/bin/bash

# Start from the monorepo root directory.

set -e
set -o pipefail


TESTROOT=$(pwd)
COLLECTORPATH=$TESTROOT/collection_tools
ANALYSERPATH=$TESTROOT
REPORTGENPATH=$TESTROOT/reporting
REPORTPRIVSUTGENPATH=$TESTROOT/vse-sync-sut
TDPATH=$ANALYSERPATH/testdrive/src
PPPATH=$ANALYSERPATH/postprocess/src
TESTCOMMONPATH=$TESTROOT/tests/common

OUTPUTDIR=$TESTROOT/data
DATADIR=$OUTPUTDIR/collected # Raw collected data/logs
ARTEFACTDIR=$OUTPUTDIR/artefacts # place mid pipeline files here
PLOTDIR=$ARTEFACTDIR/plots
REPORTARTEFACTDIR=$ARTEFACTDIR/report
LOGARTEFACTDIR=$ARTEFACTDIR/log

COLLECTED_DATA_FILE=$DATADIR/collected.log
PTP_DAEMON_LOGFILE=$DATADIR/linuxptp-daemon-container.log

GNSS_DEMUXED_PATH=$ARTEFACTDIR/gnss-terror.demuxed
DPLL_DEMUXED_PATH=$ARTEFACTDIR/dpll-terror.demuxed
PHC_DEMUXED_PATH=$ARTEFACTDIR/phc-class.demuxed
SYNC_RATE_DEMUXED_PATH=$ARTEFACTDIR/sync-rate.demuxed
ANNOUNCE_RATE_DEMUXED_PATH=$ARTEFACTDIR/announce-rate.demuxed
DELAY_REQ_DEMUXED_PATH=$ARTEFACTDIR/delay-req.demuxed
DELAY_RESP_DEMUXED_PATH=$ARTEFACTDIR/delay-resp.demuxed
PTP4L_CPU_DEMUXED_PATH=$ARTEFACTDIR/ptp4l-cpu.demuxed
GNSS_FAULT_EVENT_FILE=$ARTEFACTDIR/gnss-fault-event.json
BC_DPLL_INTERFACES_FILE=$ARTEFACTDIR/bc-dpll-interfaces.json
CLOUD_EVENT_PROXY_LOGFILE=$DATADIR/cloud-event-proxy.log
CLOUD_EVENT_DEMUXED_PATH=$ARTEFACTDIR/cloud-event.demuxed
JUMPHOST_KNOWN_HOSTS=$ARTEFACTDIR/jumphost-known-hosts
JUMPHOST_PTP_FAULT_EVENT_FILE=$ARTEFACTDIR/jumphost-ptp-fault-event.json
JUMPHOST_CLOCK_OFFSET_FILE=$ARTEFACTDIR/jumphost-clock-offset.json
PTP_COMPLIANCE_CLASS_FILE=$ARTEFACTDIR/ptp-compliance-class.json
GM_HARDWARE_CONFIG_FILE=$ARTEFACTDIR/gm-hardware-config.json
BC_HARDWARE_CONFIG_FILE=$ARTEFACTDIR/bc-hardware-config.json

ENVJSONRAW="$ARTEFACTDIR/env.json.raw"
ENVJSON="$DATADIR/env.json"
DEVJSON="$DATADIR/dev.json"
TESTJSON="$ARTEFACTDIR/test.json"
CONFORMANCEJSON="$ARTEFACTDIR/conformance.json"

ENVJUNIT="$ARTEFACTDIR/env.junit"
TESTJUNIT="$ARTEFACTDIR/test.junit"
CONFORMANCEJUNIT="$ARTEFACTDIR/conformance.junit"
FULLJUNIT="$OUTPUTDIR/sync_test_report.xml"

# defaults
DURATION=2000s
NAMESPACE=openshift-ptp
NODE_NAME="$PTPNODENAME"
DIFF_LOG=0
TEST_MODE="${PTPTESTMODE:-gm}" # Options: "gm" (T-GM), "bc" (boundary clock), "gm-holdover" (T-GM holdover tests), "bc-holdover" (T-BC holdover tests)

# "gm-holdover" mode induces a GNSS outage part way through collection, via
# ubxtool, to exercise holdover. "bc-holdover" mode induces an upstream PTP
# outage instead (stopping the jumphost's GM), since a T-BC's reference is a
# PTP master, not a GNSS receiver - see JUMPHOST_* below. Both reuse these
# same two variables to control the timing of that outage; collection
# DURATION must comfortably exceed their sum.
#
# The default HOLDOVER_WINDOW (90s) is only long enough for the
# holdover-entry-time test. holdover-clock-class and holdover-time-error
# need the outage to last at least the SUT's configured holdover timeout
# (HardwareConfig localHoldoverTimeout, several hours by default) to see a
# meaningful result - override HOLDOVER_WINDOW (and DURATION) accordingly,
# e.g. HOLDOVER_WINDOW=14700 for a 4-hour localHoldoverTimeout.
HOLDOVER_INJECT_DELAY="${HOLDOVER_INJECT_DELAY:-120}" # seconds after collection starts before the outage is injected
HOLDOVER_WINDOW="${HOLDOVER_WINDOW:-90}" # seconds the outage lasts before being restored

# "gm", "bc" and "bc-holdover" modes can capture an independent, external
# measurement of each downstream port's time error and clock class: a
# jumphost wired to the SUT's downstream ports runs its own ptp4l in
# free-running monitor mode (so it observes offset without disciplining its
# own clock) on each one, and - in "gm"/"bc-holdover"/"bc-noise" mode -
# dumps each port's Announce messages via tcpdump. The jumphost stays
# synchronized to the GNSS constellation throughout the run (its GNSS
# discipline is independent of its ptp4l-gm.service), so in "bc-holdover"
# mode - where that service is stopped part way through to induce holdover -
# the monitors' offset stays a measurement against real time, and the dumped
# Announce body's grandmaster clockClass is the clock-class data source for
# the holdover tests: exactly what a downstream peer would see. In
# "bc-noise" mode the same machinery measures the T-BC's noise transfer
# response while the harness injects time-error tones into its input. This
# can't be verified from inside the SUT itself, so it requires a separate
# host reachable over SSH. All configuration comes via environment
# variables (not flags) so this can be driven from a container. In
# "gm"/"bc" mode, leaving JUMPHOST_IP unset skips this capture and its
# tests entirely; "bc-holdover"/"bc-noise" modes require it, since their
# tests have no other data source.
JUMPHOST_IP="${JUMPHOST_IP:-}"
JUMPHOST_SSH_USER="${JUMPHOST_SSH_USER:-root}"
JUMPHOST_SSH_KEY="${JUMPHOST_SSH_KEY:-}" # optional path to an SSH identity file
# Comma-separated sut-interface=jumphost-interface pairs: which jumphost
# port is wired to which SUT downstream port. Default matches the current lab
# wiring, but differs by TEST_MODE (see below, after -m is parsed): eno1np1
# is a 4th downstream monitor port in "gm" mode, but must stay free in
# "bc"/"bc-holdover" mode to run the jumphost's own ptp4l-gm.service instead.
JUMPHOST_PORT_MAP="${JUMPHOST_PORT_MAP:-}"
# PTP domain number the monitor ptp4l instances must match to parse the
# SUT's downstream PTP traffic (HardwareConfig/PtpConfig ptp4lConf domainNumber).
JUMPHOST_PTP_DOMAIN="${JUMPHOST_PTP_DOMAIN:-24}"

# "bc-noise" mode stimulus: sinusoidal time-error tones injected into the
# PTP input via the jumphost grandmaster's NOISE_GEN_NP management ID, to
# measure the T-BC's noise transfer bandwidth (see
# T-BC-KPI/noise-transfer-bandwidth). The grandmaster must be a
# noise-capable linuxptp build and its matching pmc must be staged on the
# jumphost (NOISE_PMC_BIN, see README): both come from the linuxptp
# checkout that implements the generator.
NOISE_SWEEP_DELAY="${NOISE_SWEEP_DELAY:-120}" # seconds after collection starts before the sweep begins
NOISE_AMP_NS="${NOISE_AMP_NS:-100}" # peak amplitude of every tone, in ns
NOISE_TONE_RECOVERY="${NOISE_TONE_RECOVERY:-50}" # servo settling time excluded from each tone's measurement window, in s
NOISE_PMC_BIN="${NOISE_PMC_BIN:-/opt/linuxptp-test/pmc}" # noise-capable pmc staged on the jumphost
NOISE_GM_UDS="${NOISE_GM_UDS:-/var/run/ptp4l}" # the grandmaster's writable UDS socket
# The frequency grid: "hz:dwell" pairs (dwell = measurement time in s)
# bracketing the 0.05-0.1 Hz target window with points on both sides, at
# spacings fine enough that the interpolated -3 dB point resolves to
# better than the window's own width (the test reports inconclusive
# otherwise). Each tone also pays NOISE_TONE_RECOVERY before its
# measurement window. The total sweep time (recovery + dwell per tone)
# bounds the minimum DURATION for this mode.
NOISE_TONES=(
    "0.02:200"
    "0.03:150"
    "0.04:150"
    "0.05:150"
    "0.0625:150"
    "0.08:150"
    "0.1:150"
    "0.125:150"
    "0.16:150"
    "0.2:125"
    "0.3:125"
)

# "bc-tolerance" mode stimulus (see T-BC-KPI/noise-tolerance): the
# G.8271.1 §7.3.1 regular-reference-point Class C network-limit steps
# (the same table the noise-capable linuxptp's noise_tolerance.py uses):
# "hz:dwell:amp" triples whose frequency-shaped peak amplitudes put a
# compliant clock's filtered response just under the Table 7-1 limits.
# Whole-cycle dwell times put the scheduled amplitude changes at nominal
# zero crossings. This sweep takes ~3 h and bounds the minimum DURATION
# for the mode.
NOISE_TOLERANCE_STEPS=(
    "0.0015:2000:284"
    "0.002:1000:256"
    "0.004:1000:198"
    "0.008:1000:168"
    "0.016:1000:154"
    "0.032:1000:151"
    "0.05:500:157"
    "0.07:500:165"
    "0.122:500:110"
    "0.246:500:90"
    "0.492:500:88"
    "0.984:500:90"
    "1.984:500:93"
    "3.984:500:95"
)
NOISE_TOLERANCE_RECOVERY="${NOISE_TOLERANCE_RECOVERY:-0}" # no per-step recovery: amplitude changes land at zero crossings

# The analysis code (postprocess/testdrive) requires Python >= 3.7 and the
# numpy/scipy/matplotlib/pandas packages. Prefer the repo's virtualenv
# when present: the system python3 may be too old (e.g. RHEL 8 ships 3.6).
# The venv is also prepended to PATH because testdrive executes the
# testimpl.py scripts through their "#!/usr/bin/env python3" shebangs.
PYTHON3=python3
if [ -x "$TESTROOT/venv/bin/python3" ]; then
    PYTHON3="$TESTROOT/venv/bin/python3"
    PATH="$TESTROOT/venv/bin:$PATH"
    export PATH
fi

usage() {
    cat - <<EOF
Usage: $(basename "$0") [-d DURATION] [-n nodeName] [-m MODE] ?kubeconfig?

Arguments:
    kubeconfig: path to the kubeconfig to be used

Options:
    -d: how many seconds to run data collection
    -n: nodeName that we need to run the tests on (Required for MNO use case)
    -m: test mode - "gm" (T-GM only), "bc" (boundary clock only),
        "gm-holdover" (T-GM holdover tests only),
        "bc-holdover" (T-BC holdover tests only),
        "bc-noise" (T-BC noise transfer tests only),
        "bc-tolerance" (T-BC noise tolerance test only) (default: gm)

If kubeconfig is not supplied then data collection is skipped:
a pre-existing dataset must be available in $DATADIR

"gm-holdover" mode induces a GNSS outage during collection (via ubxtool) and
only runs the T-GM holdover test suite: it cannot be combined with the
regular T-GM KPI tests, which assume an uninterrupted locked window.
"bc-holdover" mode similarly induces an upstream PTP outage (stopping the
jumphost's GM) and only runs the T-BC holdover test suite - a T-BC's
reference is a PTP master, not GNSS, so it requires JUMPHOST_IP (below).
holdover-clock-class and holdover-time-error need HOLDOVER_WINDOW set long
enough to cover the SUT's configured holdover timeout - see HOLDOVER_WINDOW
below.

"bc-noise" mode injects sinusoidal time-error tones into the T-BC's PTP
input (via the jumphost GM's NOISE_GEN_NP management ID) and runs only the
noise transfer bandwidth test: it cannot be combined with the regular
T-BC KPI tests, which assume an undisturbed input. It requires the
noise-capable linuxptp build as the jumphost's GM plus its matching pmc
staged on the jumphost (see README), and JUMPHOST_IP. The frequency grid
and per-tone dwell are fixed by NOISE_TONES (see the source); DURATION
must cover the sweep's total length (per-tone recovery plus dwell, see
NOISE_TONE_RECOVERY) plus NOISE_SWEEP_DELAY and margin - the validation
below reports the exact minimum.

"bc-tolerance" mode similarly injects the G.8271.1 §7.3.1 network-limit
step table (NOISE_TOLERANCE_STEPS - the same table the noise-capable
linuxptp's noise_tolerance.py uses) and runs only the noise tolerance
test (PERF-TBC002-R1/R2). Same jumphost prerequisites as "bc-noise".
The steps total ~3 h and bound the minimum DURATION - the validation
below reports the exact minimum.

"gm" and "bc" modes can optionally, and "bc-holdover"/"bc-noise" modes
always, capture an
independent, external measurement of each downstream port's time error (and,
in "bc-holdover"/"bc-noise", the clockClass each downstream Announce carries) via a
jumphost wired to those ports (see
README.md). This is configured entirely via environment variables, not
flags, so it can be driven from a container:
    JUMPHOST_IP         jumphost address; unset (default) skips this capture
                        in "gm"/"bc" mode, required in
                        "bc-holdover"/"bc-noise" modes
    JUMPHOST_SSH_USER   SSH user (default: root)
    JUMPHOST_SSH_KEY    path to an SSH identity file (default: none)
    JUMPHOST_PORT_MAP   sut-iface=jumphost-iface pairs, comma-separated
                        (default in "gm" mode: eno8803np1=eno2np1,enp108s0f1np1=eno2np3,enp110s0f2np2=eno2np2,eno8703np0=eno1np1 -
                        default in "bc"/"bc-holdover"/"bc-noise" mode: same minus eno8703np0=eno1np1,
                        since eno1np1 must stay free for the jumphost's own ptp4l-gm.service there)
    JUMPHOST_PTP_DOMAIN PTP domainNumber to match the SUT's (default: 24)

In "bc-noise" mode the stimulus is configured by:
    NOISE_SWEEP_DELAY    seconds after collection starts before the sweep
                         begins, letting the monitors settle (default: 120)
    NOISE_AMP_NS         peak amplitude of every tone, in ns (default: 100)
    NOISE_TONE_RECOVERY  servo settling time excluded from each tone's
                         measurement window, in s (default: 50)
    NOISE_PMC_BIN        noise-capable pmc staged on the jumphost
                         (default: /opt/linuxptp-test/pmc)
    NOISE_GM_UDS         the grandmaster's writable UDS socket
                         (default: /var/run/ptp4l)

In "bc" mode, downstream-master-port-filtered-time-error needs to know the
T-BC's declared G.8273.2 compliance class (the Table 7-2 max|TEL| limit it
checks applies only to Class D, not Class C). This is read from the applied
PtpConfig's ptpSettings.complianceClass, where a cluster is reachable:
    CAMPAIGN_COMPLIANCE_CLASS  declared compliance class ("C" or "D"),
                        used only as a fallback when no PtpConfig
                        complianceClass can be read (e.g. no cluster
                        present); unset means undeclared

Example usage:
    $(basename "$0") ~/kubeconfig                    # Run T-GM tests (default)
    $(basename "$0") -m gm ~/kubeconfig              # Run T-GM tests only
    $(basename "$0") -m bc ~/kubeconfig              # Run boundary clock tests only
    $(basename "$0") -m gm-holdover ~/kubeconfig     # Run T-GM holdover tests only
    JUMPHOST_IP=<ip> $(basename "$0") -m gm ~/kubeconfig  # T-GM tests, with downstream capture
    JUMPHOST_IP=<ip> $(basename "$0") -m bc ~/kubeconfig  # Boundary clock tests, with downstream capture
    JUMPHOST_IP=<ip> $(basename "$0") -m bc-holdover ~/kubeconfig  # T-BC holdover tests
    JUMPHOST_IP=<ip> $(basename "$0") -d 2500s -m bc-noise ~/kubeconfig  # T-BC noise transfer bandwidth
    JUMPHOST_IP=<ip> $(basename "$0") -d 11200s -m bc-tolerance ~/kubeconfig  # T-BC noise tolerance
EOF
}

# Parse arguments and options
while getopts ':d:l:n:m:' option; do
    case "$option" in
    d) DURATION="$OPTARG" ;;
    l) DIFF_LOG=1 ;;
    n) NODE_NAME="$OPTARG" ;;
    m) TEST_MODE="$OPTARG" ;;
    \?) usage >&2 && exit 1 ;;
    :) usage >&2 && exit 1 ;;
    esac
done

# Validate test mode
case "$TEST_MODE" in
    "gm"|"bc"|"gm-holdover"|"bc-holdover"|"bc-noise"|"bc-tolerance") ;;
    *) echo "Error: Invalid test mode '$TEST_MODE'. Must be 'gm', 'bc', 'gm-holdover', 'bc-holdover', 'bc-noise', or 'bc-tolerance'." >&2 && usage >&2 && exit 1 ;;
esac
shift $((OPTIND - 1))

# Now that -m has been parsed, fill in JUMPHOST_PORT_MAP's mode-dependent
# default (see where it's initialized, above) if the caller didn't override it.
if [ -z "$JUMPHOST_PORT_MAP" ]; then
    if [ "$TEST_MODE" = "gm" ] || [ "$TEST_MODE" = "gm-holdover" ]; then
        JUMPHOST_PORT_MAP="eno8803np1=eno2np1,enp108s0f1np1=eno2np3,enp110s0f2np2=eno2np2,eno8703np0=eno1np1"
    else
        JUMPHOST_PORT_MAP="eno8803np1=eno2np1,enp108s0f1np1=eno2np3,enp110s0f2np2=eno2np2"
    fi
fi

# The Go collector only knows "gm"/"bc" clock types; "gm-holdover" collects
# exactly as "gm" does and "bc-holdover"/"bc-noise"/"bc-tolerance" exactly
# as "bc" does, they just also inject a disturbance part way through.
COLLECT_CLOCK_TYPE="$TEST_MODE"
if [ "$TEST_MODE" = "gm-holdover" ]; then
    COLLECT_CLOCK_TYPE="gm"
elif [ "$TEST_MODE" = "bc-holdover" ] || [ "$TEST_MODE" = "bc-noise" ] || [ "$TEST_MODE" = "bc-tolerance" ]; then
    COLLECT_CLOCK_TYPE="bc"
fi

# Used to bound gm-holdover/bc-holdover's fault-injection timing and, in
# "bc"/"bc-holdover" mode, how long the jumphost's downstream-capture ptp4l
# instances run for.
DURATION_SECONDS=$(echo "$DURATION" | sed -E 's/([0-9]+)s/\1/; s/([0-9]+)m/\1*60/; s/([0-9]+)d/\1*86400/' | bc 2>/dev/null)

if [ "$TEST_MODE" = "gm-holdover" ] || [ "$TEST_MODE" = "bc-holdover" ]; then
    HOLDOVER_MARGIN=60
    if [ -n "$DURATION_SECONDS" ] && [ "$DURATION_SECONDS" -lt $((HOLDOVER_INJECT_DELAY + HOLDOVER_WINDOW + HOLDOVER_MARGIN)) ]; then
        echo "Error: DURATION ($DURATION) is too short for $TEST_MODE mode:" >&2
        echo "  needs at least $((HOLDOVER_INJECT_DELAY + HOLDOVER_WINDOW + HOLDOVER_MARGIN))s" \
             "(HOLDOVER_INJECT_DELAY=${HOLDOVER_INJECT_DELAY}s + HOLDOVER_WINDOW=${HOLDOVER_WINDOW}s + ${HOLDOVER_MARGIN}s margin)" >&2
        exit 1
    fi
fi

if [ "$TEST_MODE" = "bc-noise" ]; then
    # The sweep's own length bounds the minimum collection time.
    NOISE_SWEEP_TOTAL=0
    for _tone in "${NOISE_TONES[@]}"; do
        NOISE_SWEEP_TOTAL=$(( NOISE_SWEEP_TOTAL + NOISE_TONE_RECOVERY + ${_tone#*:} ))
    done
    NOISE_MIN_DURATION=$(( NOISE_SWEEP_DELAY + NOISE_SWEEP_TOTAL + 60 ))
    if [ -n "$DURATION_SECONDS" ] && [ "$DURATION_SECONDS" -lt "$NOISE_MIN_DURATION" ]; then
        echo "Error: DURATION ($DURATION) is too short for bc-noise mode:" >&2
        echo "  needs at least ${NOISE_MIN_DURATION}s (NOISE_SWEEP_DELAY=${NOISE_SWEEP_DELAY}s + ${#NOISE_TONES[@]} tones' recovery+dwell totaling ${NOISE_SWEEP_TOTAL}s + 60s margin)" >&2
        exit 1
    fi
    unset _tone
fi

if [ "$TEST_MODE" = "bc-tolerance" ]; then
    # The tolerance sweep's own length bounds the minimum collection time.
    NOISE_SWEEP_TOTAL=0
    for _step in "${NOISE_TOLERANCE_STEPS[@]}"; do
        _rest="${_step#*:}"
        NOISE_SWEEP_TOTAL=$(( NOISE_SWEEP_TOTAL + NOISE_TOLERANCE_RECOVERY + ${_rest%%:*} ))
    done
    NOISE_MIN_DURATION=$(( NOISE_SWEEP_DELAY + NOISE_SWEEP_TOTAL + 60 ))
    if [ -n "$DURATION_SECONDS" ] && [ "$DURATION_SECONDS" -lt "$NOISE_MIN_DURATION" ]; then
        echo "Error: DURATION ($DURATION) is too short for bc-tolerance mode:" >&2
        echo "  needs at least ${NOISE_MIN_DURATION}s (NOISE_SWEEP_DELAY=${NOISE_SWEEP_DELAY}s + ${#NOISE_TOLERANCE_STEPS[@]} steps totaling ${NOISE_SWEEP_TOTAL}s + 60s margin)" >&2
        exit 1
    fi
    unset _step _rest
fi

if { [ "$TEST_MODE" = "bc-holdover" ] || [ "$TEST_MODE" = "bc-noise" ] || [ "$TEST_MODE" = "bc-tolerance" ]; } && [ -z "$JUMPHOST_IP" ]; then
    echo "Error: $TEST_MODE mode requires JUMPHOST_IP (its tests have no other data source)" >&2
    exit 1
fi

# Parse JUMPHOST_PORT_MAP ("sut-iface=jumphost-iface,...") into an
# associative array, keyed by SUT interface name. Also remember the first
# pair's SUT interface (in the order given, since associative array
# iteration order is unspecified) as the primary downstream port: the one
# whose captures the bc-holdover tests consume - the BC's clockClass is a
# single per-node value relayed/self-declared identically on every
# downstream port, so there is no need to analyse all of them.
declare -A JUMPHOST_PORT_MAP_ARR=()
JUMPHOST_PRIMARY_SUT_IFACE="${JUMPHOST_PORT_MAP%%,*}"
JUMPHOST_PRIMARY_SUT_IFACE="${JUMPHOST_PRIMARY_SUT_IFACE%%=*}"
if [ -n "$JUMPHOST_IP" ]; then
    IFS=',' read -ra _jumphost_pairs <<< "$JUMPHOST_PORT_MAP"
    for _pair in "${_jumphost_pairs[@]}"; do
        _sut_iface="${_pair%%=*}"
        _jumphost_iface="${_pair#*=}"
        if [ -z "$_sut_iface" ] || [ -z "$_jumphost_iface" ] || [ "$_sut_iface" = "$_pair" ]; then
            echo "Error: invalid JUMPHOST_PORT_MAP entry '$_pair' (expected sut-iface=jumphost-iface)" >&2
            exit 1
        fi
        JUMPHOST_PORT_MAP_ARR["$_sut_iface"]="$_jumphost_iface"
    done
    unset _jumphost_pairs _pair _sut_iface _jumphost_iface
fi

LOCAL_KUBECONFIG="$1"

if [ ! -z $NODE_NAME ]; then
    echo "Using node name ${NODE_NAME}"
fi

echo "Test mode: $TEST_MODE"
case "$TEST_MODE" in
    "gm") echo "  Running T-GM tests only (G.8272)" ;;
    "bc") echo "  Running boundary clock tests only (G.8273.2)" ;;
    "gm-holdover") echo "  Running T-GM holdover tests only" ;;
    "bc-holdover") echo "  Running T-BC holdover tests only" ;;
    "bc-noise") echo "  Running T-BC noise transfer test only" ;;
    "bc-tolerance") echo "  Running T-BC noise tolerance test only" ;;
esac

if [ -n "$JUMPHOST_IP" ] && [ "$TEST_MODE" != "gm" ] && [ "$TEST_MODE" != "gm-holdover" ] && [ "$TEST_MODE" != "bc" ] && [ "$TEST_MODE" != "bc-holdover" ] && [ "$TEST_MODE" != "bc-noise" ] && [ "$TEST_MODE" != "bc-tolerance" ]; then
    echo "Note: JUMPHOST_IP is set but has no effect outside -m gm/gm-holdover/bc/bc-holdover/bc-noise/bc-tolerance; ignoring it" >&2
    JUMPHOST_IP=""
elif [ -n "$JUMPHOST_IP" ]; then
    echo "  Downstream capture via jumphost $JUMPHOST_IP enabled"
fi

detect_configured_cards() {
    pushd "$COLLECTORPATH" >/dev/null 2>&1
    echo "Detecting cards configured in ptpconfig. Please wait..."
    # Save all output, separate JSON from log lines
    local tmpout="${DEVJSON}.tmp"
    local tmplog="${DEVJSON}.log"
    go run main.go detect --nodeName="$NODE_NAME" --kubeconfig="$LOCAL_KUBECONFIG" --use-analyser-format --clock-type="$COLLECT_CLOCK_TYPE" > "$tmpout" 2>&1
    local detect_status=$?

    # Separate log lines (starting with 'time=') from JSON output
    grep '^time=' "$tmpout" > "$tmplog" 2>/dev/null || true
    grep -v '^time=' "$tmpout" > "$DEVJSON"

    # Check detect command exit status
    if [ "$detect_status" -ne 0 ]; then
        echo "Error: detect command failed with exit code $detect_status" >&2
        if [ -s "$tmplog" ]; then
            echo "Log output:" >&2
            cat "$tmplog" >&2
        fi
        if [ -s "$tmpout" ]; then
            echo "Full output:" >&2
            cat "$tmpout" >&2
        fi
        rm -f "$tmpout" "$tmplog"
        exit 1
    fi
    rm -f "$tmpout" "$tmplog"
    popd >/dev/null 2>&1
}


if [ ! -z "$LOCAL_KUBECONFIG" ]; then

    CTX=$(oc --kubeconfig=$LOCAL_KUBECONFIG config current-context)
    CLUSTER_UNDER_TEST=$(oc --kubeconfig=$LOCAL_KUBECONFIG config view -ojsonpath="{.contexts[?(@.name == \"$CTX\")].context.cluster}" | sed -e "s/:.*//")
    if [ "$(oc --kubeconfig=$LOCAL_KUBECONFIG get ns $NAMESPACE -o jsonpath='{.status.phase}')" != "Active" ]; then
        echo "$0: error: $NAMESPACE is not active. Check the status of ptp operator namespace." 1>&2
        exit 1
    fi
    oc project --kubeconfig=$LOCAL_KUBECONFIG $NAMESPACE # set namespace for data collection

    if [ -z $NODE_NAME ]; then
        NUM_OF_NODES=$(oc --kubeconfig=$LOCAL_KUBECONFIG get nodes --output json | jq -j '.items | length')
        if [[ "$NUM_OF_NODES" -gt 1 ]]; then
            echo "nodeName is required for an MNO cluster test run. Please pass in the nodename linked to the interface connected to the GNSS signal"
            exit 1
        fi
    fi
else
    CLUSTER_UNDER_TEST="offline"
fi

mkdir -p $DATADIR
mkdir -p $ARTEFACTDIR
mkdir -p $REPORTARTEFACTDIR
mkdir -p $LOGARTEFACTDIR
mkdir -p $PLOTDIR

if [ "$CLUSTER_UNDER_TEST" != "offline" ]; then
    detect_configured_cards
fi

pushd "$ANALYSERPATH" >/dev/null 2>&1
SYNCTESTCOMMIT="$(git show -s --format=%H HEAD)"
popd >/dev/null 2>&1

BASEURL_ENV_IDS=https://github.com/openshift-kni/vse-sync-tests/tree/main/tests/
BASEURL_TEST_IDS=https://github.com/openshift-kni/vse-sync-tests/tree/main/tests/
BASEURL_SPECS=https://github.com/openshift-kni/vse-sync-tests/blob/$SYNCTESTCOMMIT/

# Set report filename suffix based on test mode
case "$TEST_MODE" in
    "gm") MODE_SUFFIX="_TGM" ;;
    "bc") MODE_SUFFIX="_TBC_TSC" ;;
    "gm-holdover") MODE_SUFFIX="_TGM_Holdover" ;;
    "bc-holdover") MODE_SUFFIX="_TBC_Holdover" ;;
    "bc-noise") MODE_SUFFIX="_TBC_Noise" ;;
    "bc-tolerance") MODE_SUFFIX="_TBC_Noise" ;;
esac

FINALREPORTPATH=${OUTPUTDIR}"/test_report"${MODE_SUFFIX}"_"${CLUSTER_UNDER_TEST}"_"$(date -u +'%Y%m%dT%H%M%SZ')"_"$(echo "$SYNCTESTCOMMIT" | head -c 8)".pdf"

audit_repo() {
    pushd "$1" >/dev/null 2>&1

    cat - << EOF
    {
        "path": "$1",
        "commit": "$(git show -s --format=%H HEAD)",
        "branch": "$(git branch --show-current)",
        "status": "$(git status --short)"
    }
EOF

    popd >/dev/null 2>&1
}

audit_container() {
    cat - << EOF
{
    "collection_tools": $(audit_repo $COLLECTORPATH),
    "tests": $(audit_repo $ANALYSERPATH),
    "reporting": $(audit_repo $REPORTGENPATH)
}
EOF
}


verify_env(){
    pushd "$COLLECTORPATH" >/dev/null 2>&1

    echo "Verifying test env. Please wait..."
    dt=$(date --rfc-3339='seconds' -u)
    local junit_template
    junit_template=$(printf '.[].data + {"timestamp": "%s", "duration": 0}' "$dt")
    set +e
    local primary_count=$(jq '[.[] | select(.primary == true)] | length' $DEVJSON 2>/dev/null)
    if [ $? -ne 0 ] || [ -z "$primary_count" ]; then
        echo "Error: Failed to parse $DEVJSON" >&2
        exit 1
    fi
    if [ "$primary_count" -eq 0 ]; then
        echo "Error: No primary interface found in $DEVJSON" >&2
        exit 1
    elif [ "$primary_count" -gt 1 ]; then
        echo "Error: Multiple primary interfaces found in $DEVJSON" >&2
        jq -r '.[] | select(.primary == true).name' $DEVJSON >&2
        exit 1
    fi
    LOCAL_INTERFACE_NAME=$(jq -r '.[] | select(.primary == true).name' $DEVJSON)
    go run main.go env verify --interface="$LOCAL_INTERFACE_NAME" --nodeName="$NODE_NAME" --kubeconfig="$LOCAL_KUBECONFIG" --use-analyser-format --clock-type="$COLLECT_CLOCK_TYPE" > $ENVJSONRAW 2>&1

    local verify_status=$?
    if [ $verify_status -gt 0 ]; then
        echo "WARNING: env verify failed (exit code $verify_status), continuing with data collection" >&2
        cat $ENVJSONRAW >&2
    elif ! grep -v '^time=' $ENVJSONRAW | jq -s -c "$junit_template" > $ENVJSON 2>/dev/null; then
        echo "WARNING: env verify produced invalid JSON, continuing with data collection" >&2
        cat $ENVJSONRAW >&2
    fi
    set -e
    popd >/dev/null 2>&1
}

run_collector(){
    echo "Running main collector for $1"
    return $!
}

# NODE_NAME is only required (and validated) for MNO clusters; on a
# single-node cluster it's legitimately empty, and an empty
# --field-selector="spec.nodeName=" matches no pod at all. Omit the
# selector entirely when NODE_NAME isn't set, rather than passing it empty.
find_linuxptp_daemon_pod(){
    declare -a selector=()
    if [ -n "$NODE_NAME" ]; then
        selector=(--field-selector="spec.nodeName=$NODE_NAME")
    fi
    oc --kubeconfig="$LOCAL_KUBECONFIG" get pods -n "$NAMESPACE" "${selector[@]}" \
        -o jsonpath='{.items[*].metadata.name}' | tr ' ' '\n' | grep '^linuxptp-daemon-' | head -1
}

# Query the cluster's HardwareConfig CR matching `clock_type` ("T-GM" or
# "T-BC") for its DPLL holdover budget (localHoldoverTimeout,
# localMaxHoldoverOffset, maxInSpecOffset) and write it to `output_file`, so
# the holdover KPI tests can verify against the SUT's actual configured
# budget instead of a static guess baked into their own config.yaml. Not
# fatal if this can't be found (older clusters may not have the
# HardwareConfig CRD, or no CR may match) - those tests fall back to their
# own config.yaml defaults.
fetch_hardware_config() {
    local clock_type="$1"
    local output_file="$2"
    local params
    params=$(oc --kubeconfig="$LOCAL_KUBECONFIG" get hardwareconfig -n "$NAMESPACE" -o json 2>/dev/null \
        | jq -c --arg ct "$clock_type" \
            '[.items[] | select(.spec.profile.clockType == $ct)][0].spec.profile.clockChain.structure[0].dpll.holdoverParameters // empty')
    if [ -z "$params" ]; then
        echo "Warning: no HardwareConfig found for clockType=$clock_type;" \
             "holdover KPI tests will use their config.yaml defaults" >&2
        return
    fi
    echo "$params" > "$output_file"
}

inject_gnss_fault(){
    local pod
    pod=$(find_linuxptp_daemon_pod)
    if [ -z "$pod" ]; then
        echo "Error: could not find a linuxptp-daemon pod on node $NODE_NAME for GNSS fault injection" >&2
        return 1
    fi

    fetch_hardware_config "T-GM" "$GM_HARDWARE_CONFIG_FILE"

    echo "GNSS fault injection: will disable GNSS on $pod in ${HOLDOVER_INJECT_DELAY}s, for ${HOLDOVER_WINDOW}s"
    sleep "$HOLDOVER_INJECT_DELAY"

    local loss_ts
    loss_ts=$(date +%s.%N)
    oc --kubeconfig="$LOCAL_KUBECONFIG" exec -n "$NAMESPACE" "$pod" -c linuxptp-daemon-container -- \
        ubxtool -P 29.20 -w 1 -v 3 -z CFG-NAVSPG-INFIL_NCNOTHRS,50,1 >/dev/null
    printf '{"gnss_loss_timestamp": %s}\n' "$loss_ts" > "$GNSS_FAULT_EVENT_FILE"
    echo "GNSS disabled at $loss_ts"

    sleep "$HOLDOVER_WINDOW"
    oc --kubeconfig="$LOCAL_KUBECONFIG" exec -n "$NAMESPACE" "$pod" -c linuxptp-daemon-container -- \
        ubxtool -P 29.20 -w 1 -v 3 -z CFG-NAVSPG-INFIL_NCNOTHRS,0,1 >/dev/null
    echo "GNSS restored"
}

# In "bc" mode, the DPLL-to-PHC tests need to know which interfaces the
# boundary clock's ts2phc instance is actually reporting time error for.
# Unlike "gm" mode, these don't correspond to dev.json's externally-facing
# "cards": ts2phc's [section] headers name the PHC-bearing interfaces it
# steers, which are distinct from the ports a boundary clock exposes
# upstream/downstream. So this is read directly from the live ts2phc
# config(s) on the node, during collection while the pod is known to exist.
detect_bc_dpll_interfaces(){
    local pod
    pod=$(find_linuxptp_daemon_pod)
    if [ -z "$pod" ]; then
        echo "Error: could not find a linuxptp-daemon pod on node $NODE_NAME for ts2phc interface detection" >&2
        return 1
    fi

    local sections
    sections=$(oc --kubeconfig="$LOCAL_KUBECONFIG" exec -n "$NAMESPACE" "$pod" -c linuxptp-daemon-container -- \
        sh -c 'cat /var/run/ts2phc.*.config 2>/dev/null' \
        | grep -oE '^\[[^]]+\]' | tr -d '[]' | grep -vE '^(global|nmea)$' | sort -u)
    if [ -z "$sections" ]; then
        echo "Error: could not detect any ts2phc-monitored interfaces for BC DPLL-to-PHC tests" >&2
        return 1
    fi

    echo "$sections" | jq -R . | jq -s . > "$BC_DPLL_INTERFACES_FILE"
    echo "Detected BC DPLL-to-PHC interfaces: $(echo "$sections" | tr '\n' ' ')"
}

# Captures the cloud-event-proxy sidecar's log for the state-change-event-
# latency test. This has no natural end (unlike the main collector or
# inject_gnss_fault, which both run for a bounded time), so it is bounded by
# `timeout` instead and killed once collection's DURATION_SECONDS elapses -
# that SIGTERM-induced non-zero exit is expected, not an error.
capture_cloud_event_proxy_log(){
    local pod
    pod=$(find_linuxptp_daemon_pod)
    if [ -z "$pod" ]; then
        echo "Error: could not find a linuxptp-daemon pod on node $NODE_NAME for cloud-event-proxy log capture" >&2
        return 1
    fi
    # `--since=0s` is documented as meaning "defaults to all logs" (confirmed
    # live: it returns the full container log history since pod start, not
    # just what's produced from here on), so state-change-event-latency would
    # silently analyse events from unrelated earlier runs too. `--since-time`
    # with the current time bounds it to this capture's own window instead.
    local since_time
    since_time=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    timeout "${DURATION_SECONDS}s" \
        oc --kubeconfig="$LOCAL_KUBECONFIG" logs -f -n "$NAMESPACE" "$pod" -c cloud-event-proxy --since-time="$since_time" \
        > "$CLOUD_EVENT_PROXY_LOGFILE" 2>/dev/null || true
}

# ssh/scp wrapper for the jumphost: non-interactive, with its own known_hosts
# file (so a fresh container isn't blocked by an unpopulated ~/.ssh) and an
# optional identity file.
declare -a JUMPHOST_SSH_OPTS=(
    -o BatchMode=yes
    -o ConnectTimeout=10
    -o StrictHostKeyChecking=accept-new
    -o UserKnownHostsFile="$JUMPHOST_KNOWN_HOSTS"
)
if [ -n "$JUMPHOST_SSH_KEY" ]; then
    JUMPHOST_SSH_OPTS+=(-i "$JUMPHOST_SSH_KEY")
fi

jumphost_ssh(){
    ssh "${JUMPHOST_SSH_OPTS[@]}" "${JUMPHOST_SSH_USER}@${JUMPHOST_IP}" "$@"
}

verify_jumphost(){
    if ! jumphost_ssh true 2>/dev/null; then
        echo "Error: could not reach $JUMPHOST_SSH_USER@$JUMPHOST_IP over SSH" \
             "(check JUMPHOST_IP/JUMPHOST_SSH_USER/JUMPHOST_SSH_KEY)" >&2
        exit 1
    fi
    for sut_iface in "${!JUMPHOST_PORT_MAP_ARR[@]}"; do
        local jumphost_iface="${JUMPHOST_PORT_MAP_ARR[$sut_iface]}"
        if ! jumphost_ssh "ip link show '$jumphost_iface'" >/dev/null 2>&1; then
            echo "Error: jumphost has no interface '$jumphost_iface'" \
                 "(mapped from SUT interface '$sut_iface' via JUMPHOST_PORT_MAP)" >&2
            exit 1
        fi
    done
    if [ "$TEST_MODE" = "bc-noise" ] || [ "$TEST_MODE" = "bc-tolerance" ]; then
        # The stimulus needs the noise-capable linuxptp tools on the
        # jumphost (see README): fail here, before collection starts,
        # rather than part way through the run.
        if ! jumphost_ssh "test -x '$NOISE_PMC_BIN'" >/dev/null 2>&1; then
            echo "Error: $NOISE_PMC_BIN not found on jumphost - stage the noise-capable pmc there (see README)" >&2
            exit 1
        fi
        if ! jumphost_ssh "'$NOISE_PMC_BIN' -u -b 0 -d '$JUMPHOST_PTP_DOMAIN' -s '$NOISE_GM_UDS' 'GET NOISE_GEN_NP' 2>/dev/null | grep -q 'RESPONSE MANAGEMENT NOISE_GEN_NP'"; then
            echo "Error: the jumphost GM does not answer GET NOISE_GEN_NP on $NOISE_GM_UDS - arm the noise-capable GM (see README)" >&2
            exit 1
        fi
    fi
}

# "bc-holdover" mode's fault injection: a T-BC's reference is the jumphost's
# GM, not GNSS, so holdover is induced by stopping ptp4l-gm.service on the
# jumphost instead of disabling a GNSS receiver (see inject_gnss_fault).
# Runs as a backgrounded subshell (see collect_data), so - as with
# capture_downstream_time_error - errexit is disabled for its duration and
# each step is tolerated individually, rather than letting a transient SSH
# hiccup kill the whole run via `wait`.
inject_jumphost_ptp_fault(){
    set +e
    fetch_hardware_config "T-BC" "$BC_HARDWARE_CONFIG_FILE"

    echo "Jumphost PTP fault injection: will stop ptp4l-gm.service in ${HOLDOVER_INJECT_DELAY}s, for ${HOLDOVER_WINDOW}s"
    sleep "$HOLDOVER_INJECT_DELAY"

    local loss_ts
    loss_ts=$(date +%s.%N)
    if ! jumphost_ssh "systemctl stop ptp4l-gm.service"; then
        echo "Warning: failed to stop ptp4l-gm.service on jumphost; bc-holdover tests will have no fault event" >&2
        return 0
    fi
    printf '{"jumphost_ptp_loss_timestamp": %s}\n' "$loss_ts" > "$JUMPHOST_PTP_FAULT_EVENT_FILE"
    echo "Jumphost GM stopped at $loss_ts"

    sleep "$HOLDOVER_WINDOW"
    jumphost_ssh "systemctl start ptp4l-gm.service" \
        || echo "Warning: failed to restart ptp4l-gm.service on jumphost" >&2
    echo "Jumphost GM restarted"
    return 0
}

# "bc-noise" mode stimulus: drives the noise-transfer bandwidth sweep on
# the jumphost's grandmaster (see T-BC-KPI/noise-transfer-bandwidth). The
# grandmaster must be a noise-capable linuxptp build and its matching pmc
# staged on the jumphost (NOISE_PMC_BIN; verify_jumphost checks both). The
# script below runs on the jumphost: it verifies every SET against the
# GM's response, requires the T-BC to be locked before starting, and
# always disables injection on exit (trap), so an interrupted sweep can
# never leave noise running. Its stdout is the sweep event log (JSON
# lines) that the test consumes as the authoritative per-tone schedule;
# stderr diagnostics land in the same file and are skipped at parse time.
# Like the fault-injection subshells, this runs backgrounded with errexit
# disabled: a stimulus failure must not abort the collection - the
# analysis stage reports the incomplete sweep instead.
run_noise_transfer_sweep(){
    set +e
    local primary_jh_iface="${JUMPHOST_PORT_MAP_ARR[$JUMPHOST_PRIMARY_SUT_IFACE]}"
    local noise_sweep_log="$DATADIR/noise-sweep.log"
    local tones=("${NOISE_TONES[@]}")
    local recovery="$NOISE_TONE_RECOVERY"
    if [ "$TEST_MODE" = "bc-tolerance" ]; then
        tones=("${NOISE_TOLERANCE_STEPS[@]}")
        recovery="$NOISE_TOLERANCE_RECOVERY"
    fi

    jumphost_ssh "cat > /tmp/vse-sync-noise-sweep.sh" <<-'EOF'
		#!/bin/bash
		# Drives the noise-transfer bandwidth sweep against the jumphost GM.
		# Usage: vse-sync-noise-sweep.sh <pmc> <iface> <uds> <domain> <amp-ns> <recovery-s> <hz:dwell>...
		set -u
		PMC="$1"; IFACE="$2"; UDS="$3"; DOMAIN="$4"; AMP="$5"; RECOVERY="$6"; shift 6

		emit() { printf '{"event": "%s", "epoch": %s}\n' "$1" "$(date +%s.%N)"; }
		emit_tone() { printf '{"event": "tone", "epoch": %s, "hz": %s, "amp_ns": %s, "recovery_s": %s, "dwell_s": %s}\n' "$(date +%s.%N)" "$1" "$3" "$RECOVERY" "$2"; }
		fail() { printf '{"event": "sweep_error", "epoch": %s, "reason": "%s"}\n' "$(date +%s.%N)" "$1"; exit 1; }

		# Always leave the GM's clock clean, however the sweep ends.
		injection_off() {
		    "$PMC" -u -b 0 -d "$DOMAIN" -s "$UDS" 'SET NOISE_GEN_NP mode 0 amplitude_ns 0 frequency_hz 0' >/dev/null 2>&1
		}
		trap injection_off EXIT

		# The GM must implement the noise generator (stock ptp4l does not).
		"$PMC" -u -b 0 -d "$DOMAIN" -s "$UDS" 'GET NOISE_GEN_NP' 2>/dev/null \
		    | grep -q 'RESPONSE MANAGEMENT NOISE_GEN_NP' \
		    || fail 'GM does not support NOISE_GEN_NP (arm the noise-capable GM - see README)'

		# The test requires the T-BC to be locked before stimulus onset.
		timeout 4 tcpdump -i "$IFACE" -nn -tt -vv -c 1 'ether proto 0x88f7 and (ether[14] & 0x0f) = 0x0b' 2>/dev/null \
		    | grep -q 'gm clock class : 6' \
		    || fail 'T-BC not locked before sweep'

		emit sweep_start
		for tone in "$@"; do
		    hz="${tone%%:*}"
		    rest="${tone#*:}"
		    dwell="${rest%%:*}"
		    amp="${rest#*:}"
		    # Tone specs are "hz:dwell" (amplitude from $AMP) or
		    # "hz:dwell:amp" (per-tone amplitude, e.g. the G.8271.1-shaped
		    # tolerance steps).
		    if [ "$amp" = "$rest" ] || [ -z "$amp" ]; then
		        amp="$AMP"
		    fi
		    reply=$("$PMC" -u -b 0 -d "$DOMAIN" -s "$UDS" "SET NOISE_GEN_NP mode 1 amplitude_ns $amp frequency_hz $hz" 2>/dev/null)
		    grep -q 'RESPONSE MANAGEMENT NOISE_GEN_NP' <<< "$reply" \
		        || fail "GM rejected tone $hz"
		    emit_tone "$hz" "$dwell" "$amp"
		    sleep "$((RECOVERY + dwell))"
		done
		injection_off
		printf '{"event": "sweep_end", "epoch": %s, "complete": true}\n' "$(date +%s.%N)"
		EOF

    echo "Noise transfer sweep: ${#tones[@]} tones at ${NOISE_AMP_NS} ns peak, starting in ${NOISE_SWEEP_DELAY}s"
    sleep "$NOISE_SWEEP_DELAY"
    # The `timeout` bound runs on the jumphost (inside the ssh command):
    # locally it would have to exec `jumphost_ssh`, which is a shell
    # function and not an executable. On SIGTERM the script's EXIT trap
    # disables injection, so even an interrupted sweep leaves the GM clean.
    jumphost_ssh "timeout $((DURATION_SECONDS - NOISE_SWEEP_DELAY))s bash /tmp/vse-sync-noise-sweep.sh" \
        "$NOISE_PMC_BIN" "$primary_jh_iface" "$NOISE_GM_UDS" "$JUMPHOST_PTP_DOMAIN" \
        "$NOISE_AMP_NS" "$recovery" "${tones[@]}" \
        < /dev/null > "$noise_sweep_log" 2>&1
    echo "Noise transfer sweep finished"
    return 0
}

# Captures an independent, external measurement of each SUT downstream
# port's time error: for each port in JUMPHOST_PORT_MAP, runs ptp4l on the
# jumphost's wired interface in free-running monitor mode (so it observes
# offset without disciplining its own clock - this is what lets it see the
# SUT's actual time error, which can't be verified from inside the SUT
# itself). Bounded by `timeout`, same reasoning as
# capture_cloud_event_proxy_log: there's no natural end, so a non-zero exit
# from the SIGTERM is expected, not an error.
#
# In "gm"/"bc-holdover" mode each port's Announce messages are also dumped
# via tcpdump (see below). In "bc-holdover" mode that dump is the
# clock-class data source for the holdover tests: the Announce body's
# grandmaster clockClass/clockAccuracy/offsetScaledLogVariance are decoded
# straight off the wire - exactly what a downstream peer would see (the
# SUT's own GRANDMASTER_SETTINGS_NP would reflect local-GM settings, not
# what the BC is actually relaying downstream - see
# T-BC-Holdover/holdover-clock-class). The jumphost stays GNSS-synchronized
# throughout the run (its GNSS discipline is independent of the
# ptp4l-gm.service the bc-holdover fault injection stops), so the monitors'
# offset remains a measurement against real time while the fault is active.
# Each monitor instance gets its own uds_address so the 3 concurrent
# instances' sockets don't collide.
#
# This runs as a backgrounded subshell (see collect_data), which inherits
# the script's `set -e`. A transient hiccup on any one of several
# sequential SSH calls must not be allowed to kill that subshell outright -
# its exit status would otherwise propagate through `wait` and abort the
# whole run, even though the main collection succeeded. So errexit is
# disabled for the duration of this function and each port's setup is
# tolerated individually: a failure skips that port (with a warning)
# instead of the whole capture.
capture_downstream_time_error(){
    set +e
    declare -a pids=()

    # Capture the jumphost's wall-clock-to-monotonic offset once per run: its
    # free-running ptp4l monitor logs timestamps as CLOCK_MONOTONIC (seconds
    # since boot), not wall-clock time, but tests that cross-reference this
    # data against wall-clock-timestamped streams (e.g. the SUT's own PMC
    # clockClass series in holdover-in-spec-offset-external, or the
    # tcpdump/fault-event timestamps in the bc-holdover tests) need both
    # streams on the same timeline. One offset is enough for the whole
    # jumphost: CLOCK_MONOTONIC is shared system-wide, not per-process.
    local wall_and_uptime jumphost_wall jumphost_uptime epoch_offset
    wall_and_uptime=$(jumphost_ssh "date +%s.%N; cut -d' ' -f1 /proc/uptime")
    jumphost_wall=$(sed -n '1p' <<< "$wall_and_uptime")
    jumphost_uptime=$(sed -n '2p' <<< "$wall_and_uptime")
    if [ -n "$jumphost_wall" ] && [ -n "$jumphost_uptime" ]; then
        epoch_offset=$($PYTHON3 -c "print($jumphost_wall - $jumphost_uptime)")
        printf '{"epoch_offset": %s}\n' "$epoch_offset" > "$JUMPHOST_CLOCK_OFFSET_FILE"
    else
        echo "Warning: failed to determine jumphost clock offset; holdover tests needing jumphost/SUT timestamp alignment will have no data" >&2
    fi

    if [ "$TEST_MODE" = "bc" ]; then
        # downstream-master-port-filtered-time-error's verdict depends on the
        # T-BC's declared G.8273.2 compliance class: read it from the applied
        # PtpConfig's ptpSettings.complianceClass (there is no dedicated CRD
        # field for this; ptpSettings is the existing free-form escape hatch
        # already used for similar per-profile metadata, e.g. clockType).
        # CAMPAIGN_COMPLIANCE_CLASS is a fallback for when no cluster is
        # reachable, or no PtpConfig declares a class. Neither source being
        # present just means the test reports the run as inconclusive - it
        # never assumes a class.
        local compliance_class=""
        if [ -n "$LOCAL_KUBECONFIG" ]; then
            compliance_class=$(oc --kubeconfig="$LOCAL_KUBECONFIG" get ptpconfig -n "$NAMESPACE" -o json 2>/dev/null \
                | jq -r '[.items[].spec.profile[]?.ptpSettings.complianceClass? // empty] | map(select(. != "")) | first // empty')
        fi
        if [ -z "$compliance_class" ] && [ -n "$CAMPAIGN_COMPLIANCE_CLASS" ]; then
            compliance_class="$CAMPAIGN_COMPLIANCE_CLASS"
        fi
        if [ -n "$compliance_class" ]; then
            printf '{"compliance_class": "%s"}\n' "$compliance_class" > "$PTP_COMPLIANCE_CLASS_FILE"
        else
            echo "Warning: no T-BC compliance class declared (PtpConfig or CAMPAIGN_COMPLIANCE_CLASS); downstream-master-port-filtered-time-error will be inconclusive" >&2
            printf '{"compliance_class": null}\n' > "$PTP_COMPLIANCE_CLASS_FILE"
        fi
    fi

    for sut_iface in "${!JUMPHOST_PORT_MAP_ARR[@]}"; do
        local jumphost_iface="${JUMPHOST_PORT_MAP_ARR[$sut_iface]}"
        local logfile="$DATADIR/jumphost-ptp4l-${sut_iface}.log"
        local remote_cfg="/tmp/vse-sync-ptp4l-monitor-${jumphost_iface}.cfg"
        local remote_uds="/var/run/vse-sync-ptp4l-monitor-${jumphost_iface}.sock"

        # `time_stamping hardware` makes the monitor hardware-timestamp
        # against its NIC's PHC, rather than software-timestamping against
        # the jumphost's system clock. On the current lab's E825-C, all 8
        # downstream ports (across both PCI functions) share one physical
        # PHC - /dev/ptp0, the same clock ts2phc disciplines from GNSS - so
        # the measured offset is then referenced to GNSS time directly:
        # immune to both software-RX-timestamping jitter and any wander of
        # the system clock. Without this line ptp4l auto-detects a phc_index
        # of -1 on these ports and silently falls back to software
        # timestamping, which the holdover tests' measurement uncertainty
        # does not cover. Requires the wired jumphost port's NIC to expose
        # a PHC (the capture for a port without one fails with a warning).
        jumphost_ssh "cat > '$remote_cfg'" <<-EOF
			[global]
			domainNumber ${JUMPHOST_PTP_DOMAIN}
			network_transport L2
			delay_mechanism E2E
			transportSpecific 0x0
			dataset_comparison G.8275.x
			free_running 1
			time_stamping hardware
			uds_address ${remote_uds}
			EOF
        if [ $? -ne 0 ]; then
            echo "Warning: failed to write monitor config to jumphost for $sut_iface; skipping downstream capture for this port" >&2
            continue
        fi

        # Clean up any monitor instance (and its uds socket) left over from a
        # previous aborted run.
        jumphost_ssh "pkill -f 'ptp4l .*$remote_cfg' || true; rm -f '$remote_uds'" >/dev/null 2>&1

        echo "Starting downstream capture for $sut_iface on jumphost interface $jumphost_iface"
        jumphost_ssh "timeout ${DURATION_SECONDS}s ptp4l -f '$remote_cfg' -i '$jumphost_iface' -m --free_running=1 --freq_est_interval=-4 --summary_interval=-4" \
            < /dev/null > "$logfile" 2>/dev/null &
        pids+=($!)

        # Announce message capture (see downstream-announce-message-rate):
        # a free-running ptp4l monitor doesn't log a line per received
        # Announce message the way it does for Sync (Announce drives BMCA,
        # not the servo's periodic summary), so capture it directly off the
        # wire instead. The BPF filter matches PTP messageType 0x0B
        # (Announce) in the first byte of the PTP header (at Ethernet
        # offset 14), which is exact here since transportSpecific is 0x0
        # (set above) and so doesn't share that byte with the messageType
        # nibble. In "bc-holdover" mode this dump is also the holdover
        # tests' clock-class data source (see
        # vse_sync_pp.parsers.tcpdump_announce_clock_class), so it runs
        # with -vv to decode the Announce body's grandmaster
        # clockClass/clockAccuracy/offsetScaledLogVariance; the rate
        # parser only anchors each line's leading timestamp, so the extra
        # decode is harmless in "gm" mode. "bc-noise" mode uses the same
        # dump for its locked-state checks around the sweep.
        if [ "$TEST_MODE" = "gm" ] || [ "$TEST_MODE" = "bc-holdover" ] || [ "$TEST_MODE" = "bc-noise" ] || [ "$TEST_MODE" = "bc-tolerance" ]; then
            local announce_logfile="$DATADIR/jumphost-announce-${sut_iface}.log"
            echo "Starting Announce capture for $sut_iface on jumphost interface $jumphost_iface"
            jumphost_ssh "timeout ${DURATION_SECONDS}s tcpdump -i '$jumphost_iface' -nn -tt -vv 'ether proto 0x88f7 and (ether[14] & 0x0f) = 0x0b'" \
                < /dev/null > "$announce_logfile" 2>/dev/null &
            pids+=($!)
        fi

        # Delay_Req/Delay_Resp response presence (see
        # downstream-delay-request-response): captured the same way as
        # Announce, filtering on messageType 0x01 (Delay_Req) and 0x09
        # (Delay_Resp) respectively, since the jumphost is itself the
        # sole requester on this link.
        if [ "$TEST_MODE" = "gm" ]; then
            local delay_req_logfile="$DATADIR/jumphost-delay-req-${sut_iface}.log"
            local delay_resp_logfile="$DATADIR/jumphost-delay-resp-${sut_iface}.log"
            echo "Starting Delay_Req/Delay_Resp capture for $sut_iface on jumphost interface $jumphost_iface"
            jumphost_ssh "timeout ${DURATION_SECONDS}s tcpdump -i '$jumphost_iface' -nn -tt -q 'ether proto 0x88f7 and (ether[14] & 0x0f) = 0x01'" \
                < /dev/null > "$delay_req_logfile" 2>/dev/null &
            pids+=($!)
            jumphost_ssh "timeout ${DURATION_SECONDS}s tcpdump -i '$jumphost_iface' -nn -tt -q 'ether proto 0x88f7 and (ether[14] & 0x0f) = 0x09'" \
                < /dev/null > "$delay_resp_logfile" 2>/dev/null &
            pids+=($!)
        fi
    done
    if [ "${#pids[@]}" -gt 0 ]; then
        wait "${pids[@]}"
    fi
    return 0
}

collect_data(){
    pushd "$COLLECTORPATH" >/dev/null 2>&1

    echo "Collecting $DURATION of data. Please wait..."
    DATE_DURATION=$(echo $DURATION | sed 's|\([0-9][0-9]*\)s|\1 seconds|g' | sed 's|\([0-9][0-9]*\)m|\1 minutes|g'| sed 's|\([0-9][0-9]*\)d|\1 days|g')
    END_DATE=$(date --date="+$DATE_DURATION" +"%Y-%m-%d %H:%M %Z")
    echo "expected end: $END_DATE"

    # Only the primary interface needs a collector: DPLL data comes from the
    # linuxptp-daemon logs and the remaining tests analyse those logs.
    # The SyncRate collector is opt-in and only meaningful on a T-GM, which
    # is the only mode with active master ports to verify.
    COLLECTORS=all
    if [ "$TEST_MODE" = "gm" ] || [ "$TEST_MODE" = "gm-holdover" ]; then
        COLLECTORS=all,SyncRate
    fi

    declare -a collectorPids=()
    for row in $(jq -c .[] $DEVJSON); do
        if [ $(echo $row |  jq -r .primary) = true ]; then
            LOCAL_INTERFACE_NAME=$(echo $row |  jq -r .name)
            echo "Starting main collector for ${LOCAL_INTERFACE_NAME}"
            # Bounded by `timeout` as a last resort: a poller blocked on a
            # dead API connection (e.g. a transient kube-apiserver outage
            # on the SUT) can outlive --duration and stall this whole
            # pipeline. The collector has its own deadline watchdog that
            # force-exits earlier; this outer bound only catches a
            # collector that is wedged even beyond that, after which the
            # run proceeds to analysis on the partial data (see the wait
            # and the staleness check below).
            timeout $((DURATION_SECONDS + 300))s go run main.go collect --interface="$LOCAL_INTERFACE_NAME" --nodeName="$NODE_NAME" --kubeconfig="$LOCAL_KUBECONFIG" --logs-output="$PTP_DAEMON_LOGFILE" --output="$COLLECTED_DATA_FILE" --use-analyser-format --duration=$DURATION --clock-type="$COLLECT_CLOCK_TYPE" --collector="$COLLECTORS" &
            collectorPids+=($!)
        fi
    done

    if [ "$TEST_MODE" = "bc" ]; then
        detect_bc_dpll_interfaces
    fi

    local faultPid=""
    local eventLogPid=""
    local downstreamPid=""
    local noisePid=""
    if [ "$TEST_MODE" = "gm-holdover" ]; then
        inject_gnss_fault &
        faultPid=$!
        capture_cloud_event_proxy_log &
        eventLogPid=$!
    elif [ "$TEST_MODE" = "bc-holdover" ]; then
        inject_jumphost_ptp_fault &
        faultPid=$!
        capture_cloud_event_proxy_log &
        eventLogPid=$!
    fi
    if [ "$TEST_MODE" = "bc-noise" ] || [ "$TEST_MODE" = "bc-tolerance" ]; then
        run_noise_transfer_sweep &
        noisePid=$!
    fi
    if [ "$TEST_MODE" = "bc-tolerance" ]; then
        # The tolerance test checks that no CloudEvent was published during
        # the sweep (cloud-event-proxy publishes only on state changes, so
        # any event is an alarm/state change) - capture its log the same
        # way the holdover modes do for state-change-event-latency.
        capture_cloud_event_proxy_log &
        eventLogPid=$!
    fi
    if [ -n "$JUMPHOST_IP" ]; then
        capture_downstream_time_error &
        downstreamPid=$!
    fi

    echo "Waiting on collectors ${collectorPids[@]}"
    # A non-zero collector exit (watchdog force-exit on stuck pollers, or
    # the `timeout` bound above) must not abort the run: cluster-side data
    # collected up to that point is still analysed, and the staleness
    # check below makes any resulting gap visible.
    wait "${collectorPids[@]}" \
        || echo "Warning: main collector exited non-zero; analysing whatever data was captured" >&2
    if [ -n "$faultPid" ]; then
        wait "$faultPid"
    fi
    if [ -n "$eventLogPid" ]; then
        wait "$eventLogPid"
    fi
    if [ -n "$noisePid" ]; then
        wait "$noisePid"
    fi
    if [ -n "$downstreamPid" ]; then
        wait "$downstreamPid"
    fi

    # Surface cluster-side data gaps: a transient API outage on the SUT
    # can kill the collector's API-based streams part way through (the
    # jumphost captures are unaffected - they don't depend on the cluster
    # API). If a stream's last write is much older than now, the
    # DPLL/cloud-event/cpu data has a hole and the tests consuming it may
    # report "short test duration" style errors - that is the signature
    # to look for, not a SUT regression.
    local stream stream_age
    for stream in "$PTP_DAEMON_LOGFILE" "$COLLECTED_DATA_FILE" "$CLOUD_EVENT_PROXY_LOGFILE"; do
        if [ -s "$stream" ]; then
            stream_age=$(( $(date +%s) - $(stat -c %Y "$stream") ))
            if [ "$stream_age" -gt 120 ]; then
                echo "Warning: $(basename "$stream") last written ${stream_age}s ago - cluster-side data has a gap (transient API outage?); DPLL/cloud-event/CPU tests may see partial data" >&2
            fi
        fi
    done

    if [ ${DIFF_LOG} -eq 1 ]
    then
        echo "Collecting $DURATION of data using old method. Please wait..."
        go run hack/logs.go -k="$LOCAL_KUBECONFIG" -o="$LOGARTEFACTDIR/oldmethod.hack" -t="$LOGARTEFACTDIR" -d="$DURATION"
    fi
    rm -r "$LOGARTEFACTDIR" # there are potentially hundreds of MB of logfiles, we keep only the time-window we are interested in.

    popd >/dev/null 2>&1
}


add_phc_tests() {
    master_ptp_clock_dev=$(echo $1 |  jq -r .ptp_dev)
    master_interface_name=$(echo $1 | jq -r .name)

    # Add G.8272 PHC tests if mode is "gm"
    if [ "$TEST_MODE" = "gm" ]; then
        cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/G.8272/time-error-in-locked-mode/DPLL-to-PHC/PRTC-A/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
["sync/G.8272/time-error-in-locked-mode/DPLL-to-PHC/PRTC-B/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
["sync/G.8272/wander-TDEV-in-locked-mode/DPLL-to-PHC/PRTC-A/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
["sync/G.8272/wander-TDEV-in-locked-mode/DPLL-to-PHC/PRTC-B/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
["sync/G.8272/wander-MTIE-in-locked-mode/DPLL-to-PHC/PRTC-A/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
["sync/G.8272/wander-MTIE-in-locked-mode/DPLL-to-PHC/PRTC-B/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
["sync/G.8272/phc/update-rate/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
["sync/T-GM-KPI/ts2phc-offset-to-gnss/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
EOF
    fi

    # G.8273.2 DPLL-to-PHC tests for "bc" mode are added once (not per dev.json
    # card) in analyse_data(), using interfaces discovered by
    # detect_bc_dpll_interfaces(): dev.json's "cards" are the boundary clock's
    # externally-facing ports, which don't correspond to the interfaces
    # ts2phc actually reports time error for under "bc" mode.
}


analyse_data() {
    pushd "$ANALYSERPATH" >/dev/null 2>&1

    # Get primary interface name for PTP4L tests (already validated in verify_env)
    PRIMARY_INTERFACE_NAME=$(jq -r '.[] | select(.primary == true).name' $DEVJSON)
    PRIMARY_PTP_DEV=$(jq -r '.[] | select(.primary == true).ptp_dev' $DEVJSON)

    # Only process GNSS data for T-GM mode (BC doesn't use GNSS constellation tests)
    if [ "$TEST_MODE" = "gm" ]; then
        PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.demux $COLLECTED_DATA_FILE 'gnss/time-error' > $GNSS_DEMUXED_PATH
        PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.demux $COLLECTED_DATA_FILE 'ptp4l/sync-rate' > $SYNC_RATE_DEMUXED_PATH
        PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.demux $COLLECTED_DATA_FILE 'ptp4l/announce-rate' > $ANNOUNCE_RATE_DEMUXED_PATH
        PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.demux $COLLECTED_DATA_FILE 'ptp4l/delay-req' > $DELAY_REQ_DEMUXED_PATH
        PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.demux $COLLECTED_DATA_FILE 'ptp4l/delay-resp' > $DELAY_RESP_DEMUXED_PATH
    fi

    # ptp4l's CPU overhead is collected regardless of mode (the Ptp4lCPU
    # collector just samples /proc/<pid>/stat for whichever ptp4l process is
    # running), so this is demuxed unconditionally rather than gm-only like
    # the GM-port-specific streams above.
    PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.demux $COLLECTED_DATA_FILE 'ptp4l/cpu-usage' > $PTP4L_CPU_DEMUXED_PATH

    # DPLL time error data is taken from the linuxptp-daemon's own DPLL
    # monitoring logs (the DPLL netlink collector is opt-in only).
    PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.dplllog $PTP_DAEMON_LOGFILE --interface="$PRIMARY_INTERFACE_NAME" > $DPLL_DEMUXED_PATH
    PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.demux $COLLECTED_DATA_FILE 'phc/gm-settings' > $PHC_DEMUXED_PATH

    # cloud-event-proxy's log is only captured in "gm-holdover"/"bc-holdover"
    # modes (see capture_cloud_event_proxy_log), since those are the only
    # modes with state changes to produce events worth measuring - plus
    # "bc-tolerance", whose test checks that NO event was published
    # during the sweep (any event is an alarm/state change).
    if [ "$TEST_MODE" = "gm-holdover" ] || [ "$TEST_MODE" = "bc-holdover" ] || [ "$TEST_MODE" = "bc-tolerance" ]; then
        PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.cloudeventlog "$CLOUD_EVENT_PROXY_LOGFILE" > $CLOUD_EVENT_DEMUXED_PATH
    fi

    # Create test configuration based on selected mode
    cat <<EOF > $ARTEFACTDIR/testdrive_config.json
EOF

    # Add G.8272 tests if mode is "gm"
    if [ "$TEST_MODE" = "gm" ]; then
        cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/G.8272/time-error-in-locked-mode/PHC-to-SYS/RAN/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8272/time-error-in-locked-mode/Constellation-to-PHC/PRTC-A/testimpl.py", "$GNSS_DEMUXED_PATH", "$DPLL_DEMUXED_PATH", "$PTP_DAEMON_LOGFILE", "$PRIMARY_PTP_DEV", "$PRIMARY_INTERFACE_NAME"]
["sync/G.8272/time-error-in-locked-mode/Constellation-to-PHC/PRTC-B/testimpl.py", "$GNSS_DEMUXED_PATH", "$DPLL_DEMUXED_PATH", "$PTP_DAEMON_LOGFILE", "$PRIMARY_PTP_DEV", "$PRIMARY_INTERFACE_NAME"]
["sync/G.8272/time-error-in-locked-mode/Constellation-to-GNSS-receiver/PRTC-A/testimpl.py", "$GNSS_DEMUXED_PATH"]
["sync/G.8272/time-error-in-locked-mode/Constellation-to-GNSS-receiver/PRTC-B/testimpl.py", "$GNSS_DEMUXED_PATH"]
["sync/G.8272/wander-TDEV-in-locked-mode/Constellation-to-GNSS-receiver/PRTC-A/testimpl.py", "$GNSS_DEMUXED_PATH"]
["sync/G.8272/wander-TDEV-in-locked-mode/Constellation-to-GNSS-receiver/PRTC-B/testimpl.py", "$GNSS_DEMUXED_PATH"]
["sync/G.8272/wander-MTIE-in-locked-mode/Constellation-to-GNSS-receiver/PRTC-A/testimpl.py", "$GNSS_DEMUXED_PATH"]
["sync/G.8272/wander-MTIE-in-locked-mode/Constellation-to-GNSS-receiver/PRTC-B/testimpl.py", "$GNSS_DEMUXED_PATH"]
["sync/G.8272/time-error-in-locked-mode/1PPS-to-DPLL/PRTC-A/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8272/time-error-in-locked-mode/1PPS-to-DPLL/PRTC-B/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8272/wander-TDEV-in-locked-mode/1PPS-to-DPLL/PRTC-A/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8272/wander-TDEV-in-locked-mode/1PPS-to-DPLL/PRTC-B/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8272/wander-MTIE-in-locked-mode/1PPS-to-DPLL/PRTC-A/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8272/wander-MTIE-in-locked-mode/1PPS-to-DPLL/PRTC-B/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8272/phc/state-transitions/testimpl.py", "$PHC_DEMUXED_PATH"]
["sync/T-GM-KPI/clock-class-locked/testimpl.py", "$PHC_DEMUXED_PATH"]
["sync/T-GM-KPI/cpu-overhead-ptp4l/testimpl.py", "$PTP4L_CPU_DEMUXED_PATH"]
["sync/G.8275.1/sync-message-rate/testimpl.py", "$SYNC_RATE_DEMUXED_PATH"]
["sync/G.8275.1/announce-message-rate/testimpl.py", "$ANNOUNCE_RATE_DEMUXED_PATH"]
["sync/G.8275.1/delay-request-response/testimpl.py", "$DELAY_REQ_DEMUXED_PATH", "$DELAY_RESP_DEMUXED_PATH"]
EOF

        # Downstream capture tests (see capture_downstream_time_error()):
        # only present when a jumphost was configured, one PRTC-A/PRTC-B pair
        # (plus Sync/Announce message rate checks) per SUT downstream port
        # it's wired to.
        if [ -n "$JUMPHOST_IP" ]; then
            for sut_iface in "${!JUMPHOST_PORT_MAP_ARR[@]}"; do
                cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/T-GM-KPI/downstream-master-port-time-error/PRTC-A/testimpl.py", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", {"name": "$sut_iface"}]
["sync/T-GM-KPI/downstream-master-port-time-error/PRTC-B/testimpl.py", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", {"name": "$sut_iface"}]
["sync/T-GM-KPI/downstream-sync-message-rate/testimpl.py", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", {"name": "$sut_iface"}]
["sync/T-GM-KPI/downstream-announce-message-rate/testimpl.py", "$DATADIR/jumphost-announce-${sut_iface}.log", {"name": "$sut_iface"}]
["sync/T-GM-KPI/downstream-delay-request-response/testimpl.py", "$DATADIR/jumphost-delay-req-${sut_iface}.log", "$DATADIR/jumphost-delay-resp-${sut_iface}.log", {"name": "$sut_iface"}]
EOF
            done
        fi
    fi

    # Add the holdover tests if mode is "gm-holdover". These cannot be
    # combined with the regular "gm" T-GM KPI tests above: they assume an
    # uninterrupted locked window and would fail against data containing the
    # deliberate GNSS outage this mode induces.
    if [ "$TEST_MODE" = "gm-holdover" ]; then
        cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/T-GM-Holdover/holdover-entry-time/testimpl.py", "$PHC_DEMUXED_PATH", "$GNSS_FAULT_EVENT_FILE"]
["sync/T-GM-Holdover/holdover-clock-class/testimpl.py", "$PHC_DEMUXED_PATH", "$GNSS_FAULT_EVENT_FILE"]
["sync/T-GM-Holdover/holdover-time-error/testimpl.py", "$DPLL_DEMUXED_PATH", "$GNSS_FAULT_EVENT_FILE", "$GM_HARDWARE_CONFIG_FILE"]
["sync/T-GM-Holdover/holdover-performance-metrics/testimpl.py", "$DPLL_DEMUXED_PATH", "$GNSS_FAULT_EVENT_FILE"]
["sync/T-GM-Holdover/holdover-in-spec-offset/testimpl.py", "$PHC_DEMUXED_PATH", "$DPLL_DEMUXED_PATH"]
["sync/T-GM-Holdover/state-change-event-latency/testimpl.py", "$CLOUD_EVENT_DEMUXED_PATH"]
EOF

        # Externally-measured in-spec holdover offset and performance
        # metrics (see capture_downstream_time_error()): only present when a
        # jumphost was configured, one per SUT downstream port it's wired to.
        if [ -n "$JUMPHOST_IP" ]; then
            for sut_iface in "${!JUMPHOST_PORT_MAP_ARR[@]}"; do
                cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/T-GM-Holdover/holdover-in-spec-offset-external/testimpl.py", "$PHC_DEMUXED_PATH", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", "$JUMPHOST_CLOCK_OFFSET_FILE", {"name": "$sut_iface"}]
["sync/T-GM-Holdover/holdover-performance-metrics-external/testimpl.py", "$PHC_DEMUXED_PATH", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", "$JUMPHOST_CLOCK_OFFSET_FILE", "$GNSS_FAULT_EVENT_FILE", {"name": "$sut_iface"}]
EOF
            done
        fi
    fi

    # Add the holdover tests if mode is "bc-holdover". These cannot be
    # combined with the regular "bc" T-BC KPI tests above: they assume an
    # uninterrupted locked window and would fail against data containing the
    # deliberate upstream PTP outage this mode induces. Unlike T-GM holdover,
    # entry-time/clock-class come from the clockClass the T-BC announces in
    # its downstream Announce messages, captured off the wire on the jumphost
    # via tcpdump (see capture_downstream_time_error) - a T-BC's own
    # GRANDMASTER_SETTINGS_NP reflects local-GM settings, not what it is
    # relaying downstream. The external tests cross-reference that with the
    # jumphost's free-running monitor's measured (GNSS-traceable) time error
    # on the same port; holdover-time-error and holdover-performance-metrics
    # remain DPLL self-report based (see their testspec.adoc).
    if [ "$TEST_MODE" = "bc-holdover" ]; then
        local announce_log="$DATADIR/jumphost-announce-${JUMPHOST_PRIMARY_SUT_IFACE}.log"
        local monitor_log="$DATADIR/jumphost-ptp4l-${JUMPHOST_PRIMARY_SUT_IFACE}.log"
        cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/T-BC-Holdover/holdover-entry-time/testimpl.py", "$announce_log", "$monitor_log", "$JUMPHOST_CLOCK_OFFSET_FILE", "$JUMPHOST_PTP_FAULT_EVENT_FILE"]
["sync/T-BC-Holdover/holdover-clock-class/testimpl.py", "$announce_log", "$JUMPHOST_PTP_FAULT_EVENT_FILE"]
["sync/T-BC-Holdover/holdover-time-error/testimpl.py", "$DPLL_DEMUXED_PATH", "$JUMPHOST_PTP_FAULT_EVENT_FILE", "$BC_HARDWARE_CONFIG_FILE"]
["sync/T-BC-Holdover/holdover-time-error-external/testimpl.py", "$announce_log", "$monitor_log", "$JUMPHOST_CLOCK_OFFSET_FILE", "$JUMPHOST_PTP_FAULT_EVENT_FILE", "$BC_HARDWARE_CONFIG_FILE"]
["sync/T-BC-Holdover/holdover-performance-metrics/testimpl.py", "$DPLL_DEMUXED_PATH", "$JUMPHOST_PTP_FAULT_EVENT_FILE"]
["sync/T-BC-Holdover/holdover-performance-metrics-external/testimpl.py", "$announce_log", "$monitor_log", "$JUMPHOST_CLOCK_OFFSET_FILE", "$JUMPHOST_PTP_FAULT_EVENT_FILE"]
["sync/T-BC-Holdover/holdover-model-conservatism/testimpl.py", "$DPLL_DEMUXED_PATH", "$monitor_log", "$JUMPHOST_CLOCK_OFFSET_FILE", "$JUMPHOST_PTP_FAULT_EVENT_FILE"]
["sync/T-BC-Holdover/holdover-mtie/testimpl.py", "$monitor_log", "$JUMPHOST_CLOCK_OFFSET_FILE", "$JUMPHOST_PTP_FAULT_EVENT_FILE"]
["sync/T-BC-Holdover/state-change-event-latency/testimpl.py", "$CLOUD_EVENT_DEMUXED_PATH"]
["sync/T-BC-Holdover/cpu-overhead-ptp4l/testimpl.py", "$PTP4L_CPU_DEMUXED_PATH"]
EOF
    fi

    # Add the noise transfer tests if mode is "bc-noise". Like the
    # holdover modes, these cannot be combined with the regular "bc"
    # T-BC KPI tests above: the deliberate input disturbance breaks their
    # locked-window assumptions. Everything they need comes from the
    # jumphost-side captures: the Announce dump (locked-state checks
    # around the sweep), the free-running monitor log (the T-BC's measured
    # response), the wall-clock-to-monotonic offset (the sweep events are
    # wall-clock while the monitor logs CLOCK_MONOTONIC), and the sweep
    # script's own event log (the authoritative per-tone schedule).
    #
    # One PERF-TBC003 test pair per downstream port, following the bc
    # mode's downstream-master-port-* per-port pattern: each port's
    # monitor measures that port's output, and the SUT has two different
    # servo paths downstream (the primary port's PHC is disciplined
    # directly by ptp4l's PI servo, the other two via DPLL -> ts2phc),
    # so each port can yield a different transfer characteristic.
    # R1 locates the -3 dB bandwidth; R2 checks the fitted DC (passband)
    # gain against its target. The trailing {"name": ...} dict is not a
    # testimpl argument: the runner folds it into the test case's URI so
    # the report distinguishes the ports (same pattern as the T-GM-KPI
    # per-port tests).
    if [ "$TEST_MODE" = "bc-noise" ]; then
        for sut_iface in "${!JUMPHOST_PORT_MAP_ARR[@]}"; do
            cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/T-BC-KPI/noise-transfer-bandwidth/testimpl.py", "$DATADIR/jumphost-announce-${sut_iface}.log", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", "$JUMPHOST_CLOCK_OFFSET_FILE", "$DATADIR/noise-sweep.log", {"name": "$sut_iface"}]
["sync/T-BC-KPI/noise-transfer-passband-gain/testimpl.py", "$DATADIR/jumphost-announce-${sut_iface}.log", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", "$JUMPHOST_CLOCK_OFFSET_FILE", "$DATADIR/noise-sweep.log", {"name": "$sut_iface"}]
EOF
        done
    fi

    # Add the noise tolerance tests if mode is "bc-tolerance". Like the
    # other noise modes, the deliberate input disturbance breaks the
    # regular T-BC KPI tests' locked-window assumptions. Unlike them, the
    # stimulus is the G.8271.1 §7.3.1 network-limit step table
    # (NOISE_TOLERANCE_STEPS). Two tests share it: noise-tolerance
    # (PERF-TBC002-R1) and noise-tolerance-no-alarms (PERF-TBC002-R2) -
    # G.8273.2 clause 7.2.2 sets the class C PTP-input tolerance by
    # reference to that same G.8271.1 clause 7.3 network limit, so both
    # verdicts come from the one collection run. One test instance per
    # downstream port, following the bc mode's downstream-master-port-*
    # per-port pattern: each port's test independently verifies that
    # port's clock-class relay and output time error, and evidences the
    # applied stimulus against that port's measurement (the SUT has
    # different servo paths downstream, so each can behave differently).
    # The node-level criteria (servo state, BMCA reference selection,
    # cloud events) come from the same SUT daemon log and
    # cloud-event-proxy log in every per-port test. The jumphost's
    # wall-clock-to-monotonic offset file puts the downstream capture on
    # the sweep's timeline (each stimulus step is shaded in the charts).
    # The trailing {"name": ...} dict is not a testimpl argument: the
    # runner folds it into the test case's URI so the report distinguishes
    # the ports.
    if [ "$TEST_MODE" = "bc-tolerance" ]; then
        for sut_iface in "${!JUMPHOST_PORT_MAP_ARR[@]}"; do
            cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/T-BC-KPI/noise-tolerance/testimpl.py", "$PTP_DAEMON_LOGFILE", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", "$DATADIR/jumphost-announce-${sut_iface}.log", "$CLOUD_EVENT_DEMUXED_PATH", "$DATADIR/noise-sweep.log", "$JUMPHOST_CLOCK_OFFSET_FILE", {"name": "$sut_iface"}]
["sync/T-BC-KPI/noise-tolerance-no-alarms/testimpl.py", "$PTP_DAEMON_LOGFILE", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", "$DATADIR/jumphost-announce-${sut_iface}.log", "$CLOUD_EVENT_DEMUXED_PATH", "$DATADIR/noise-sweep.log", "$JUMPHOST_CLOCK_OFFSET_FILE", {"name": "$sut_iface"}]
EOF
        done
    fi

    # Add G.8273.2 tests if mode is "bc"
    if [ "$TEST_MODE" = "bc" ]; then
        # DPLL-to-PHC tests need the interfaces ts2phc actually reports time
        # error for (see detect_bc_dpll_interfaces()), not dev.json's cards.
        BC_DPLL_INTERFACE_ARGS=""
        if [ -f "$BC_DPLL_INTERFACES_FILE" ]; then
            BC_DPLL_INTERFACE_ARGS=$(jq -r '.[] | ", \"" + . + "\""' "$BC_DPLL_INTERFACES_FILE" | tr -d '\n')
        else
            echo "Warning: $BC_DPLL_INTERFACES_FILE not found; DPLL-to-PHC bc tests will fail" >&2
        fi

        # noise-tolerance's downstream output time error is reported for
        # context only (see testspec.adoc) - reuse the primary downstream
        # capture when a jumphost is configured, otherwise the test still
        # runs on the SUT's own daemon log alone.
        NOISE_TOLERANCE_DOWNSTREAM_ARG=""
        if [ -n "$JUMPHOST_IP" ]; then
            NOISE_TOLERANCE_DOWNSTREAM_ARG=", \"$DATADIR/jumphost-ptp4l-${JUMPHOST_PRIMARY_SUT_IFACE}.log\""
        fi

        cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/G.8273.2/time-error-in-locked-mode/PHC-to-SYS/RAN/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8273.2/time-error-in-locked-mode/1PPS-to-DPLL/Class-C/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8273.2/time-error-in-locked-mode/DPLL-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"$BC_DPLL_INTERFACE_ARGS]
["sync/G.8273.2/time-error-in-locked-mode/PTP4L-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8273.2/TDEV-in-locked-mode/1PPS-to-DPLL/Class-C/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8273.2/TDEV-in-locked-mode/DPLL-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"$BC_DPLL_INTERFACE_ARGS]
["sync/G.8273.2/TDEV-in-locked-mode/PTP4L-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8273.2/MTIE-for-LPF-filtered-series/1PPS-to-DPLL/Class-C/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8273.2/MTIE-for-LPF-filtered-series/DPLL-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"$BC_DPLL_INTERFACE_ARGS]
["sync/G.8273.2/MTIE-for-LPF-filtered-series/PTP4L-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8273.2/phc/state-transitions/testimpl.py", "$PHC_DEMUXED_PATH"]
["sync/T-BC-KPI/ptp4l-offset-to-grandmaster/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/T-BC-KPI/cpu-overhead-ptp4l/testimpl.py", "$PTP4L_CPU_DEMUXED_PATH"]
["sync/T-BC-KPI/noise-tolerance/testimpl.py", "$PTP_DAEMON_LOGFILE"$NOISE_TOLERANCE_DOWNSTREAM_ARG]
EOF

        # Downstream capture tests (see capture_downstream_time_error()):
        # only present when a jumphost was configured, one per SUT
        # downstream port it's wired to.
        if [ -n "$JUMPHOST_IP" ]; then
            for sut_iface in "${!JUMPHOST_PORT_MAP_ARR[@]}"; do
                cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/T-BC-KPI/downstream-master-port-time-error/testimpl.py", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", {"name": "$sut_iface"}]
["sync/T-BC-KPI/downstream-master-port-filtered-time-error/testimpl.py", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", "$PTP_COMPLIANCE_CLASS_FILE", {"name": "$sut_iface"}]
["sync/T-BC-KPI/downstream-master-port-constant-time-error/testimpl.py", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", {"name": "$sut_iface"}]
["sync/T-BC-KPI/downstream-master-port-dynamic-time-error/testimpl.py", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", {"name": "$sut_iface"}]
["sync/T-BC-KPI/downstream-master-port-high-pass-dynamic-time-error/testimpl.py", "$DATADIR/jumphost-ptp4l-${sut_iface}.log", {"name": "$sut_iface"}]
EOF
            done

            # Relative cTE and relative dTERL (cTER, dTERL - see
            # downstream-master-port-relative-constant-time-error and
            # downstream-master-port-relative-dynamic-time-error) each need
            # every PTP port's capture at once, not one capture per port -
            # registered once, outside the per-port loop above.
            CTER_PORT_ARGS=""
            for sut_iface in "${!JUMPHOST_PORT_MAP_ARR[@]}"; do
                CTER_PORT_ARGS+=", \"${sut_iface}=$DATADIR/jumphost-ptp4l-${sut_iface}.log\""
            done
            cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/T-BC-KPI/downstream-master-port-relative-constant-time-error/testimpl.py"$CTER_PORT_ARGS]
["sync/T-BC-KPI/downstream-master-port-relative-dynamic-time-error/testimpl.py"$CTER_PORT_ARGS]
EOF

            # rearrangement-transient's excursion/settling baseline needs an
            # externally measured downstream port (unlike noise-tolerance's
            # downstream capture, this one is not optional), so it only runs
            # when a jumphost is configured.
            cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/T-BC-KPI/rearrangement-transient/testimpl.py", "$PTP_DAEMON_LOGFILE", "$DATADIR/jumphost-ptp4l-${JUMPHOST_PRIMARY_SUT_IFACE}.log"]
EOF
        fi
    fi

    for row in $(jq -c .[] $DEVJSON); do
        add_phc_tests $row
    done

    env PYTHONPATH=$TDPATH:$PPPATH:$TESTCOMMONPATH $PYTHON3 -m testdrive.run --basedir="$ANALYSERPATH/tests" --imagedir="$PLOTDIR" "$BASEURL_TEST_IDS" $ARTEFACTDIR/testdrive_config.json

    popd >/dev/null 2>&1
}

create_junit() {
    # env.json is only written when env verify succeeded; env verify failures
    # are non-fatal, so the environment suite is omitted from the report.
    if [ -s $ENVJSON ]; then
        cat $ENVJSON | \
            env PYTHONPATH=$TDPATH $PYTHON3 -m testdrive.junit.create --hostname="$CLUSTER_UNDER_TEST" --baseurl-ids="$BASEURL_ENV_IDS" --baseurl-specs="$BASEURL_SPECS" --prettify "Environment" - \
            > $ENVJUNIT
    else
        rm -f $ENVJUNIT
    fi

    # Set test suite name based on test mode
    local test_suite_name
    case "$TEST_MODE" in
        "gm") test_suite_name="T-GM Tests" ;;
        "bc") test_suite_name="T-BC/T-TSC Tests" ;;
        "gm-holdover") test_suite_name="T-GM Holdover Tests" ;;
        "bc-holdover") test_suite_name="T-BC Holdover Tests" ;;
        "bc-noise") test_suite_name="T-BC Noise Tests" ;;
        "bc-tolerance") test_suite_name="T-BC Noise Tests" ;;
    esac

    cat $TESTJSON | \
        env PYTHONPATH=$TDPATH $PYTHON3 -m testdrive.junit.create --hostname="$CLUSTER_UNDER_TEST" --baseurl-ids="$BASEURL_TEST_IDS" --baseurl-specs="$BASEURL_SPECS" --prettify "$test_suite_name" - \
        > $TESTJUNIT

    # Overall PRTC-A/PRTC-B conformance verdict, derived from the G.8272
    # test results above: only applicable in T-GM mode.
    if [ "$TEST_MODE" = "gm" ]; then
        PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.conformance "$TESTJSON" --baseurl="$BASEURL_TEST_IDS" > $CONFORMANCEJSON
        if [ -s $CONFORMANCEJSON ]; then
            cat $CONFORMANCEJSON | \
                env PYTHONPATH=$TDPATH $PYTHON3 -m testdrive.junit.create --hostname="$CLUSTER_UNDER_TEST" --baseurl-ids="$BASEURL_TEST_IDS" --baseurl-specs="$BASEURL_SPECS" --prettify "PRTC Conformance" - \
                > $CONFORMANCEJUNIT
        else
            rm -f $CONFORMANCEJUNIT
        fi
    else
        rm -f $CONFORMANCEJUNIT
    fi

    env PYTHONPATH=$TDPATH $PYTHON3 -m testdrive.junit.merge --prettify $ARTEFACTDIR/*.junit > $FULLJUNIT
}

create_pdf() {

    pushd "$REPORTGENPATH" >/dev/null 2>&1

    # Set subtitle based on test mode
    local subtitle
    case "$TEST_MODE" in
        "gm") subtitle="T-GM with GNSS" ;;
        "bc") subtitle="T-BC/T-TSC" ;;
        "gm-holdover") subtitle="T-GM Holdover" ;;
        "bc-holdover") subtitle="T-BC Holdover" ;;
        "bc-noise") subtitle="T-BC Noise Transfer" ;;
        "bc-tolerance") subtitle="T-BC Noise Tolerance" ;;
    esac

    local config=$ARTEFACTDIR/reportgen_config.json
    # Suite keys must match junit testcase classname (see create_junit test_suite_name).
    cat << EOF > $config
{
    "title": "Synchronization Test Report",
    "subtitle": "$subtitle",
    "repositories": {
        "vse-sync-test.git": "$ANALYSERPATH/tests/"
    },
    "suites": {
        "Environment": {
            "repository": "vse-sync-test.git",
            "baseurl": "${BASEURL_ENV_IDS}"
        },
        "T-GM Tests": {
            "repository": "vse-sync-test.git",
            "baseurl": "${BASEURL_TEST_IDS}"
        },
        "T-BC/T-TSC Tests": {
            "repository": "vse-sync-test.git",
            "baseurl": "${BASEURL_TEST_IDS}"
        },
        "T-GM Holdover Tests": {
            "repository": "vse-sync-test.git",
            "baseurl": "${BASEURL_TEST_IDS}"
        },
        "T-BC Holdover Tests": {
            "repository": "vse-sync-test.git",
            "baseurl": "${BASEURL_TEST_IDS}"
        },
        "T-BC Noise Tests": {
            "repository": "vse-sync-test.git",
            "baseurl": "${BASEURL_TEST_IDS}"
        },
        "PRTC Conformance": {
            "repository": "vse-sync-test.git",
            "baseurl": "${BASEURL_TEST_IDS}"
        }
    }
}
EOF

    # Use the native asciidoctor toolchain when available, otherwise fall back
    # to the podman based builder (the reporting Makefile default).
    if command -v asciidoctor-pdf >/dev/null 2>&1; then
        PDF_BUILDER=native
    else
        PDF_BUILDER=podman
    fi

    make CONFIG=$config JUNIT=$FULLJUNIT OBJ=$REPORTARTEFACTDIR BUILDER=$PDF_BUILDER GIT_HASH=$(echo "$SYNCTESTCOMMIT" | head -c 8) clean

    if [ -d "$REPORTPRIVSUTGENPATH" ];
    then
        make CONFIG=$config ATTRIBUTES="allow-uri-read" JUNIT=$FULLJUNIT OBJ=$REPORTARTEFACTDIR BUILDER=$PDF_BUILDER GIT_HASH=$(echo "$SYNCTESTCOMMIT" | head -c 8) ADOC=$REPORTPRIVSUTGENPATH/doc/setup.adoc PNG=$REPORTPRIVSUTGENPATH/doc/testreport.png all
    else
        make CONFIG=$config ATTRIBUTES="allow-uri-read" JUNIT=$FULLJUNIT OBJ=$REPORTARTEFACTDIR BUILDER=$PDF_BUILDER GIT_HASH=$(echo "$SYNCTESTCOMMIT" | head -c 8) all
    fi

    mv $REPORTARTEFACTDIR/test-report.pdf $FINALREPORTPATH

    echo "Generated PDF report: $FINALREPORTPATH"

    popd >/dev/null 2>&1
}

audit_container > $DATADIR/repo_audit
if [ ! -z "$LOCAL_KUBECONFIG" ]; then
    echo "Running Collection"
    verify_env
    if [ -n "$JUMPHOST_IP" ]; then
        verify_jumphost
    fi
    collect_data
else
    echo "Skipping data collection"
fi
analyse_data > $TESTJSON
create_junit
create_pdf

# Make exit code indicate test results rather than successful completion.
if grep -Eq '(errors|failures)=\"([^0].*?)\"' $FULLJUNIT; then
    exit 1
else
    exit 0
fi
