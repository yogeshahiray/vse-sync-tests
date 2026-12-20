// SPDX-License-Identifier: GPL-2.0-or-later

package devices

import (
	"encoding/binary"
	"errors"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/callbacks"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/clients"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/utils"
)

const (
	ptp4lConfigPath    = "/var/run/ptp4l.0.config"
	ptp4lSocketPath    = "/var/run/ptp4l.0.socket"
	syncMessageID      = "ptp4l/sync-rate"
	announceMessageID  = "ptp4l/announce-rate"
	delayReqMessageID  = "ptp4l/delay-req"
	delayRespMessageID = "ptp4l/delay-resp"

	// captureStopGrace gives tcpdump a moment to flush its final
	// packets-dropped summary line to stderr after being signalled to stop.
	captureStopGrace = 500 * time.Millisecond

	// ethernetHeaderLen is the length, in bytes, of an untagged (no VLAN)
	// Ethernet II header: destination MAC, source MAC, ethertype.
	ethernetHeaderLen = 14
	// messageTypeOffset is the byte offset of the PTPv2
	// messageType/transportSpecific field (the low nibble is messageType),
	// relative to the start of the Ethernet frame, assuming no VLAN tag.
	messageTypeOffset = ethernetHeaderLen
	// sourcePortIdentityOffset is the byte offset of the PTPv2
	// sourcePortIdentity field (clockIdentity + portNumber) within the PTP
	// common header, relative to the start of the Ethernet frame, assuming
	// no VLAN tag. Present in every PTP message type, since it is part of
	// the common header; for a Delay_Req this identifies the requester.
	sourcePortIdentityOffset = ethernetHeaderLen + 20
	// sequenceIDOffset is the byte offset of the PTPv2 sequenceId field
	// within the PTP common header, relative to the start of the Ethernet
	// frame, assuming no VLAN tag. This offset is the same for every PTP
	// message type, since sequenceId is part of the common header.
	sequenceIDOffset = ethernetHeaderLen + 30
	minFrameBytes    = sequenceIDOffset + 2
	// requestingPortIdentityOffset is the byte offset of the
	// requestingPortIdentity field carried in a Delay_Resp message body
	// (after the common header and the 10-byte receiveTimestamp), echoing
	// the sourcePortIdentity of the Delay_Req it answers.
	requestingPortIdentityOffset = ethernetHeaderLen + 44
	// portIdentityLen is the byte length of a PTP PortIdentity:
	// clockIdentity (8 bytes) + portNumber (2 bytes).
	portIdentityLen = 10

	ptpMessageTypeSync      = 0x0
	ptpMessageTypeDelayReq  = 0x1
	ptpMessageTypeAnnounce  = 0xB
	ptpMessageTypeDelayResp = 0x9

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

// AnnounceMessageSample is one observed PTP Announce message, captured on a
// master port.
type AnnounceMessageSample struct {
	Timestamp float64
	Interface string
	Port      int
	Seq       int
}

// GetAnalyserFormat returns the json expected by the analysers
func (s *AnnounceMessageSample) GetAnalyserFormat() ([]*callbacks.AnalyserFormatType, error) {
	formatted := callbacks.AnalyserFormatType{
		ID:   announceMessageID,
		Data: []any{s.Timestamp, s.Interface, s.Port, s.Seq},
	}

	return []*callbacks.AnalyserFormatType{&formatted}, nil
}

// DelayReqSample is one observed PTP Delay_Req message, captured on a
// master port. Requester identifies the sending client as
// "<clockIdentity hex>-<portNumber>", read from the message's
// sourcePortIdentity field.
type DelayReqSample struct {
	Timestamp float64
	Interface string
	Port      int
	Seq       int
	Requester string
}

// GetAnalyserFormat returns the json expected by the analysers
func (s *DelayReqSample) GetAnalyserFormat() ([]*callbacks.AnalyserFormatType, error) {
	formatted := callbacks.AnalyserFormatType{
		ID:   delayReqMessageID,
		Data: []any{s.Timestamp, s.Interface, s.Port, s.Seq, s.Requester},
	}

	return []*callbacks.AnalyserFormatType{&formatted}, nil
}

// DelayRespSample is one observed PTP Delay_Resp message, captured on a
// master port. Requester identifies the client the response answers, as
// "<clockIdentity hex>-<portNumber>", read from the message's
// requestingPortIdentity field (which echoes the originating Delay_Req's
// sourcePortIdentity).
type DelayRespSample struct {
	Timestamp float64
	Interface string
	Port      int
	Seq       int
	Requester string
}

// GetAnalyserFormat returns the json expected by the analysers
func (s *DelayRespSample) GetAnalyserFormat() ([]*callbacks.AnalyserFormatType, error) {
	formatted := callbacks.AnalyserFormatType{
		ID:   delayRespMessageID,
		Data: []any{s.Timestamp, s.Interface, s.Port, s.Seq, s.Requester},
	}

	return []*callbacks.AnalyserFormatType{&formatted}, nil
}

// SyncRateCapture is a batch of Sync, Announce, Delay_Req and Delay_Resp
// message samples collected across one or more master ports.
type SyncRateCapture struct {
	SyncSamples      []*SyncMessageSample
	AnnounceSamples  []*AnnounceMessageSample
	DelayReqSamples  []*DelayReqSample
	DelayRespSamples []*DelayRespSample
}

// GetAnalyserFormat returns the json expected by the analysers, one entry
// per captured message.
func (c *SyncRateCapture) GetAnalyserFormat() ([]*callbacks.AnalyserFormatType, error) {
	formatted := make(
		[]*callbacks.AnalyserFormatType, 0,
		len(c.SyncSamples)+len(c.AnnounceSamples)+len(c.DelayReqSamples)+len(c.DelayRespSamples),
	)

	for _, sample := range c.SyncSamples {
		entries, err := sample.GetAnalyserFormat()
		if err != nil {
			return nil, err
		}

		formatted = append(formatted, entries...)
	}

	for _, sample := range c.AnnounceSamples {
		entries, err := sample.GetAnalyserFormat()
		if err != nil {
			return nil, err
		}

		formatted = append(formatted, entries...)
	}

	for _, sample := range c.DelayReqSamples {
		entries, err := sample.GetAnalyserFormat()
		if err != nil {
			return nil, err
		}

		formatted = append(formatted, entries...)
	}

	for _, sample := range c.DelayRespSamples {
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

// captureOutFilePath/captureOutStderrPath are the pcap/diagnostics files for
// the egress-direction capture (Sync, Announce, Delay_Resp: all transmitted
// by this node).
func captureOutFilePath(iface string) string {
	return fmt.Sprintf("/tmp/ptp-rate-%s-out.cap", iface)
}

func captureOutStderrPath(iface string) string {
	return fmt.Sprintf("/tmp/ptp-rate-%s-out.err", iface)
}

// captureInFilePath/captureInStderrPath are the pcap/diagnostics files for
// the ingress-direction capture (Delay_Req: sent by a downstream client, so
// it can only ever be observed arriving, never transmitted by this node).
func captureInFilePath(iface string) string {
	return fmt.Sprintf("/tmp/ptp-rate-%s-in.cap", iface)
}

func captureInStderrPath(iface string) string {
	return fmt.Sprintf("/tmp/ptp-rate-%s-in.err", iface)
}

// captureBufferKiB is tcpdump's -B (kernel capture ring buffer) size. A
// generous buffer gives tcpdump headroom to absorb bursts without the
// kernel silently dropping packets.
const captureBufferKiB = 65536

// StartCapture launches two detached tcpdump processes in the capture
// context for iface, writing raw pcap to disk for the lifetime of the pod.
// It does not block for the capture duration: harvest progress with
// HarvestCapture and stop with StopCapture.
//
// Two processes, split by capture direction, are needed because Delay_Req
// arrives from a downstream client (so it can only be seen ingress) while
// Sync, Announce and Delay_Resp are all transmitted by this node (so they
// must be captured egress-only): the kernel can loop a locally-transmitted
// multicast frame back onto the same interface's receive path, and tcpdump
// (direction inout) would report it a second time, doubling the apparent
// rate. A single -Q flag can't apply a different direction per message
// type, hence two filtered processes instead of one.
func StartCapture(ctx clients.ExecContext, iface string) error {
	outFile := captureOutFilePath(iface)
	outErrFile := captureOutStderrPath(iface)
	inFile := captureInFilePath(iface)
	inErrFile := captureInStderrPath(iface)

	// -w writes raw pcap records straight to disk instead of formatting a
	// hex dump of every packet: with several message types captured across
	// several interfaces in one pod, that per-packet text formatting was
	// CPU-expensive enough to fall behind the incoming rate and drop
	// packets even with a large -B buffer, since the buffer only absorbs
	// bursts, not a sustained formatting shortfall.
	cmd := fmt.Sprintf(
		"rm -f %s %s %s %s; "+
			"setsid tcpdump -i %s -U -Q out -B %d -w %s "+
			"'ether proto 0x88f7 and (ether[14] & 0xf = 0 or ether[14] & 0xf = 0xb or ether[14] & 0xf = 0x9)' "+
			"> /dev/null 2>%s < /dev/null & "+
			"setsid tcpdump -i %s -U -Q in -B %d -w %s "+
			"'ether proto 0x88f7 and ether[14] & 0xf = 0x1' "+
			"> /dev/null 2>%s < /dev/null &",
		outFile, outErrFile, inFile, inErrFile,
		iface, captureBufferKiB, outFile, outErrFile,
		iface, captureBufferKiB, inFile, inErrFile,
	)

	_, stderr, err := ctx.ExecCommand([]string{"sh", "-c", cmd})
	if err != nil {
		return fmt.Errorf("failed to start capture on %s: %w (stderr: %s)", iface, err, stderr)
	}

	return nil
}

// StopCapture stops the detached tcpdump processes started by StartCapture
// for iface and returns their combined final packet-drop summary (stderr),
// logged by the caller for diagnostics: a non-zero drop count means the
// configured captureBufferKiB is still too small for the observed traffic.
func StopCapture(ctx clients.ExecContext, iface string) (string, error) {
	// Both the "out" and "in" direction tcpdump processes for this
	// interface share the "tcpdump -i <iface> " prefix, so one pattern
	// stops both.
	_, stderr, err := ctx.ExecCommand([]string{"sh", "-c", fmt.Sprintf("pkill -f 'tcpdump -i %s '", iface)})
	if err != nil {
		return "", fmt.Errorf("failed to stop capture on %s: %w (stderr: %s)", iface, err, stderr)
	}

	// tcpdump needs a moment to flush its summary line after receiving the
	// termination signal.
	time.Sleep(captureStopGrace)

	outSummary, _, outErr := ctx.ExecCommand([]string{"cat", captureOutStderrPath(iface)})
	inSummary, _, inErr := ctx.ExecCommand([]string{"cat", captureInStderrPath(iface)})

	if outErr != nil && inErr != nil {
		return "", nil //nolint:nilerr // best-effort diagnostics only
	}

	return fmt.Sprintf("out: %s\nin: %s", outSummary, inSummary), nil
}

var droppedPacketsRegexp = regexp.MustCompile(`(\d+)\s+packets dropped by kernel`)

// ParseDroppedPacketCount extracts the "N packets dropped by kernel" count
// from a tcpdump exit summary, returning 0 if the summary doesn't contain
// one (e.g. it is empty, or tcpdump didn't have time to flush it).
func ParseDroppedPacketCount(summary string) int {
	match := droppedPacketsRegexp.FindStringSubmatch(summary)
	if match == nil {
		return 0
	}

	count, err := strconv.Atoi(match[1])
	if err != nil {
		return 0
	}

	return count
}

type tcpdumpPacket struct {
	timestamp float64
	frame     []byte
}

const (
	// pcapGlobalHeaderLen is the size, in bytes, of the classic pcap file
	// global header (magic, version, timezone, sigfigs, snaplen, linktype).
	pcapGlobalHeaderLen = 24
	// pcapRecordHeaderLen is the size, in bytes, of the per-packet record
	// header (ts_sec, ts_usec, incl_len, orig_len) preceding each frame.
	pcapRecordHeaderLen   = 16
	microsecondsPerSecond = 1e6
)

// parsePcapPackets parses the body of a classic (microsecond-resolution,
// little-endian) pcap file as written by `tcpdump -w`. tcpdump on Linux
// always writes in this format, so byte order and timestamp precision are
// not auto-detected from the file's magic number. A trailing record that
// hasn't been fully flushed to disk yet (header or payload cut short) is
// left unparsed rather than erroring, since HarvestCapture reads a capture
// file tcpdump may still be actively writing to: it will be picked up
// complete on a later call.
func parsePcapPackets(data []byte) []tcpdumpPacket {
	packets := make([]tcpdumpPacket, 0)

	if len(data) < pcapGlobalHeaderLen {
		return packets
	}

	offset := pcapGlobalHeaderLen
	for offset+pcapRecordHeaderLen <= len(data) {
		tsSec := binary.LittleEndian.Uint32(data[offset : offset+4])      //nolint:mnd // record header field widths
		tsUsec := binary.LittleEndian.Uint32(data[offset+4 : offset+8])   //nolint:mnd // record header field widths
		inclLen := binary.LittleEndian.Uint32(data[offset+8 : offset+12]) //nolint:mnd // record header field widths
		offset += pcapRecordHeaderLen

		if offset+int(inclLen) > len(data) {
			break
		}

		frame := data[offset : offset+int(inclLen)]
		offset += int(inclLen)

		packets = append(packets, tcpdumpPacket{
			timestamp: float64(tsSec) + float64(tsUsec)/microsecondsPerSecond,
			frame:     frame,
		})
	}

	return packets
}

// parsePTPMessage extracts the PTP messageType and sequenceId fields from a
// captured Ethernet frame, assuming an untagged (no VLAN) L2 PTP message.
func parsePTPMessage(frame []byte) (messageType, seq int, ok bool) {
	if len(frame) < minFrameBytes {
		return 0, 0, false
	}

	messageType = int(frame[messageTypeOffset] & 0x0f)                     //nolint:mnd // low nibble holds messageType
	seq = int(frame[sequenceIDOffset])<<8 | int(frame[sequenceIDOffset+1]) //nolint:mnd // byte shift

	return messageType, seq, true
}

// parsePortIdentity extracts a 10-byte PTP PortIdentity (clockIdentity +
// portNumber) at the given byte offset into frame, returning it as
// "<clockIdentity hex>-<portNumber>".
func parsePortIdentity(frame []byte, offset int) (string, bool) {
	if offset+portIdentityLen > len(frame) {
		return "", false
	}

	clockIdentity := frame[offset : offset+8]                    //nolint:mnd // clockIdentity is 8 bytes
	portNumber := int(frame[offset+8])<<8 | int(frame[offset+9]) //nolint:mnd // byte shift

	return fmt.Sprintf("%x-%d", clockIdentity, portNumber), true
}

// harvestOutPackets routes newly-captured egress-direction packets (Sync,
// Announce, Delay_Resp) into capture.
func harvestOutPackets(packets []tcpdumpPacket, iface string, port int, capture *SyncRateCapture) {
	for _, pkt := range packets {
		messageType, seq, ok := parsePTPMessage(pkt.frame)
		if !ok {
			continue
		}

		switch messageType {
		case ptpMessageTypeSync:
			capture.SyncSamples = append(capture.SyncSamples, &SyncMessageSample{
				Timestamp: pkt.timestamp, Interface: iface, Port: port, Seq: seq,
			})
		case ptpMessageTypeAnnounce:
			capture.AnnounceSamples = append(capture.AnnounceSamples, &AnnounceMessageSample{
				Timestamp: pkt.timestamp, Interface: iface, Port: port, Seq: seq,
			})
		case ptpMessageTypeDelayResp:
			requester, idOK := parsePortIdentity(pkt.frame, requestingPortIdentityOffset)
			if !idOK {
				continue
			}

			capture.DelayRespSamples = append(capture.DelayRespSamples, &DelayRespSample{
				Timestamp: pkt.timestamp, Interface: iface, Port: port, Seq: seq, Requester: requester,
			})
		}
	}
}

// harvestInPackets routes newly-captured ingress-direction packets
// (Delay_Req) into capture.
func harvestInPackets(packets []tcpdumpPacket, iface string, port int, capture *SyncRateCapture) {
	for _, pkt := range packets {
		messageType, seq, ok := parsePTPMessage(pkt.frame)
		if !ok || messageType != ptpMessageTypeDelayReq {
			continue
		}

		requester, idOK := parsePortIdentity(pkt.frame, sourcePortIdentityOffset)
		if !idOK {
			continue
		}

		capture.DelayReqSamples = append(capture.DelayReqSamples, &DelayReqSample{
			Timestamp: pkt.timestamp, Interface: iface, Port: port, Seq: seq, Requester: requester,
		})
	}
}

// HarvestCapture reads everything captured so far for iface (both the
// egress and ingress direction capture files) and returns the message
// samples found after skipping the first `skipOut`/`skipIn` raw packets of
// each (allowing the caller to avoid re-emitting samples already
// harvested), along with the new skip values to pass on the next call.
func HarvestCapture(ctx clients.ExecContext, iface string, port, skipOut, skipIn int) (
	capture *SyncRateCapture, newSkipOut, newSkipIn int, err error,
) {
	outStdout, outStderr, err := ctx.ExecCommand([]string{"cat", captureOutFilePath(iface)})
	if err != nil {
		return nil, skipOut, skipIn, fmt.Errorf(
			"failed to harvest egress capture on %s: %w (stderr: %s)", iface, err, outStderr,
		)
	}

	inStdout, inStderr, err := ctx.ExecCommand([]string{"cat", captureInFilePath(iface)})
	if err != nil {
		return nil, skipOut, skipIn, fmt.Errorf(
			"failed to harvest ingress capture on %s: %w (stderr: %s)", iface, err, inStderr,
		)
	}

	outPackets := parsePcapPackets([]byte(outStdout))
	inPackets := parsePcapPackets([]byte(inStdout))

	capture = &SyncRateCapture{
		SyncSamples:      make([]*SyncMessageSample, 0),
		AnnounceSamples:  make([]*AnnounceMessageSample, 0),
		DelayReqSamples:  make([]*DelayReqSample, 0),
		DelayRespSamples: make([]*DelayRespSample, 0),
	}

	if skipOut < len(outPackets) {
		harvestOutPackets(outPackets[skipOut:], iface, port, capture)
	}

	if skipIn < len(inPackets) {
		harvestInPackets(inPackets[skipIn:], iface, port, capture)
	}

	return capture, len(outPackets), len(inPackets), nil
}
