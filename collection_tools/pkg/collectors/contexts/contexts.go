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
	NetlinkDebugPod           = "ptp-dpll-netlink-debug-pod"
	NetlinkDebugContainer     = "ptp-dpll-netlink-debug-container"
	SyncCaptureDebugPod       = "ptp-sync-rate-capture-debug-pod"
	SyncCaptureDebugContainer = "ptp-sync-rate-capture-debug-container"
)

// GetNetlinkDebugContainerImage returns the container image for netlink debug pod,
// configurable via NETLINK_DEBUG_CONTAINER_IMAGE environment variable.
//
// The default image uses iproute2's dpll binary which handles all netlink
// attributes natively, avoiding schema mismatches when firmware exposes
// new attributes (e.g. attribute 28 in NVM 4.91+).
func GetNetlinkDebugContainerImage() string {
	if image := os.Getenv("NETLINK_DEBUG_CONTAINER_IMAGE"); image != "" {
		return image
	}

	// Pin by digest: the :dpll tag is mutable and lives in a personal namespace.
	// Prefer NETLINK_DEBUG_CONTAINER_IMAGE (or a future org-owned mirror) in CI.
	return "quay.io/vgrinber/tools:dpll@sha256:7519813fdd85cdca4b8645a03597de2bdc3c1447b3314deab71934993d5c8358"
}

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

func GetNetlinkContext(
	clientset *clients.Clientset,
	ptpNodeName string,
	unmanagedDebugPod bool,
) (*clients.ContainerCreationExecContext, error) {
	hpt := corev1.HostPathDirectory

	ctx, err := clients.NewContainerCreationExecContext(
		clientset,
		PTPNamespace,
		NetlinkDebugPod,
		NetlinkDebugContainer,
		GetNetlinkDebugContainerImage(),
		map[string]string{},
		[]string{"sleep", "inf"},
		&corev1.SecurityContext{
			Capabilities: &corev1.Capabilities{
				// Requires NET_ADMIN: having (NET_RAW + NET_BIND_SERVICE + NET_BROADCAST) does not work
				//     Without NET_ADMIN it will not connect to the netlink interface
				// Requires SYS_AMDIN: having every other permission does not work.
				//     Without SYS_ADMIN lspci does not include the Serial number in the comments thefore can not calculate the clockID
				Add: []corev1.Capability{
					"SYS_ADMIN",
					"NET_ADMIN",
				},
			},
		},
		true,
		[]*clients.Volume{
			{
				Name:         "modules",
				MountPath:    "/lib/modules",
				VolumeSource: corev1.VolumeSource{HostPath: &corev1.HostPathVolumeSource{Path: "/lib/modules", Type: &hpt}},
			},
		},
		ptpNodeName,
		unmanagedDebugPod,
	)
	if err != nil {
		return ctx, fmt.Errorf("failed to create netlink context: %w", err)
	}

	return ctx, nil
}
