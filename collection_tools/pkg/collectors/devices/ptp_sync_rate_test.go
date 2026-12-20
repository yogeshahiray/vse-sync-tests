// SPDX-License-Identifier: GPL-2.0-or-later

package devices

import (
	"encoding/hex"
	"strings"
	"testing"
)

// buildSyncFrame returns a minimal untagged L2 PTPv2 Sync frame with the
// given sequenceId, as bytes.
func buildSyncFrame(seq uint16) []byte {
	frame := make([]byte, minFrameBytes)
	// Ethernet header (dst/src/ethertype) is irrelevant to parsing, leave zeroed.
	frame[sequenceIDOffset] = byte(seq >> 8)     //nolint:mnd // high byte
	frame[sequenceIDOffset+1] = byte(seq & 0xFF) //nolint:mnd // low byte

	return frame
}

func hexDumpLines(frame []byte) string {
	lines := make([]string, 0)

	const bytesPerLine = 16

	for offset := 0; offset < len(frame); offset += bytesPerLine {
		end := offset + bytesPerLine
		if end > len(frame) {
			end = len(frame)
		}

		chunk := frame[offset:end]
		groups := make([]string, 0, (len(chunk)+1)/2) //nolint:mnd // 2 bytes per group

		for i := 0; i < len(chunk); i += 2 {
			groupEnd := i + 2
			if groupEnd > len(chunk) {
				groupEnd = i + 1
			}

			groups = append(groups, hex.EncodeToString(chunk[i:groupEnd]))
		}

		lines = append(lines, "\t0x"+hex.EncodeToString([]byte{byte(offset >> 8), byte(offset)})+":  "+strings.Join(groups, " "))
	}

	return strings.Join(lines, "\n")
}

func TestParseTCPDumpHexOutputSinglePacket(t *testing.T) {
	frame := buildSyncFrame(48838)
	output := "1700000000.515544 aa:bb:cc:dd:ee:ff > 01:1b:19:00:00:00, ethertype Unknown (0x88f7), length 60: \n" +
		hexDumpLines(frame) + "\n"

	packets := parseTCPDumpHexOutput(output)
	if len(packets) != 1 {
		t.Fatalf("expected 1 packet, got %d", len(packets))
	}

	if packets[0].timestamp != 1700000000.515544 {
		t.Fatalf("unexpected timestamp: %v", packets[0].timestamp)
	}

	seq, ok := parseSyncSequenceID(packets[0].hexBytes)
	if !ok {
		t.Fatalf("expected sequenceId to be parsed")
	}

	if seq != 48838 {
		t.Fatalf("expected seq 48838, got %d", seq)
	}
}

func TestParseTCPDumpHexOutputMultiplePackets(t *testing.T) {
	var output strings.Builder

	for _, seq := range []uint16{1, 2, 3} {
		frame := buildSyncFrame(seq)
		output.WriteString("1700000000.0 aa:bb:cc:dd:ee:ff > 01:1b:19:00:00:00, ethertype Unknown (0x88f7), length 60: \n")
		output.WriteString(hexDumpLines(frame) + "\n")
	}

	packets := parseTCPDumpHexOutput(output.String())
	if len(packets) != 3 {
		t.Fatalf("expected 3 packets, got %d", len(packets))
	}

	for i, want := range []int{1, 2, 3} {
		seq, ok := parseSyncSequenceID(packets[i].hexBytes)
		if !ok || seq != want {
			t.Fatalf("packet %d: expected seq %d, got %d (ok=%v)", i, want, seq, ok)
		}
	}
}

func TestParseTCPDumpHexOutputEmpty(t *testing.T) {
	packets := parseTCPDumpHexOutput("")
	if len(packets) != 0 {
		t.Fatalf("expected 0 packets, got %d", len(packets))
	}
}

func TestParseSyncSequenceIDTruncatedFrame(t *testing.T) {
	_, ok := parseSyncSequenceID(make([]byte, minFrameBytes-1))
	if ok {
		t.Fatalf("expected truncated frame to fail to parse")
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
