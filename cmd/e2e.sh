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
TEST_MODE="${PTPTESTMODE:-gm}" # Options: "gm" (T-GM), "bc" (boundary clock)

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
    -m: test mode - "gm" (T-GM only), "bc" (boundary clock only) (default: gm)

If kubeconfig is not supplied then data collection is skipped:
a pre-existing dataset must be available in $DATADIR

Example usage:
    $(basename "$0") ~/kubeconfig                    # Run T-GM tests (default)
    $(basename "$0") -m gm ~/kubeconfig              # Run T-GM tests only
    $(basename "$0") -m bc ~/kubeconfig              # Run boundary clock tests only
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
    "gm"|"bc") ;;
    *) echo "Error: Invalid test mode '$TEST_MODE'. Must be 'gm' or 'bc'." >&2 && usage >&2 && exit 1 ;;
esac
shift $((OPTIND - 1))

LOCAL_KUBECONFIG="$1"

if [ ! -z $NODE_NAME ]; then
    echo "Using node name ${NODE_NAME}"
fi

echo "Test mode: $TEST_MODE"
case "$TEST_MODE" in
    "gm") echo "  Running T-GM tests only (G.8272)" ;;
    "bc") echo "  Running boundary clock tests only (G.8273.2)" ;;
esac

detect_configured_cards() {
    pushd "$COLLECTORPATH" >/dev/null 2>&1
    echo "Detecting cards configured in ptpconfig. Please wait..."
    # Save all output, separate JSON from log lines
    local tmpout="${DEVJSON}.tmp"
    local tmplog="${DEVJSON}.log"
    go run main.go detect --nodeName="$NODE_NAME" --kubeconfig="$LOCAL_KUBECONFIG" --use-analyser-format --clock-type="$TEST_MODE" > "$tmpout" 2>&1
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
    go run main.go env verify --interface="$LOCAL_INTERFACE_NAME" --nodeName="$NODE_NAME" --kubeconfig="$LOCAL_KUBECONFIG" --use-analyser-format --clock-type="$TEST_MODE" > $ENVJSONRAW 2>&1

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
    if [ "$TEST_MODE" = "gm" ]; then
        COLLECTORS=all,SyncRate
    fi

    declare -a collectorPids=()
    for row in $(jq -c .[] $DEVJSON); do
        if [ $(echo $row |  jq -r .primary) = true ]; then
            LOCAL_INTERFACE_NAME=$(echo $row |  jq -r .name)
            echo "Starting main collector for ${LOCAL_INTERFACE_NAME}"
            go run main.go collect --interface="$LOCAL_INTERFACE_NAME" --nodeName="$NODE_NAME" --kubeconfig="$LOCAL_KUBECONFIG" --logs-output="$PTP_DAEMON_LOGFILE" --output="$COLLECTED_DATA_FILE" --use-analyser-format --duration=$DURATION --clock-type="$TEST_MODE" --collector="$COLLECTORS" &
            collectorPids+=($!)
        fi
    done

    echo "Waiting on collectors ${collectorPids[@]}"
    wait "${collectorPids[@]}"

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

    # Add G.8273.2 PHC tests if mode is "bc"
    if [ "$TEST_MODE" = "bc" ]; then
        cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/G.8273.2/time-error-in-locked-mode/DPLL-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
["sync/G.8273.2/TDEV-in-locked-mode/DPLL-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
["sync/G.8273.2/MTIE-for-LPF-filtered-series/DPLL-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE", "$master_ptp_clock_dev", "$master_interface_name", $1]
EOF
    fi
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
        PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.demux $COLLECTED_DATA_FILE 'ptp4l/cpu-usage' > $PTP4L_CPU_DEMUXED_PATH
    fi

    # DPLL time error data is taken from the linuxptp-daemon's own DPLL
    # monitoring logs (the DPLL netlink collector is opt-in only).
    PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.dplllog $PTP_DAEMON_LOGFILE --interface="$PRIMARY_INTERFACE_NAME" > $DPLL_DEMUXED_PATH
    PYTHONPATH=$PPPATH $PYTHON3 -m vse_sync_pp.demux $COLLECTED_DATA_FILE 'phc/gm-settings' > $PHC_DEMUXED_PATH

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
    fi

    # Add G.8273.2 tests if mode is "bc"
    if [ "$TEST_MODE" = "bc" ]; then
        cat <<EOF >> $ARTEFACTDIR/testdrive_config.json
["sync/G.8273.2/time-error-in-locked-mode/PHC-to-SYS/RAN/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8273.2/time-error-in-locked-mode/1PPS-to-DPLL/Class-C/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8273.2/time-error-in-locked-mode/DPLL-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8273.2/time-error-in-locked-mode/PTP4L-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8273.2/TDEV-in-locked-mode/1PPS-to-DPLL/Class-C/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8273.2/TDEV-in-locked-mode/PTP4L-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8273.2/MTIE-for-LPF-filtered-series/1PPS-to-DPLL/Class-C/testimpl.py", "$DPLL_DEMUXED_PATH"]
["sync/G.8273.2/MTIE-for-LPF-filtered-series/DPLL-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8273.2/MTIE-for-LPF-filtered-series/PTP4L-to-PHC/Class-C/testimpl.py", "$PTP_DAEMON_LOGFILE"]
["sync/G.8273.2/phc/state-transitions/testimpl.py", "$PHC_DEMUXED_PATH"]
EOF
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
