// SPDX-License-Identifier: GPL-2.0-or-later

package devices

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"math"
	"strings"
	"testing"
)

// fakeHarvestExecContext is a minimal clients.ExecContext that serves fixed
// `cat <capture file>` responses, keyed by which of the two (egress/ingress)
// capture files was requested, for testing HarvestCapture without a real
// cluster.
type fakeHarvestExecContext struct {
	outOutput string
	inOutput  string
}

func (f *fakeHarvestExecContext) ExecCommand(cmd []string) (string, string, error) {
	path := cmd[len(cmd)-1]

	switch {
	case strings.HasSuffix(path, "-out.cap"):
		return f.outOutput, "", nil
	case strings.HasSuffix(path, "-in.cap"):
		return f.inOutput, "", nil
	default:
		return "", "", fmt.Errorf("fakeHarvestExecContext: unexpected command %v", cmd)
	}
}

func (f *fakeHarvestExecContext) ExecCommandStdIn(cmd []string, _ bytes.Buffer) (string, string, error) {
	return f.ExecCommand(cmd)
}

// buildPTPFrame returns a minimal untagged L2 PTPv2 frame of the given
// messageType and sequenceId, as bytes.
func buildPTPFrame(messageType byte, seq uint16) []byte {
	frame := make([]byte, minFrameBytes)
	// Ethernet header (dst/src/ethertype) is irrelevant to parsing, leave zeroed.
	frame[messageTypeOffset] = messageType & 0x0f //nolint:mnd // low nibble holds messageType
	frame[sequenceIDOffset] = byte(seq >> 8)      //nolint:mnd // high byte
	frame[sequenceIDOffset+1] = byte(seq & 0xFF)  //nolint:mnd // low byte

	return frame
}

// buildPortIdentityFrame returns a PTPv2 frame of the given messageType,
// sequenceId and total length, with a PortIdentity (clockIdentity repeated
// from clockIdentityByte + portNumber) written at identityOffset. Used to
// build Delay_Req (sourcePortIdentity at sourcePortIdentityOffset) and
// Delay_Resp (requestingPortIdentity at requestingPortIdentityOffset)
// frames.
func buildPortIdentityFrame(
	messageType byte, seq uint16, length, identityOffset int, clockIdentityByte byte, portNumber uint16,
) []byte {
	frame := buildPTPFrame(messageType, seq)
	if len(frame) < length {
		frame = append(frame, make([]byte, length-len(frame))...)
	}

	for i := range 8 { //nolint:mnd // clockIdentity is 8 bytes
		frame[identityOffset+i] = clockIdentityByte
	}

	frame[identityOffset+8] = byte(portNumber >> 8) //nolint:mnd // high byte
	frame[identityOffset+9] = byte(portNumber)      //nolint:mnd // low byte

	return frame
}

// wantRequester returns the Requester string buildPortIdentityFrame's
// identity encodes, matching parsePortIdentity's "%x-%d" format.
func wantRequester(clockIdentityByte byte, portNumber uint16) string {
	clockIdentity := bytes.Repeat([]byte{clockIdentityByte}, 8) //nolint:mnd // clockIdentity is 8 bytes
	return fmt.Sprintf("%x-%d", clockIdentity, portNumber)
}

// pcapGlobalHeader returns a classic (microsecond, little-endian) pcap file
// global header, as written by `tcpdump -w`.
func pcapGlobalHeader() []byte {
	const (
		pcapMagicMicroseconds = 0xa1b2c3d4
		versionMajor          = 2
		versionMinor          = 4
		linktypeEthernet      = 1
		snaplen               = 262144
	)

	header := make([]byte, pcapGlobalHeaderLen)
	binary.LittleEndian.PutUint32(header[0:4], pcapMagicMicroseconds)
	binary.LittleEndian.PutUint16(header[4:6], versionMajor)
	binary.LittleEndian.PutUint16(header[6:8], versionMinor)
	binary.LittleEndian.PutUint32(header[16:20], snaplen)
	binary.LittleEndian.PutUint32(header[20:24], linktypeEthernet)

	return header
}

