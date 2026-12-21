// SPDX-License-Identifier: GPL-2.0-or-later

package collectors //nolint:dupl // new collector

import (
	"fmt"

	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/callbacks"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/clients"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/collectors/contexts"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/collectors/devices"
	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/utils"
)

const (
	Ptp4lCPUCollectorName = "Ptp4lCPU"
	Ptp4lCPUInfo          = "ptp4l-cpu-info"
)

type Ptp4lCPUCollector struct {
	*baseCollector

	ctx clients.ExecContext
}

func ptp4lCPUPoller(cpu *Ptp4lCPUCollector) func() (callbacks.OutputType, error) {
	return func() (callbacks.OutputType, error) {
		return devices.GetPtp4lCPU(cpu.ctx) //nolint:wrapcheck //no point wrapping this
	}
}

// Poll collects information from the cluster then
// calls the callback.Call to allow that to persist it
func (cpu *Ptp4lCPUCollector) Poll(resultsChan chan PollResult, wg *utils.WaitGroupCount) {
	defer wg.Done()

	errorsToReturn := make([]error, 0)

	err := cpu.poll()
	if err != nil {
		errorsToReturn = append(errorsToReturn, err)
	}

	resultsChan <- PollResult{
		CollectorName: Ptp4lCPUCollectorName,
		Errors:        errorsToReturn,
	}
}

// Returns a new Ptp4lCPUCollector based on values in the CollectionConstructor
func NewPtp4lCPUCollector(constructor *CollectionConstructor) (Collector, error) {
	ctx, err := contexts.GetPTPDaemonContext(constructor.Clientset, constructor.PTPNodeName)
	if err != nil {
		return &Ptp4lCPUCollector{}, fmt.Errorf("failed to create Ptp4lCPUCollector: %w", err)
	}

	collector := &Ptp4lCPUCollector{
		baseCollector: newBaseCollector(
			constructor.PollInterval,
			false,
			constructor.Callback,
			Ptp4lCPUCollectorName,
			Ptp4lCPUInfo,
		),
		ctx: ctx,
	}
	collector.poller = ptp4lCPUPoller(collector)

	return collector, nil
}

func init() {
	RegisterCollector(Ptp4lCPUCollectorName, NewPtp4lCPUCollector, optional)
}
