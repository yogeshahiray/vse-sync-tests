// SPDX-License-Identifier: GPL-2.0-or-later

package loglines_test

import (
	"bufio"
	"fmt"
	"os"
	"testing"

	. "github.com/onsi/ginkgo/v2"
	. "github.com/onsi/gomega"

	"github.com/openshift-kni/vse-sync-tests/collection_tools/pkg/loglines"
)

//nolint:unparam // its only one param for now but we might want more later
func loadLinesFromFile(path string, generation uint32) (*loglines.LineSlice, error) {
	reader, err := os.Open(path)
	if err != nil {
		return &loglines.LineSlice{}, fmt.Errorf("failed to open file %s %w", path, err)
	}
	defer reader.Close()

	scanner := bufio.NewScanner(reader)

	lines := make([]*loglines.ProcessedLine, 0)

	for scanner.Scan() {
		if err := scanner.Err(); err != nil {
			return &loglines.LineSlice{}, fmt.Errorf("failed to read line from %s %w", path, err)
		}

		line, err := loglines.ProcessLine(scanner.Text())
		if err != nil {
			return &loglines.LineSlice{}, fmt.Errorf("failed to process line from %s %w", path, err)
		}

		lines = append(lines, line)
	}

	return loglines.MakeSliceFromLines(lines, generation), nil
}

var _ = Describe("Dedup AB tests", func() {
	When("DedupAB is called on two line slices with complete overlap", func() { //nolint:dupl // don't want to dupl tests
		It("should return an empty list and a complete set of the lines", func() {
			lineSlice, err := loadLinesFromFile("test_files/all.log", 0)
			if err != nil {
				Panic()
			}

			dl1, dl2 := loglines.DedupAB(lineSlice.Lines, lineSlice.Lines)
			Expect(dl1).To(BeEmpty())
			Expect(dl2).To(Equal(lineSlice.Lines))
		})
	})
	When("DedupAB is called on two line slices with no overlap", func() { //nolint:dupl // don't want to dupl tests
		It("should return a both sets of the lines", func() {
			lineSlice, err := loadLinesFromFile("test_files/all.log", 0)
			if err != nil {
				Panic()
			}

			dl1, dl2 := loglines.DedupAB(lineSlice.Lines[:100], lineSlice.Lines[200:300])
			Expect(dl1).To(Equal(lineSlice.Lines[:100]))
			Expect(dl2).To(Equal(lineSlice.Lines[200:300]))
		})
	})
	When("DedupAB is called on two line slices with some overlap", func() { //nolint:dupl // don't want to dupl tests
		It("should return the first slice without the overlap and the second set of lines", func() {
			lineSlice, err := loadLinesFromFile("test_files/all.log", 0)
			if err != nil {
				Panic()
			}

			dl1, dl2 := loglines.DedupAB(lineSlice.Lines[:200], lineSlice.Lines[100:300])
			Expect(dl1).To(Equal(lineSlice.Lines[:100]))
			Expect(dl2).To(Equal(lineSlice.Lines[100:300]))
		})
	})
	When("DedupAB is called on two line slices when second is an extension of the first", func() { //nolint:dupl // don't want to dupl tests
		It("should return a empty set and a complete set", func() {
			lineSlice, err := loadLinesFromFile("test_files/all.log", 0)
			if err != nil {
				Panic()
			}

			dl1, dl2 := loglines.DedupAB(lineSlice.Lines[:200], lineSlice.Lines[:300])
			Expect(dl1).To(BeEmpty())
			Expect(dl2).To(Equal(lineSlice.Lines[:300]))
		})
	})
	When("cDedupAB is called on two line slices with when the second is an extension of the first, "+
		"but the first is missing the first line", func() { //nolint:dupl // don't want to dupl tests
		It("should return a empty set and a complete set", func() {
			lineSlice, err := loadLinesFromFile("test_files/all.log", 0)
			if err != nil {
				Panic()
			}

			dl1, dl2 := loglines.DedupAB(lineSlice.Lines[1:200], lineSlice.Lines[:300])
			Expect(dl1).To(BeEmpty())
			Expect(dl2).To(Equal(lineSlice.Lines[:300]))
		})
	})
	When("DedupAB is called on two line slices with first slice is missing every 3rd line", func() { //nolint:dupl // don't want to dupl tests
		It("should return an empty set and a complete set", func() {
			lineSlice, err := loadLinesFromFile("test_files/all.log", 0)
			if err != nil {
				Panic()
			}

			firstSet := make([]*loglines.ProcessedLine, 0)

			for i, line := range lineSlice.Lines[:200] {
				if i%3 == 0 {
					continue
				}

				firstSet = append(firstSet, line)
			}

			dl1, dl2 := loglines.DedupAB(firstSet, lineSlice.Lines[:300])
			Expect(dl1).To(BeEmpty())
			Expect(dl2).To(Equal(lineSlice.Lines[:300]))
		})
	})
	When("DedupAB is called on two line slices with second slice is missing every 3rd line", func() { //nolint:dupl // don't want to dupl tests
		It("should return an empty set and a complete set", func() {
			lineSlice, err := loadLinesFromFile("test_files/all.log", 0)
			if err != nil {
				Panic()
			}

			secondSet := make([]*loglines.ProcessedLine, 0)

			for i, line := range lineSlice.Lines[:300] {
				if i%3 == 0 {
					continue
				}

				secondSet = append(secondSet, line)
			}

			dl1, dl2 := loglines.DedupAB(secondSet, lineSlice.Lines[:300])
			Expect(dl1).To(BeEmpty())
			Expect(dl2).To(Equal(lineSlice.Lines[:300]))
		})
	})
	When("DedupAB is called where the overlap boundary falls on a repeated, byte-identical line", func() {
		It("should not duplicate the repeated line", func() {
			raw := []string{
				"2026-12-27T06:30:52.000000000Z line1",
				"2026-12-27T06:30:52.100000000Z Largest offset 13",
				"2026-12-27T06:30:52.100000000Z Largest offset 13",
				"2026-12-27T06:30:52.200000000Z line3",
				"2026-12-27T06:30:52.300000000Z line4",
				"2026-12-27T06:30:52.400000000Z line5",
			}

			lines := make([]*loglines.ProcessedLine, len(raw))

			for i, line := range raw {
				processed, err := loglines.ProcessLine(line)
				if err != nil {
					Panic()
				}

				lines[i] = processed
			}

			// Two overlapping fetches, with the overlap boundary landing
			// between the two identical "Largest offset 13" lines.
			dl1, dl2 := loglines.DedupAB(lines[0:4], lines[2:6])
			combined := loglines.MakeNewCombinedSlice(dl1, dl2)

			Expect(combined).To(Equal(lines))
		})
	})
})

func TestCommand(t *testing.T) {
	RegisterFailHandler(Fail)
	RunSpecs(t, "Loglines")
}