// pcapRecord returns one pcap packet record (header + frame bytes) for the
// given timestamp, split into whole seconds and microseconds.
func pcapRecord(timestamp float64, frame []byte) []byte {
	tsSec := uint32(math.Floor(timestamp))
	tsUsec := uint32(math.Round((timestamp - math.Floor(timestamp)) * 1e6)) //nolint:mnd // microseconds per second

	record := make([]byte, pcapRecordHeaderLen+len(frame))
	binary.LittleEndian.PutUint32(record[0:4], tsSec)
	binary.LittleEndian.PutUint32(record[4:8], tsUsec)
	binary.LittleEndian.PutUint32(record[8:12], uint32(len(frame)))
	binary.LittleEndian.PutUint32(record[12:16], uint32(len(frame)))
	copy(record[pcapRecordHeaderLen:], frame)

	return record
}

// buildPcapFile concatenates a pcap global header with one record per
// (timestamp, frame) pair.
func buildPcapFile(records ...[]byte) []byte {
	data := pcapGlobalHeader()
	for _, record := range records {
		data = append(data, record...)
	}

	return data
}

func TestParsePcapPacketsSinglePacket(t *testing.T) {
	frame := buildPTPFrame(ptpMessageTypeSync, 48838)
	data := buildPcapFile(pcapRecord(1700000000.515544, frame))

	packets := parsePcapPackets(data)
	if len(packets) != 1 {
		t.Fatalf("expected 1 packet, got %d", len(packets))
	}

	const wantTimestamp = 1700000000.515544
	if math.Abs(packets[0].timestamp-wantTimestamp) > 1e-6 {
		t.Fatalf("unexpected timestamp: %v", packets[0].timestamp)
	}

	messageType, seq, ok := parsePTPMessage(packets[0].frame)
	if !ok {
		t.Fatalf("expected message to be parsed")
	}

	if messageType != ptpMessageTypeSync {
		t.Fatalf("expected messageType Sync, got %d", messageType)
	}

	if seq != 48838 {
		t.Fatalf("expected seq 48838, got %d", seq)
	}
}

func TestParsePcapPacketsMultiplePackets(t *testing.T) {
	records := make([][]byte, 0, 3) //nolint:mnd // 3 packets below

	for _, seq := range []uint16{1, 2, 3} {
		records = append(records, pcapRecord(1700000000.0, buildPTPFrame(ptpMessageTypeSync, seq)))
	}

	packets := parsePcapPackets(buildPcapFile(records...))
	if len(packets) != 3 {
		t.Fatalf("expected 3 packets, got %d", len(packets))
	}

	for i, want := range []int{1, 2, 3} {
		_, seq, ok := parsePTPMessage(packets[i].frame)
		if !ok || seq != want {
			t.Fatalf("packet %d: expected seq %d, got %d (ok=%v)", i, want, seq, ok)
		}
	}
}

func TestParsePcapPacketsEmpty(t *testing.T) {
	packets := parsePcapPackets(nil)
	if len(packets) != 0 {
		t.Fatalf("expected 0 packets, got %d", len(packets))
	}
}

// TestParsePcapPacketsTrailingPartialRecord checks that a record truncated
// mid-write (the capture file was read while tcpdump was still writing the
// last packet) is dropped rather than erroring, and earlier complete
// records are still returned.
func TestParsePcapPacketsTrailingPartialRecord(t *testing.T) {
	complete := pcapRecord(1700000000.0, buildPTPFrame(ptpMessageTypeSync, 1))
	partial := pcapRecord(1700000000.0625, buildPTPFrame(ptpMessageTypeSync, 2))
	data := buildPcapFile(complete)
	data = append(data, partial[:len(partial)-1]...)

	packets := parsePcapPackets(data)
	if len(packets) != 1 {
		t.Fatalf("expected 1 packet (partial trailing record dropped), got %d", len(packets))
	}

	_, seq, ok := parsePTPMessage(packets[0].frame)
	if !ok || seq != 1 {
		t.Fatalf("expected seq 1, got %d (ok=%v)", seq, ok)
	}
}

