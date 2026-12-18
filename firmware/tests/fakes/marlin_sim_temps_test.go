package fakes_test

import (
	"regexp"
	"slices"
	"strings"
	"testing"
	"time"

	"custom-ankerm5/firmware/tests/fakes"
)

var tempLayerLine = regexp.MustCompile(`^(echo: (hotend|bed)temp count|=+hotend: shock|=+enter |TempErrorCode:|tr_state|check_heating|.*slide_window|.*segment|.*maxtemp error|Error:|echo:Heating|Heating)`)

func tempLines(got []string) []string {
	return slices.DeleteFunc(got, func(l string) bool { return !tempLayerLine.MatchString(l) })
}

// A heat-up from cold to 200 prints what the printer logged on 2026-12-08:
// the slide-window reports with the same counts (1, 16, 21, then 20 and 21
// alternately), then shock start, prestable and, 3 s later, stable.
func TestMarlinSim_HeatupReportsLikeStock(t *testing.T) {
	m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
	got := tempLines(send(m, 100*time.Second, "M104 S200"))
	count := regexp.MustCompile(`^echo: hotendtemp count (\d+), crr1 (\d+), cur (\d+)\.00$`)
	var counts []string
	i := 0
	for ; i < len(got) && count.MatchString(got[i]); i++ {
		counts = append(counts, count.FindStringSubmatch(got[i])[1])
	}
	if want := []string{"1", "16", "21", "20", "21", "20", "21"}; !slices.Equal(counts, want) {
		t.Fatalf("report counts %q, want %q (lines %q)", counts, want, got)
	}
	rest := got[i:]
	if len(rest) != 3 || !strings.HasPrefix(rest[0], "=========hotend: shock start: cur ") ||
		!strings.HasSuffix(rest[0], ", tar 200") ||
		rest[1] != "=============enter prestable state" || rest[2] != "===========enter stable state" {
		t.Fatalf("after the reports: %q", rest)
	}
}

// A hotend that stops heating is caught by the 20 s slide window: five
// failing seconds, then the stock error report and a halt.
func TestMarlinSim_StuckHotendHalts(t *testing.T) {
	m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
	send(m, 10*time.Second, "M104 S200")
	m.Inject(func(f fakes.Fault) { f.StickHotend() })
	m.Advance(40 * time.Second)
	got := tempLines(lines(m))
	n := slices.IndexFunc(got, func(l string) bool { return strings.HasPrefix(l, "TempErrorCode:") })
	if n < 5 || !strings.HasPrefix(got[n-1], "hotend: slide_window error: cnt 5, pre ") {
		t.Fatalf("no slide window error before the code: %q", got)
	}
	wantLines(t, got[n:], "TempErrorCode:1008", "Error:Heating failed , system stopped! Heater_ID:  E0",
		"echo:Heating Failed", "Heating Failed", "Error:Printer halted. kill() called!")
	m.Advance(time.Minute)
	if out := allLines(m); len(out) != 0 {
		t.Fatalf("halted board spoke: %q", out)
	}
}
