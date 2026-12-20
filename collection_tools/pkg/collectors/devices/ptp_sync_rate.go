// SPDX-License-Identifier: GPL-2.0-or-later

package devices

import (
	"errors"
	"fmt"
	"regexp"
	"strconv"
	"strings"

	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/callbacks"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/clients"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/utils"
)

const (
	ptp4lConfigPath = "/var/run/ptp4l.0.config"
	ptp4lSocketPath = "/var/run/ptp4l.0.socket"
	syncMessageID   = "ptp4l/sync-rate"

	// ethernetHeaderLen is the length, in bytes, of an untagged (no VLAN)
	// Ethernet II header: destination MAC, source MAC, ethertype.
	ethernetHeaderLen = 14
	// sequenceIDOffset is the byte offset of the PTPv2 sequenceId field
	// within the PTP common header, relative to the start of the Ethernet
	// frame, assuming no VLAN tag.
	sequenceIDOffset = ethernetHeaderLen + 30
	minFrameBytes    = sequenceIDOffset + 2

	carrierFieldCount = 2
)

// SyncMessageSample is one observed PTP Sync message, captured on a master port.
type SyncMessageSample struct {
	Timestamp float64
	Interface string
	Port      int
	Seq       int
}

// GetAnalyserFormat returns the json expected by the analysers
func (s *SyncMessageSample) GetAnalyserFormat() ([]*callbacks.AnalyserFormatType, error) {
	formatted := callbacks.AnalyserFormatType{
		ID:   syncMessageID,
		Data: []any{s.Timestamp, s.Interface, s.Port, s.Seq},
	}

	return []*callbacks.AnalyserFormatType{&formatted}, nil
}

// SyncRateCapture is a batch of Sync message samples collected across one or
// more master ports.
type SyncRateCapture struct {
	Samples []*SyncMessageSample
}

// GetAnalyserFormat returns the json expected by the analysers, one entry
// per captured Sync message.
func (c *SyncRateCapture) GetAnalyserFormat() ([]*callbacks.AnalyserFormatType, error) {
	formatted := make([]*callbacks.AnalyserFormatType, 0, len(c.Samples))

	for _, sample := range c.Samples {
		entries, err := sample.GetAnalyserFormat()
		if err != nil {
			return nil, err
		}

		formatted = append(formatted, entries...)
	}

	return formatted, nil
}

var ifaceSectionRegexp = regexp.MustCompile(`(?m)^\[(\S+)\]\s*$`)

// DiscoverMasterPorts returns the interfaces configured as PTP ports in the
// running ptp4l configuration, in port-number order (1-indexed, matching the
// order pmc reports port identities in).
func DiscoverMasterPorts(ctx clients.ExecContext) ([]string, error) {
	stdout, stderr, err := ctx.ExecCommand([]string{"cat", ptp4lConfigPath})
	if err != nil {
		return nil, fmt.Errorf("failed to read ptp4l config: %w (stderr: %s)", err, stderr)
	}

	interfaces := make([]string, 0)

	for _, match := range ifaceSectionRegexp.FindAllStringSubmatch(stdout, -1) {
		name := match[1]
		if name == "global" {
			continue
		}

		interfaces = append(interfaces, name)
	}

	if len(interfaces) == 0 {
		return nil, fmt.Errorf("no PTP port interfaces found in %s", ptp4lConfigPath)
	}

	return interfaces, nil
}

// portDataSetRegexp matches one port's block in `pmc ... GET PORT_DATA_SET`
// output. pmc indents every response line with at least one leading tab
// (two for the fields under the per-port header), and trails the header
// line with a stray space before the newline.
var portDataSetRegexp = regexp.MustCompile(
	`(?m)^[ \t]*\S+-(\d+)\s+seq\s+\d+\s+RESPONSE MANAGEMENT PORT_DATA_SET[ \t]*\n` +
		`\s*portIdentity\s+\S+\n` +
		`\s*portState\s+(\S+)`,
)

