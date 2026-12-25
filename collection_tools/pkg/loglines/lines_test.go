// SPDX-License-Identifier: GPL-2.0-or-later

package loglines_test

import (
	"sync"
	"time"

	. "github.com/onsi/ginkgo/v2"
	. "github.com/onsi/gomega"

	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/loglines"
)

var _ = Describe("GenerationalLockedTime tests", func() {
	When("NextGeneration is called repeatedly", func() {
		It("never returns the same generation twice, even without an intervening Update", func() {
			lockedTime := loglines.NewGenerationalLockedTime(time.Now())

			first := lockedTime.NextGeneration()
			second := lockedTime.NextGeneration()

			Expect(second).NotTo(Equal(first))
		})

		It("never returns the same generation twice across concurrent callers", func() {
			lockedTime := loglines.NewGenerationalLockedTime(time.Now())

			const callers = 50

			seen := make([]uint32, callers)

			var waitGroup sync.WaitGroup

			waitGroup.Add(callers)

			for index := range callers {
				go func() {
					defer waitGroup.Done()

					seen[index] = lockedTime.NextGeneration()
				}()
			}

			waitGroup.Wait()

			unique := make(map[uint32]bool, callers)
			for _, generation := range seen {
				unique[generation] = true
			}

			Expect(unique).To(HaveLen(callers))
		})
	})

	When("Update is called without any NextGeneration call", func() {
		It("does not change the generation", func() {
			lockedTime := loglines.NewGenerationalLockedTime(time.Now())

			before := lockedTime.NextGeneration()
			lockedTime.Update(time.Now().Add(time.Hour))
			after := lockedTime.NextGeneration()

			Expect(after).To(Equal(before + 1))
		})
	})
})