func TestParsePTPMessageTruncatedFrame(t *testing.T) {
	_, _, ok := parsePTPMessage(make([]byte, minFrameBytes-1))
	if ok {
		t.Fatalf("expected truncated frame to fail to parse")
	}
}

func TestParsePTPMessageDistinguishesAnnounce(t *testing.T) {
	syncFrame := buildPTPFrame(ptpMessageTypeSync, 10)
	announceFrame := buildPTPFrame(ptpMessageTypeAnnounce, 20)

	messageType, seq, ok := parsePTPMessage(syncFrame)
	if !ok || messageType != ptpMessageTypeSync || seq != 10 {
		t.Fatalf("expected Sync/10, got messageType=%d seq=%d ok=%v", messageType, seq, ok)
	}

	messageType, seq, ok = parsePTPMessage(announceFrame)
	if !ok || messageType != ptpMessageTypeAnnounce || seq != 20 {
		t.Fatalf("expected Announce/20, got messageType=%d seq=%d ok=%v", messageType, seq, ok)
	}
}

func TestDiscoverMasterPortsFromConfig(t *testing.T) {
	config := "[global]\n" +
		"domainNumber 24\n" +
		"[enp108s0f0np0]\n" +
		"masterOnly 1\n" +
		"[enp110s0f1np1]\n" +
		"masterOnly 1\n"

	matches := ifaceSectionRegexp.FindAllStringSubmatch(config, -1)
	if len(matches) != 3 { //nolint:mnd // global + 2 interfaces
		t.Fatalf("expected 3 section headers, got %d", len(matches))
	}

	if matches[1][1] != "enp108s0f0np0" || matches[2][1] != "enp110s0f1np1" {
		t.Fatalf("unexpected interface names parsed: %v", matches)
	}
}

// TestGetPortStatesParsing uses the exact whitespace (one leading tab on the
// per-port header line, two on its fields, a trailing space before the
// header's newline) observed from a real `pmc ... GET PORT_DATA_SET` call:
// a prior version of portDataSetRegexp anchored on no leading whitespace and
// silently matched zero ports against real output.
func TestGetPortStatesParsing(t *testing.T) {
	output := "sending: GET PORT_DATA_SET\n" +
		"\t507c6f.fffe.30fbe8-1 seq 0 RESPONSE MANAGEMENT PORT_DATA_SET \n" +
		"\t\tportIdentity            507c6f.fffe.30fbe8-1\n" +
		"\t\tportState               MASTER\n" +
		"\t\tlogMinDelayReqInterval  0\n" +
		"\t507c6f.fffe.30fbe8-2 seq 0 RESPONSE MANAGEMENT PORT_DATA_SET \n" +
		"\t\tportIdentity            507c6f.fffe.30fbe8-2\n" +
		"\t\tportState               FAULTY\n" +
		"\t\tlogMinDelayReqInterval  0\n"

	states := make(map[string]string)
	for _, match := range portDataSetRegexp.FindAllStringSubmatch(output, -1) {
		states[match[1]] = match[2]
	}

	if states["1"] != "MASTER" || states["2"] != "FAULTY" {
		t.Fatalf("unexpected port states parsed: %v", states)
	}
}