// GetPortStates returns the portState (e.g. MASTER, FAULTY, LISTENING)
// reported by pmc for every port, keyed by the port number.
func GetPortStates(ctx clients.ExecContext) (map[int]string, error) {
	stdout, stderr, err := ctx.ExecCommand([]string{
		"pmc", "-u", "-b", "0", "-d", "24", "-s", ptp4lSocketPath, "GET PORT_DATA_SET",
	})
	if err != nil {
		return nil, fmt.Errorf("failed to query pmc port data set: %w (stderr: %s)", err, stderr)
	}

	states := make(map[int]string)

	for _, match := range portDataSetRegexp.FindAllStringSubmatch(stdout, -1) {
		portNum, convErr := strconv.Atoi(match[1])
		if convErr != nil {
			continue
		}

		states[portNum] = match[2]
	}

	if len(states) == 0 {
		return nil, fmt.Errorf("no port states found in pmc output: %s", stdout)
	}

	return states, nil
}

// GetCarrierStates returns the link-carrier state (true == up) of every
// named interface, read directly from sysfs.
func GetCarrierStates(ctx clients.ExecContext, interfaces []string) (map[string]bool, error) {
	script := strings.Builder{}
	for _, iface := range interfaces {
		fmt.Fprintf(&script, "echo %s $(cat /sys/class/net/%s/carrier 2>/dev/null)\n", iface, iface)
	}

	stdout, stderr, err := ctx.ExecCommand([]string{"sh", "-c", script.String()})
	if err != nil {
		return nil, fmt.Errorf("failed to read carrier state: %w (stderr: %s)", err, stderr)
	}

	states := make(map[string]bool)

	for _, line := range strings.Split(strings.TrimSpace(stdout), "\n") {
		fields := strings.Fields(line)
		if len(fields) != carrierFieldCount {
			continue
		}

		states[fields[0]] = fields[1] == "1"
	}

	return states, nil
}

// DiscoverLiveMasterPorts returns the interfaces that are both link-up and
// actively acting as a PTP master, along with their 1-indexed ptp4l port
// number. A port is only considered a genuine active master when both
// signals agree: carrier state alone can miss ptp4l falsely reporting
// MASTER on a port whose link is actually down.
func DiscoverLiveMasterPorts(ctx clients.ExecContext) (map[string]int, error) {
	interfaces, err := DiscoverMasterPorts(ctx)
	if err != nil {
		return nil, err
	}

	portStates, err := GetPortStates(ctx)
	if err != nil {
		return nil, err
	}

	carrierStates, err := GetCarrierStates(ctx, interfaces)
	if err != nil {
		return nil, err
	}

	live := make(map[string]int)

	for i, iface := range interfaces {
		portNum := i + 1

		if portStates[portNum] != "MASTER" {
			continue
		}

		if !carrierStates[iface] {
			continue
		}

		live[iface] = portNum
	}

	if len(live) == 0 {
		return nil, utils.NewRequirementsNotMetError(
			errors.New("no active (carrier up, portState MASTER) PTP master ports found"),
		)
	}

	return live, nil
}

func syncCaptureFile(iface string) string {
	return fmt.Sprintf("/tmp/sync-rate-%s.cap", iface)
}

// StartSyncCapture launches a detached tcpdump process in the capture
// context, capturing PTP Sync messages (messageType 0) on iface to a text
// file for the lifetime of the pod. It does not block for the capture
// duration: harvest progress with HarvestSyncCapture and stop with
// StopSyncCapture.
func StartSyncCapture(ctx clients.ExecContext, iface string) error {
	captureFile := syncCaptureFile(iface)

	// -Q out: capture only the actual egress transmission. Without this,
	// the kernel can loop a locally-sent multicast frame back onto the
	// same interface's receive path, and tcpdump (default direction
	// inout) reports it a second time, doubling the apparent Sync rate.
	cmd := fmt.Sprintf(
		"rm -f %s; setsid tcpdump -i %s -nn -tt -xx -U -Q out "+
			"'ether proto 0x88f7 and ether[14] & 0xf = 0' "+
			"> %s 2>/dev/null < /dev/null &",
		captureFile, iface, captureFile,
	)

	_, stderr, err := ctx.ExecCommand([]string{"sh", "-c", cmd})
	if err != nil {
		return fmt.Errorf("failed to start sync capture on %s: %w (stderr: %s)", iface, err, stderr)
	}

	return nil
}

