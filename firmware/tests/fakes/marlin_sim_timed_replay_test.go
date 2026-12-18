package fakes_test

import (
	"bufio"
	"math"
	"os"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"

	"custom-ankerm5/firmware/tests/fakes"
)

// A timestamped capture: "  12.34 >>> name: cmd" is a frame sent at 12.34 s,
// "  12.40   text" is a line the board printed at 12.40 s.
var (
	capStep = regexp.MustCompile(`^\s*([0-9.]+) >>> (.*): (\S.*)$`)
	// The capture script shortens long frames to "A,B,...,... (N cmds)".
	capShort = regexp.MustCompile(`^([^,]+),.*\.\.\. \((\d+) cmds\)$`)
	capPos   = regexp.MustCompile(`^X:(-?[0-9.]+) Y:(-?[0-9.]+) Z:(-?[0-9.]+) E:(-?[0-9.]+) Count .*$`)
	capLine  = regexp.MustCompile(`^\s*([0-9.]+)   (.*)$`)
)

// Lines the simulator does not reproduce yet. Each pattern is a known gap,
// listed in the simulator's doc comment; the replay checks everything else.
var notModeled = []*regexp.Regexp{
	regexp.MustCompile(`^ T:`),                 // 3 s report: timing depends on boot time
	regexp.MustCompile(`^echo: DEBUG:`),        // 3 s report, second line
	regexp.MustCompile(`^pin name is invalid`), // stock firmware noise
}

type timedStep struct {
	at   time.Duration
	name string
	cmd  string
	want []string
}

func readTimedCapture(t *testing.T, path string) []timedStep {
	t.Helper()
	f, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	var steps []timedStep
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		l := sc.Text()
		if m := capStep.FindStringSubmatch(l); m != nil {
			s, _ := strconv.ParseFloat(m[1], 64)
			cmd := m[3]
			if sh := capShort.FindStringSubmatch(cmd); sh != nil {
				n, _ := strconv.Atoi(sh[2])
				cmd = strings.TrimSuffix(strings.Repeat(sh[1]+",", n), ",")
			}
			steps = append(steps, timedStep{at: time.Duration(s * float64(time.Second)), name: m[2], cmd: cmd})
			continue
		}
		if m := capLine.FindStringSubmatch(l); m != nil && len(steps) > 0 {
			last := &steps[len(steps)-1]
			last.want = append(last.want, m[2])
		}
	}
	return steps
}

func modeled(ls []string) []string {
	return normalize(slices.DeleteFunc(ls, func(l string) bool {
		return slices.ContainsFunc(notModeled, func(r *regexp.Regexp) bool { return r.MatchString(l) })
	}))
}

// TestMarlinSim_ReplaysMotionCapture sends each frame of the live motion
// check at the time it was sent and compares what the board printed until
// the next frame.
func TestMarlinSim_ReplaysMotionCapture(t *testing.T) {
	t.Parallel()
	steps := readTimedCapture(t, captureDir+"motion_check_2026-12-11.txt")
	if len(steps) == 0 {
		t.Fatal("no steps in capture")
	}
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	for i, s := range steps {
		m.Advance(s.at - m.Now())
		lines(m) // anything before this frame belongs to the previous step
		m.Feed(fakes.SimFrame(s.cmd))
		end := s.at + 5*time.Second
		if i+1 < len(steps) {
			end = steps[i+1].at - time.Millisecond
		}
		m.Advance(end - m.Now())
		got, want := modeled(allLines(m)), modeled(s.want)
		if timingDependent[s.name] {
			got, want = blankCounts(got), blankCounts(want)
		}
		if !sameLines(got, want) {
			t.Errorf("%s (%s)\n got  %q\n want %q", s.name, s.cmd, got, want)
		}
	}
}

// timingDependent names steps whose "+ringbuf" counts depend on how the
// board's main loop interleaves reading serial with running commands, which
// the simulator does not model to the millisecond. After a pause, the
// printer acknowledged the held frames with 5 queued; the count is only
// compared in shape.
var timingDependent = map[string]bool{"resume": true}

var ringbufCount = regexp.MustCompile(`^\+ringbuf:\d+,`)

func blankCounts(ls []string) []string {
	out := make([]string, len(ls))
	for i, l := range ls {
		out[i] = ringbufCount.ReplaceAllString(l, "+ringbuf:_,")
	}
	return out
}

// sameLines compares lines exactly, except that position reports may differ
// by up to 1.5 mm: where the head stops after M2024 depends on acceleration,
// which the simulator does not model.
func sameLines(got, want []string) bool {
	if len(got) != len(want) {
		return false
	}
	for i := range got {
		if got[i] == want[i] {
			continue
		}
		g, w := capPos.FindStringSubmatch(got[i]), capPos.FindStringSubmatch(want[i])
		if g == nil || w == nil {
			return false
		}
		for k := 1; k <= 4; k++ {
			a, _ := strconv.ParseFloat(g[k], 64)
			b, _ := strconv.ParseFloat(w[k], 64)
			if math.Abs(a-b) > 1.5 {
				return false
			}
		}
	}
	return true
}
