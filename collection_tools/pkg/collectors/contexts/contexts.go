// SPDX-License-Identifier: GPL-2.0-or-later

package contexts

import (
	"fmt"
	"os"

	corev1 "k8s.io/api/core/v1"

	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/clients"
)

const (
	PTPNamespace              = "openshift-ptp"
	PTPPodNamePrefix          = "linuxptp-daemon-"
	PTPContainer              = "linuxptp-daemon-container"
	GPSContainer              = "gpsd"
	SyncCaptureDebugPod       = "ptp-sync-rate-capture-debug-pod"
	SyncCaptureDebugContainer = "ptp-sync-rate-capture-debug-container"
)

func GetPTPDaemonContext(clientset *clients.Clientset, ptpNodeName string) (clients.ExecContext, error) {
	ctx, err := clients.NewContainerContext(clientset, PTPNamespace, PTPPodNamePrefix, PTPContainer, ptpNodeName)
	if err != nil {
		return ctx, fmt.Errorf("could not create container context %w", err)
	}

	return ctx, nil
}

// GetSyncCaptureContainerImage returns the container image for the Sync-rate
// capture pod, configurable via SYNC_CAPTURE_CONTAINER_IMAGE environment
// variable.
//
// The default image provides tcpdump and is already reachable through a
// disconnected cluster's default pull secret (registry.redhat.io).
func GetSyncCaptureContainerImage() string {
	if image := os.Getenv("SYNC_CAPTURE_CONTAINER_IMAGE"); image != "" {
		return image
	}

	return "registry.redhat.io/rhel9/support-tools"
}

// GetSyncCaptureContext returns a debug pod context for capturing PTP Sync
// messages off the wire with tcpdump. It needs NET_ADMIN/NET_RAW (packet
// capture) and the host network namespace (to see the node's PTP
// interfaces), but not SYS_ADMIN.
func GetSyncCaptureContext(
	clientset *clients.Clientset,
	ptpNodeName string,
	unmanagedDebugPod bool,
) (*clients.ContainerCreationExecContext, error) {
	ctx, err := clients.NewContainerCreationExecContext(
		clientset,
		PTPNamespace,
		SyncCaptureDebugPod,
		SyncCaptureDebugContainer,
		GetSyncCaptureContainerImage(),
		map[string]string{},
		[]string{"sleep", "inf"},
		&corev1.SecurityContext{
			Capabilities: &corev1.Capabilities{
				Add: []corev1.Capability{
					"NET_ADMIN",
					"NET_RAW",
				},
			},
		},
		true,
		[]*clients.Volume{},
		ptpNodeName,
		unmanagedDebugPod,
	)
	if err != nil {
		return ctx, fmt.Errorf("failed to create sync capture context: %w", err)
	}

	return ctx, nil
}
