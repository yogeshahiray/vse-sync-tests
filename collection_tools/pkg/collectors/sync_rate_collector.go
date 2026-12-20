// SPDX-License-Identifier: GPL-2.0-or-later

package collectors

import (
	"fmt"
	"sort"
	"strings"
	"sync"

	log "github.com/sirupsen/logrus"

	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/callbacks"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/clients"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/collectors/contexts"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/collectors/devices"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/utils"
)

const (
	SyncRateCollectorName = "SyncRate"
	SyncRateInfo          = "sync-rate-info"
)

// harvestProgress tracks how many raw packets have already been harvested
// from each of an interface's two capture files (egress and ingress), so
// HarvestCapture knows where to resume on the next poll.
type harvestProgress struct {
	out int
	in  int
}

type SyncRateCollector struct {
	*baseCollector

	captureCtx *clients.ContainerCreationExecContext
	daemonCtx  clients.ExecContext
	ports      map[string]int             // interface -> ptp4l port number
	harvested  map[string]harvestProgress // interface -> capture-file progress
	// harvestMu serializes a poll's read-harvest-update cycle over harvested.
	// The runner allows up to maxRunningPolls overlapping Poll() goroutines
	// per collector so one slow poll doesn't block the next; as the capture
	// files grow over a long test, a harvest can occasionally take longer
	// than the poll interval, so two goroutines can genuinely run
	// concurrently here. Without this lock they can both read the same
	// stale skip values, independently re-harvest the same newly-captured
	// packets, and both write them out -- observed as exact duplicate
	// samples (same timestamp and sequence ID) in long-running captures.
	harvestMu sync.Mutex
}

// Start discovers the live master ports and launches a continuous tcpdump
// capture for each one. Poll only harvests newly captured samples, so
// consecutive polls see an uninterrupted stream with no capture-window
// boundary gaps.
func (s *SyncRateCollector) Start() error {
	s.running = true

	err := s.captureCtx.CreatePodAndWait()
	if err != nil {
		return fmt.Errorf("sync rate collector failed to start pod: %w", err)
	}

	ports, err := devices.DiscoverLiveMasterPorts(s.daemonCtx)
	if err != nil {
		return fmt.Errorf("sync rate collector failed to discover live master ports: %w", err)
	}

	s.ports = ports
	s.harvested = make(map[string]harvestProgress, len(ports))

	for iface := range ports {
		if startErr := devices.StartCapture(s.captureCtx, iface); startErr != nil {
			return fmt.Errorf("sync rate collector failed to start capture: %w", startErr)
		}

		s.harvested[iface] = harvestProgress{}
	}

	log.Debugf(
		"SyncRate collector capturing Sync/Announce/Delay_Req/Delay_Resp messages on master ports: %v", s.ports,
	)

	return nil
}

// polls for newly captured Sync/Announce/Delay_Req/Delay_Resp messages on
// every live master port
func syncRatePoller(s *SyncRateCollector) func() (callbacks.OutputType, error) {
	return func() (callbacks.OutputType, error) {
		s.harvestMu.Lock()
		defer s.harvestMu.Unlock()

		capture := &devices.SyncRateCapture{
			SyncSamples:      make([]*devices.SyncMessageSample, 0),
			AnnounceSamples:  make([]*devices.AnnounceMessageSample, 0),
			DelayReqSamples:  make([]*devices.DelayReqSample, 0),
			DelayRespSamples: make([]*devices.DelayRespSample, 0),
		}

		interfaces := make([]string, 0, len(s.ports))
		for iface := range s.ports {
			interfaces = append(interfaces, iface)
		}

		sort.Strings(interfaces)

		for _, iface := range interfaces {
			progress := s.harvested[iface]

			harvested, newSkipOut, newSkipIn, err := devices.HarvestCapture(
				s.captureCtx, iface, s.ports[iface], progress.out, progress.in,
			)
			if err != nil {
				return capture, fmt.Errorf("failed to harvest capture on %s: %w", iface, err)
			}

			s.harvested[iface] = harvestProgress{out: newSkipOut, in: newSkipIn}
			capture.SyncSamples = append(capture.SyncSamples, harvested.SyncSamples...)
			capture.AnnounceSamples = append(capture.AnnounceSamples, harvested.AnnounceSamples...)
			capture.DelayReqSamples = append(capture.DelayReqSamples, harvested.DelayReqSamples...)
			capture.DelayRespSamples = append(capture.DelayRespSamples, harvested.DelayRespSamples...)
		}

		return capture, nil
	}
}

// Poll collects information from the cluster then
// calls the callback.Call to allow that to persist it
func (s *SyncRateCollector) Poll(resultsChan chan PollResult, wg *utils.WaitGroupCount) {
	defer wg.Done()

	errorsToReturn := make([]error, 0)

	err := s.poll()
	if err != nil {
		errorsToReturn = append(errorsToReturn, err)
	}

	resultsChan <- PollResult{
		CollectorName: SyncRateCollectorName,
		Errors:        errorsToReturn,
	}
}

// CleanUp stops a running collector
func (s *SyncRateCollector) CleanUp() error {
	s.running = false

	for iface := range s.ports {
		summary, err := devices.StopCapture(s.captureCtx, iface)
		if err != nil {
			log.Debugf("sync rate collector failed to stop capture on %s: %s", iface, err)
			continue
		}

		if dropped := devices.ParseDroppedPacketCount(summary); dropped > 0 {
			log.Warnf(
				"sync rate collector: tcpdump on %s dropped %d packets during capture "+
					"(capture buffer too small for observed traffic): %s",
				iface, dropped, strings.TrimSpace(summary),
			)
		} else {
			log.Debugf("sync rate collector: capture summary for %s: %s", iface, strings.TrimSpace(summary))
		}
	}

	err := s.captureCtx.DeletePodAndWait()
	if err != nil {
		return fmt.Errorf("sync rate collector failed to clean up: %w", err)
	}

	return nil
}

// Returns a new SyncRateCollector from the CollectionConstructor Factory
func NewSyncRateCollector(constructor *CollectionConstructor) (Collector, error) {
	captureCtx, err := contexts.GetSyncCaptureContext(
		constructor.Clientset,
		constructor.PTPNodeName,
		constructor.UnmanagedDebugPod,
	)
	if err != nil {
		return &SyncRateCollector{}, fmt.Errorf("failed to create SyncRateCollector: %w", err)
	}

	daemonCtx, err := contexts.GetPTPDaemonContext(constructor.Clientset, constructor.PTPNodeName)
	if err != nil {
		return &SyncRateCollector{}, fmt.Errorf("failed to create SyncRateCollector: %w", err)
	}

	collector := &SyncRateCollector{
		baseCollector: newBaseCollector(
			constructor.PollInterval,
			false,
			constructor.Callback,
			SyncRateCollectorName,
			SyncRateInfo,
		),
		captureCtx: captureCtx,
		daemonCtx:  daemonCtx,
	}
	collector.poller = syncRatePoller(collector)

	err = collector.Start()
	if err != nil {
		collector.CleanUp()
	}

	return collector, err
}

func init() {
	// The Sync-rate collector is opt-in: it requires a privileged,
	// host-networked debug pod running tcpdump, and is only meaningful on a
	// T-GM with active master ports. Select it explicitly with
	// --collector SyncRate.
	RegisterCollector(SyncRateCollectorName, NewSyncRateCollector, optin)
}