// TestHarvestCaptureRoutesByMessageType checks that the egress capture file
// (Sync/Announce/Delay_Resp) is routed into the correct output slices, and
// that the growing file's first N packets are correctly skipped on a second
// harvest.
func TestHarvestCaptureRoutesByMessageType(t *testing.T) {
	outData := buildPcapFile(
		pcapRecord(1700000000.0, buildPTPFrame(ptpMessageTypeSync, 1)),
		pcapRecord(1700000000.125, buildPTPFrame(ptpMessageTypeAnnounce, 100)),
		pcapRecord(1700000000.0625, buildPTPFrame(ptpMessageTypeSync, 2)),
	)

	ctx := &fakeHarvestExecContext{outOutput: string(outData)}

	capture, newSkipOut, newSkipIn, err := HarvestCapture(ctx, "eth0", 3, 0, 0)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}

	if newSkipOut != 3 {
		t.Fatalf("expected newSkipOut 3, got %d", newSkipOut)
	}

	if newSkipIn != 0 {
		t.Fatalf("expected newSkipIn 0, got %d", newSkipIn)
	}

	if len(capture.SyncSamples) != 2 || capture.SyncSamples[0].Seq != 1 || capture.SyncSamples[1].Seq != 2 {
		t.Fatalf("unexpected sync samples: %+v", capture.SyncSamples)
	}

	if len(capture.AnnounceSamples) != 1 || capture.AnnounceSamples[0].Seq != 100 {
		t.Fatalf("unexpected announce samples: %+v", capture.AnnounceSamples)
	}

	for _, s := range capture.SyncSamples {
		if s.Interface != "eth0" || s.Port != 3 {
			t.Fatalf("unexpected sync sample interface/port: %+v", s)
		}
	}

	// Harvesting again with newSkipOut/newSkipIn from the first call,
	// against the same (unchanged) file content, must return nothing new.
	capture2, newSkipOut2, newSkipIn2, err := HarvestCapture(ctx, "eth0", 3, newSkipOut, newSkipIn)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}

	if len(capture2.SyncSamples) != 0 || len(capture2.AnnounceSamples) != 0 {
		t.Fatalf(
			"expected no new samples, got sync=%+v announce=%+v", capture2.SyncSamples, capture2.AnnounceSamples,
		)
	}

	if newSkipOut2 != 3 || newSkipIn2 != 0 {
		t.Fatalf("expected newSkipOut2 3 newSkipIn2 0, got %d/%d", newSkipOut2, newSkipIn2)
	}

	// Simulate the file growing with one more Sync frame: only the new
	// packet should be returned, not a re-emission of the earlier ones.
	ctx.outOutput += string(pcapRecord(1700000000.1875, buildPTPFrame(ptpMessageTypeSync, 3)))

	capture3, newSkipOut3, newSkipIn3, err := HarvestCapture(ctx, "eth0", 3, newSkipOut2, newSkipIn2)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}

	if len(capture3.AnnounceSamples) != 0 {
		t.Fatalf("expected no new announce samples, got %+v", capture3.AnnounceSamples)
	}

	if len(capture3.SyncSamples) != 1 || capture3.SyncSamples[0].Seq != 3 {
		t.Fatalf("expected only the new sync sample (seq 3), got %+v", capture3.SyncSamples)
	}

	if newSkipOut3 != 4 {
		t.Fatalf("expected newSkipOut3 4, got %d", newSkipOut3)
	}

	if newSkipIn3 != 0 {
		t.Fatalf("expected newSkipIn3 0, got %d", newSkipIn3)
	}
}

