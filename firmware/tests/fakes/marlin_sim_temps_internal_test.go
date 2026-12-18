package fakes

import (
	"bufio"
	"os"
	"strconv"
	"strings"
	"testing"
	"time"
)

// readTempCapture reads the stock temperature-watch lines logged by the
// printer (reference/captures/marlin/temp_watch_lines.txt).
func readTempCapture(t *testing.T) (cooling [][]string, heatup []string) {
	t.Helper()
	f, err := os.Open("../../reference/captures/marlin/temp_watch_lines.txt")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	var cur *[]string
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		l := sc.Text()
		switch {
		case l == "" || strings.HasPrefix(l, "#"):
		case l == "== cooling":
			cooling = append(cooling, nil)
			cur = &cooling[len(cooling)-1]
		case l == "== heatup":
			cur = &heatup
		case cur != nil:
			*cur = append(*cur, l)
		}
	}
	if len(cooling) != 2 || len(heatup) != 10 {
		t.Fatalf("capture has %d cooling runs and %d heat-up lines", len(cooling), len(heatup))
	}
	return cooling, heatup
}

func captureField(t *testing.T, line, name string) float64 {
	t.Helper()
	i := strings.Index(line, name)
	if i < 0 {
		t.Fatalf("no %q in %q", name, line)
	}
	s := line[i+len(name):]
	if j := strings.IndexByte(s, ','); j >= 0 {
		s = s[:j]
	}
	v, err := strconv.ParseFloat(s, 32)
	if err != nil {
		t.Fatal(err)
	}
	return v
}

// The printer's logged cooling lines, replayed through the simulator's checks
// one second apart: each must come out byte for byte.
func TestSimTemps_CoolingMatchesStockLog(t *testing.T) {
	cooling, _ := readTempCapture(t)
	for _, run := range cooling {
		m := NewMarlinSim(SimConfig{})
		m.hotend.current = captureField(t, run[0], "base_temp: ")
		m.temps()
		m.now += 1040 * time.Millisecond
		m.temps() // takes the base ("err_count: 1", not in the log)
		m.out.Reset()
		for _, want := range run {
			m.hotend.current = captureField(t, want, "cur_temp: ")
			m.now += 1040 * time.Millisecond
			m.temps()
			if got := m.out.String(); got != want+"\r\n" {
				t.Fatalf("got  %q\nwant %q", got, want+"\r\n")
			}
			m.out.Reset()
		}
	}
}