// StopSyncCapture stops the detached tcpdump process started by
// StartSyncCapture for iface.
func StopSyncCapture(ctx clients.ExecContext, iface string) error {
	_, stderr, err := ctx.ExecCommand([]string{"sh", "-c", fmt.Sprintf("pkill -f 'tcpdump -i %s '", iface)})
	if err != nil {
		return fmt.Errorf("failed to stop sync capture on %s: %w (stderr: %s)", iface, err, stderr)
	}

	return nil
}

type tcpdumpPacket struct {
	timestamp float64
	hexBytes  []byte
}

var hexLineRegexp = regexp.MustCompile(`^\s*0x[0-9a-fA-F]+:\s+((?:[0-9a-fA-F]{2,4}\s*)+)$`)

// parseTCPDumpHexOutput parses the output of `tcpdump -tt -xx`: each packet
// is one timestamp header line followed by one or more indented hex dump
// lines.
func parseTCPDumpHexOutput(output string) []tcpdumpPacket {
	packets := make([]tcpdumpPacket, 0)

	var current *tcpdumpPacket

	for _, line := range strings.Split(output, "\n") {
		if hexMatch := hexLineRegexp.FindStringSubmatch(line); hexMatch != nil {
			if current == nil {
				continue
			}

			current.hexBytes = append(current.hexBytes, decodeHexGroups(hexMatch[1])...)

			continue
		}

		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}

		timestamp, err := strconv.ParseFloat(fields[0], 64)
		if err != nil {
			continue
		}

		if current != nil {
			packets = append(packets, *current)
		}

		current = &tcpdumpPacket{timestamp: timestamp, hexBytes: make([]byte, 0, minFrameBytes)}
	}

	if current != nil {
		packets = append(packets, *current)
	}

	return packets
}

func decodeHexGroups(groups string) []byte {
	hexDigits := strings.ReplaceAll(groups, " ", "")

	decoded := make([]byte, 0, len(hexDigits)/2) //nolint:mnd // 2 hex digits per byte

	for i := 0; i+1 < len(hexDigits); i += 2 {
		value, err := strconv.ParseUint(hexDigits[i:i+2], 16, 8) //nolint:mnd // one byte
		if err != nil {
			return decoded
		}

		decoded = append(decoded, byte(value))
	}

	return decoded
}

// parseSyncSequenceID extracts the PTP sequenceId field from a captured
// Ethernet frame, assuming an untagged (no VLAN) L2 PTP Sync message.
func parseSyncSequenceID(frame []byte) (int, bool) {
	if len(frame) < minFrameBytes {
		return 0, false
	}

	return int(frame[sequenceIDOffset])<<8 | int(frame[sequenceIDOffset+1]), true //nolint:mnd // byte shift
}

// HarvestSyncCapture reads everything captured so far for iface and returns
// the Sync message samples found after skipping the first `skip` packets
// (allowing the caller to avoid re-emitting samples already harvested).
func HarvestSyncCapture(ctx clients.ExecContext, iface string, port, skip int) ([]*SyncMessageSample, error) {
	stdout, stderr, err := ctx.ExecCommand([]string{"cat", syncCaptureFile(iface)})
	if err != nil {
		return nil, fmt.Errorf("failed to harvest sync capture on %s: %w (stderr: %s)", iface, err, stderr)
	}

	packets := parseTCPDumpHexOutput(stdout)
	if skip >= len(packets) {
		return nil, nil
	}

	packets = packets[skip:]
	samples := make([]*SyncMessageSample, 0, len(packets))

	for _, pkt := range packets {
		seq, ok := parseSyncSequenceID(pkt.hexBytes)
		if !ok {
			continue
		}

		samples = append(samples, &SyncMessageSample{
			Timestamp: pkt.timestamp,
			Interface: iface,
			Port:      port,
			Seq:       seq,
		})
	}

	return samples, nil
}
