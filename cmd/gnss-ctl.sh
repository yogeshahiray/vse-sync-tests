#!/bin/bash

### SPDX-License-Identifier: GPL-2.0-or-later

# Turn GNSS reception on or off on a T-GM's u-blox receiver, or report its
# current status. Uses the same fault-injection mechanism as cmd/e2e.sh's
# gm-holdover test mode: CFG-NAVSPG-INFIL_NCNOTHRS on the RAM config layer.

set -euo pipefail

NAMESPACE=openshift-ptp
CONTAINER=linuxptp-daemon-container
ITEM=CFG-NAVSPG-INFIL_NCNOTHRS
ENABLE_VALUE=0
DISABLE_VALUE=50
PROTVER=29.20
VERIFY_ATTEMPTS=10
VERIFY_INTERVAL=1

usage() {
    cat - <<EOF
Usage: $(basename "$0") <kubeconfig> [on|off]

Arguments:
    kubeconfig: path to the kubeconfig to use
    action:     "on" to enable GNSS, "off" to disable it (fault injection).
                If omitted, print the current GNSS status and exit.

Disabling sets $ITEM to $DISABLE_VALUE (RAM layer only); enabling resets it
to $ENABLE_VALUE. After taking an action, this script polls the receiver's
NAV-STATUS gpsFix to confirm the action actually took effect, not just that
the config write was accepted.

Prints PASS and exits 0 on success (including a status-only query that
successfully reads the GNSS state). Prints FAIL and exits 1 otherwise.
EOF
}

KUBECONFIG_PATH="${1:-}"
ACTION="${2:-}"

if [ -z "$KUBECONFIG_PATH" ]; then
    usage >&2
    exit 1
fi

if [ -n "$ACTION" ] && [ "$ACTION" != "on" ] && [ "$ACTION" != "off" ]; then
    echo "Error: action must be 'on' or 'off'" >&2
    usage >&2
    exit 1
fi

find_pod() {
    oc --kubeconfig="$KUBECONFIG_PATH" get pods -n "$NAMESPACE" \
        -o jsonpath='{.items[*].metadata.name}' 2>/dev/null \
        | tr ' ' '\n' | grep '^linuxptp-daemon-' | head -1
}

pod_exec() {
    oc --kubeconfig="$KUBECONFIG_PATH" exec -n "$NAMESPACE" "$POD" -c "$CONTAINER" -- "$@"
}

# Returns the live (RAM-layer) value of $ITEM
gnss_item_value() {
    local output
    output=$(pod_exec ubxtool -P "$PROTVER" -w 2 -v 3 -g "$ITEM",0 2>/dev/null) || return 1
    echo "$output" | grep -A1 "layers (ram)" | grep -oE 'val [0-9]+' | tail -1 | awk '{print $2}'
}

# Returns the live gpsFix value from NAV-STATUS
gnss_fix() {
    local output
    output=$(pod_exec ubxtool -w 2 -p NAV-STATUS 2>/dev/null) || return 1
    echo "$output" | grep -oE 'gpsFix [0-9]+' | tail -1 | awk '{print $2}'
}

status_of() {
    # $1: $ITEM value -> "on" or "off"
    if [ "$1" = "$ENABLE_VALUE" ]; then
        echo "on"
    else
        echo "off"
    fi
}

POD=$(find_pod)
if [ -z "$POD" ]; then
    echo "Error: could not find a linuxptp-daemon pod in namespace $NAMESPACE" >&2
    echo "FAIL"
    exit 1
fi

CURRENT_VALUE=$(gnss_item_value) || CURRENT_VALUE=""
if [ -z "$CURRENT_VALUE" ]; then
    echo "Error: could not read GNSS status ($ITEM) from $POD" >&2
    echo "FAIL"
    exit 1
fi
CURRENT_STATUS=$(status_of "$CURRENT_VALUE")
CURRENT_FIX=$(gnss_fix) || CURRENT_FIX="?"
echo "GNSS is currently: $CURRENT_STATUS ($ITEM=$CURRENT_VALUE, gpsFix=$CURRENT_FIX) on $POD"

if [ -z "$ACTION" ]; then
    echo "PASS"
    exit 0
fi

if [ "$CURRENT_STATUS" = "$ACTION" ]; then
    echo "GNSS is already $ACTION - no action needed"
    echo "PASS"
    exit 0
fi

if [ "$ACTION" = "on" ]; then
    TARGET_VALUE=$ENABLE_VALUE
else
    TARGET_VALUE=$DISABLE_VALUE
fi

echo "Setting GNSS $ACTION ($ITEM=$TARGET_VALUE) on $POD..."
if ! pod_exec ubxtool -P "$PROTVER" -w 1 -v 3 -z "$ITEM,$TARGET_VALUE,1" >/dev/null 2>&1; then
    echo "Error: failed to set $ITEM on $POD" >&2
    echo "FAIL"
    exit 1
fi

NEW_VALUE=$(gnss_item_value) || NEW_VALUE=""
if [ "$NEW_VALUE" != "$TARGET_VALUE" ]; then
    echo "Error: expected $ITEM=$TARGET_VALUE but read back '$NEW_VALUE'" >&2
    echo "FAIL"
    exit 1
fi

# Confirm the receiver's actual fix status reflects the change, not just
# that the config write was accepted.
echo "Waiting for gpsFix to reflect GNSS $ACTION..."
attempt=0
while [ "$attempt" -lt "$VERIFY_ATTEMPTS" ]; do
    FIX=$(gnss_fix) || FIX=""
    if [ "$ACTION" = "off" ] && [ "$FIX" = "0" ]; then
        break
    fi
    if [ "$ACTION" = "on" ] && [ -n "$FIX" ] && [ "$FIX" != "0" ]; then
        break
    fi
    attempt=$((attempt + 1))
    sleep "$VERIFY_INTERVAL"
done

if [ "$attempt" -ge "$VERIFY_ATTEMPTS" ]; then
    echo "Error: gpsFix did not reflect GNSS $ACTION after ${VERIFY_ATTEMPTS}s (last gpsFix=$FIX)" >&2
    echo "FAIL"
    exit 1
fi

echo "GNSS is now: $ACTION ($ITEM=$NEW_VALUE, gpsFix=$FIX)"
echo "PASS"
exit 0
