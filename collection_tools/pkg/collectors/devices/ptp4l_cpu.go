// SPDX-License-Identifier: GPL-2.0-or-later

package devices

import (
	"fmt"
	"strconv"
	"strings"

	log "github.com/sirupsen/logrus"

	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/callbacks"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/clients"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/fetcher"
)

// utimeFieldIdx and stimeFieldIdx are the 0-based indices of the utime and
// stime fields within /proc/<pid>/stat, counting from the field immediately
// after the closing paren of the (comm) field. See `man 5 proc`: utime and
// stime are fields 14 and 15 of the whole line, and state is field 3 (the
// first field after comm), so utime is at offset 14-3=11 and stime at 12.
const (
	utimeFieldIdx = 11
	stimeFieldIdx = 12
)

type Ptp4lCPUInfo struct {
	Timestamp string `fetcherKey:"date"  json:"timestamp"`
	Pid       int    `fetcherKey:"pid"   json:"pid"`
	Utime     int    `fetcherKey:"utime" json:"utime"` //nolint:tagliatelle // needs to match the parser in vse-sync-pp
	Stime     int    `fetcherKey:"stime" json:"stime"` //nolint:tagliatelle // needs to match the parser in vse-sync-pp
}

// GetAnalyserFormat returns the json expected by the analysers
func (cpu *Ptp4lCPUInfo) GetAnalyserFormat() ([]*callbacks.AnalyserFormatType, error) {
	formatted := callbacks.AnalyserFormatType{
		ID:   "ptp4l/cpu-usage",
		Data: cpu,
	}

	return []*callbacks.AnalyserFormatType{&formatted}, nil
}

var ptp4lCPUFetcher *fetcher.Fetcher

func init() {
	ptp4lCPUFetcher = fetcher.NewFetcher()
	ptp4lCPUFetcher.SetPostProcessor(processPtp4lCPU)
	ptp4lCPUFetcher.AddCommand(getDateCommand())

	err := ptp4lCPUFetcher.AddNewCommand(
		"ptp4lstat",
		"pid=$(pgrep -x ptp4l | head -1); "+
			"if [ -z \"$pid\" ]; then echo 'ERROR: ptp4l process not found'; "+
			"else cat /proc/$pid/stat; fi",
		true,
	)
	if err != nil {
		panic(fmt.Errorf("failed to setup ptp4l CPU fetcher %w", err))
	}
}

// processPtp4lStat parses `/proc/<pid>/stat`, returning the process id and
// its cumulative utime/stime in clock ticks. The comm field is skipped over
// by its closing paren rather than split on whitespace, since it can itself
// contain spaces.
func processPtp4lStat(raw string) (pid, utime, stime int, err error) {
	closeParen := strings.LastIndex(raw, ")")
	openParen := strings.Index(raw, "(")

	if openParen < 0 || closeParen < 0 {
		return 0, 0, 0, fmt.Errorf("unable to parse ptp4l /proc/<pid>/stat output: %s", raw)
	}

	pid, err = strconv.Atoi(strings.TrimSpace(raw[:openParen]))
	if err != nil {
		return 0, 0, 0, fmt.Errorf("failed to parse pid from /proc/<pid>/stat output: %w", err)
	}

	fields := strings.Fields(raw[closeParen+1:])
	if len(fields) <= stimeFieldIdx {
		return 0, 0, 0, fmt.Errorf("unexpected field count in /proc/<pid>/stat output: %s", raw)
	}

	utime, err = strconv.Atoi(fields[utimeFieldIdx])
	if err != nil {
		return 0, 0, 0, fmt.Errorf("failed to parse utime from /proc/<pid>/stat output: %w", err)
	}

	stime, err = strconv.Atoi(fields[stimeFieldIdx])
	if err != nil {
		return 0, 0, 0, fmt.Errorf("failed to parse stime from /proc/<pid>/stat output: %w", err)
	}

	return pid, utime, stime, nil
}

func processPtp4lCPU(result map[string]string) (map[string]any, error) {
	processedResult := make(map[string]any)

	raw := strings.TrimSpace(result["ptp4lstat"])
	if raw == "" || strings.HasPrefix(raw, "ERROR:") {
		return processedResult, fmt.Errorf("unable to fetch ptp4l CPU stats: %s", raw)
	}

	pid, utime, stime, err := processPtp4lStat(raw)
	if err != nil {
		return processedResult, err
	}

	processedResult["pid"] = pid
	processedResult["utime"] = utime
	processedResult["stime"] = stime

	return processedResult, nil
}

// GetPtp4lCPU returns Ptp4lCPUInfo
func GetPtp4lCPU(ctx clients.ExecContext) (*Ptp4lCPUInfo, error) {
	cpuInfo := &Ptp4lCPUInfo{}

	err := ptp4lCPUFetcher.Fetch(ctx, cpuInfo)
	if err != nil {
		log.Debugf("failed to fetch ptp4l CPU info %s", err.Error())
		return cpuInfo, fmt.Errorf("failed to fetch ptp4l CPU info %w", err)
	}

	return cpuInfo, nil
}
