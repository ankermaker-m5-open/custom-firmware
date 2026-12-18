package fakes_test

import (
	"bufio"
	"encoding/json"
	"os"
	"regexp"
	"slices"
	"strings"
	"testing"
	"time"

	"custom-ankerm5/firmware/tests/fakes"
)

const captureDir = "../../reference/captures/marlin/"

type wireStep struct {
	Name      string  `json:"name"`
	Raw       string  `json:"raw"`
	NoNewline bool    `json:"no_newline"`
	Then      float64 `json:"then_newline_after"`
}

var temps = regexp.MustCompile(`T:[0-9.]+ /([0-9.]+) B:[0-9.]+ /`)

// TestMarlinSim_ReplaysPrinterCapture sends the steps that produced a capture
// from the real printer and expects the same replies. Temperatures and the
// 3 s report are left out, since they depend on the room and on timing.
func TestMarlinSim_ReplaysPrinterCapture(t *testing.T) {
	t.Parallel()
	var steps []wireStep
	b, err := os.ReadFile(captureDir + "wire_check_steps.json")
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(b, &steps); err != nil {
		t.Fatal(err)
	}
	want := readCapture(t, captureDir+"wire_check_2026-12-11.txt")

	m := fakes.NewMarlinSim(fakes.SimConfig{})
	for _, s := range steps {
		raw := s.Raw
		if !s.NoNewline {
			raw += "\n"
		}
		m.Feed([]byte(raw))
		if s.Then > 0 {
			m.Advance(time.Duration(s.Then * float64(time.Second)))
			m.Feed([]byte("\n"))
		}
		m.Advance(1500 * time.Millisecond)
		got := normalize(lines(m))
		if !slices.Equal(got, want[s.Name]) {
			t.Errorf("%s\n got  %q\n want %q", s.Name, got, want[s.Name])
		}
	}
}

func readCapture(t *testing.T, path string) map[string][]string {
	t.Helper()
	f, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	out := map[string][]string{}
	var step string
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		l := sc.Text()
		switch {
		case strings.HasPrefix(l, "=== "):
			step = strings.TrimSuffix(strings.TrimPrefix(l, "=== "), " ===")
			out[step] = []string{}
		case step != "" && strings.HasPrefix(l, "    "):
			out[step] = append(out[step], strings.TrimPrefix(l, "    "))
		}
	}
	for k, v := range out {
		v = slices.DeleteFunc(v, func(l string) bool {
			return strings.HasPrefix(l, " T:") || strings.HasPrefix(l, "echo: DEBUG:")
		})
		out[k] = normalize(v)
	}
	return out
}

func normalize(ls []string) []string {
	for i, l := range ls {
		ls[i] = temps.ReplaceAllString(l, "T:_ /$1 B:_ /")
	}
	return ls
}