// TestHarvestCaptureRoutesDelayResp checks that a Delay_Resp frame in the
// egress capture is routed into DelayRespSamples with its Requester decoded
// from the requestingPortIdentity field.
func TestHarvestCaptureRoutesDelayResp(t *testing.T) {
	const delayRespFrameLen = requestingPortIdentityOffset + portIdentityLen

	frame := buildPortIdentityFrame(
		ptpMessageTypeDelayResp, 7, delayRespFrameLen, requestingPortIdentityOffset, 0xAB, 2,
	)
	outData := buildPcapFile(pcapRecord(1700000000.0, frame))

	ctx := &fakeHarvestExecContext{outOutput: string(outData)}

	capture, newSkipOut, newSkipIn, err := HarvestCapture(ctx, "eth0", 3, 0, 0)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}

	if newSkipOut != 1 || newSkipIn != 0 {
		t.Fatalf("expected newSkipOut 1 newSkipIn 0, got %d/%d", newSkipOut, newSkipIn)
	}

	if len(capture.DelayRespSamples) != 1 {
		t.Fatalf("expected 1 delay-resp sample, got %+v", capture.DelayRespSamples)
	}

	sample := capture.DelayRespSamples[0]
	wantReq := wantRequester(0xAB, 2)

	if sample.Seq != 7 || sample.Requester != wantReq || sample.Interface != "eth0" || sample.Port != 3 {
		t.Fatalf("unexpected delay-resp sample: %+v, want requester %s", sample, wantReq)
	}
}

// TestHarvestCaptureRoutesDelayReq checks that the ingress capture file is
// parsed independently of the egress one, and a Delay_Req frame is routed
// into DelayReqSamples with its Requester decoded from the
// sourcePortIdentity field.
func TestHarvestCaptureRoutesDelayReq(t *testing.T) {
	const delayReqFrameLen = sourcePortIdentityOffset + portIdentityLen

	frame := buildPortIdentityFrame(ptpMessageTypeDelayReq, 9, delayReqFrameLen, sourcePortIdentityOffset, 0xCD, 5)
	inData := buildPcapFile(pcapRecord(1700000000.0, frame))

	ctx := &fakeHarvestExecContext{inOutput: string(inData)}

	capture, newSkipOut, newSkipIn, err := HarvestCapture(ctx, "eth0", 1, 0, 0)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}

	if newSkipOut != 0 || newSkipIn != 1 {
		t.Fatalf("expected newSkipOut 0 newSkipIn 1, got %d/%d", newSkipOut, newSkipIn)
	}

	if len(capture.DelayReqSamples) != 1 {
		t.Fatalf("expected 1 delay-req sample, got %+v", capture.DelayReqSamples)
	}

	sample := capture.DelayReqSamples[0]
	wantReq := wantRequester(0xCD, 5)

	if sample.Seq != 9 || sample.Requester != wantReq || sample.Interface != "eth0" || sample.Port != 1 {
		t.Fatalf("unexpected delay-req sample: %+v, want requester %s", sample, wantReq)
	}

	if len(capture.SyncSamples) != 0 || len(capture.AnnounceSamples) != 0 || len(capture.DelayRespSamples) != 0 {
		t.Fatalf("expected no egress samples, got %+v", capture)
	}
}

// TestParsePortIdentityTruncatedFrame checks that a frame too short to
// contain a PortIdentity at the given offset fails to parse rather than
// panicking or reading out of bounds.
func TestParsePortIdentityTruncatedFrame(t *testing.T) {
	frame := make([]byte, requestingPortIdentityOffset+portIdentityLen-1)

	_, ok := parsePortIdentity(frame, requestingPortIdentityOffset)
	if ok {
		t.Fatalf("expected truncated frame to fail to parse")
	}
}

func TestParseDroppedPacketCount(t *testing.T) {
	cases := []struct {
		name    string
		summary string
		want    int
	}{
		{
			name: "no drops",
			summary: "123456 packets captured\n" +
				"123456 packets received by filter\n" +
				"0 packets dropped by kernel\n",
			want: 0,
		},
		{
			name: "some drops",
			summary: "99000 packets captured\n" +
				"100000 packets received by filter\n" +
				"1000 packets dropped by kernel\n",
			want: 1000,
		},
		{name: "empty summary", summary: "", want: 0},
	}

	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			if got := ParseDroppedPacketCount(c.summary); got != c.want {
				t.Fatalf("expected %d, got %d", c.want, got)
			}
		})
	}
}
