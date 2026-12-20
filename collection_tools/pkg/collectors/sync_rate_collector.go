// SPDX-License-Identifier: GPL-2.0-or-later

package collectors

import (
	"fmt"
	"sort"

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

type SyncRateCollector struct {
	*baseCollector

	captureCtx *clients.ContainerCreationExecContext
	daemonCtx  clients.ExecContext
	ports      map[string]int // interface -> ptp4l port number
	harvested  map[string]int // interface -> samples already emitted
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
	s.harvested = make(map[string]int, len(ports))

	for iface := range ports {
		if startErr := devices.StartSyncCapture(s.captureCtx, iface); startErr != nil {
			return fmt.Errorf("sync rate collector failed to start capture: %w", startErr)
		}

		s.harvested[iface] = 0
	}

	log.Debugf("SyncRate collector capturing on master ports: %v", s.ports)

	return nil
}

// polls for newly captured Sync messages on every live master port
func syncRatePoller(s *SyncRateCollector) func() (callbacks.OutputType, error) {
	return func() (callbacks.OutputType, error) {
		capture := &devices.SyncRateCapture{Samples: make([]*devices.SyncMessageSample, 0)}

		interfaces := make([]string, 0, len(s.ports))
		for iface := range s.ports {
			interfaces = append(interfaces, iface)
		}

		sort.Strings(interfaces)

		for _, iface := range interfaces {
			samples, err := devices.HarvestSyncCapture(s.captureCtx, iface, s.ports[iface], s.harvested[iface])
			if err != nil {
				return capture, fmt.Errorf("failed to harvest sync capture on %s: %w", iface, err)
			}

			s.harvested[iface] += len(samples)
			capture.Samples = append(capture.Samples, samples...)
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
		if err := devices.StopSyncCapture(s.captureCtx, iface); err != nil {
			log.Debugf("sync rate collector failed to stop capture on %s: %s", iface, err)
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
