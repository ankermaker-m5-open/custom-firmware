// Package conformance checks that a Marlin build answers on the wire the way
// the stock M5 firmware (V3.1.25) does. The expectations are the simulator's
// (tests/fakes), which is itself checked against captures from the printer.
// Every scenario runs against the simulator; when M5_NATIVE_FIRMWARE names a
// host build of the port (custom-firmware/marlin/scripts/native.sh), it runs
// against that program too, over its stdin and stdout.
package conformance

import (
	"bufio"
	"io"
	"os/exec"
	"regexp"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"custom-ankerm5/firmware/tests/fakes"
)

// board is a Marlin under test.
type board interface {
	// send writes bytes to the board's serial input.
	send(b []byte)
	// collect returns the lines printed until done reports true for what has
	// been collected so far, or until limit passes. Lines matching ignored
	// are dropped first.
	collect(limit time.Duration, done func([]string) bool) []string
}

// ignored are lines whose content or timing the two boards cannot share:
// the 3 s temperature report and its debug line (timing), and diagnostics
// printed by hardware the host build does not have (TMC drivers, nozzle board).
var ignored = []*regexp.Regexp{
	regexp.MustCompile(`^ T:`),
	regexp.MustCompile(`^echo: DEBUG:`),
	regexp.MustCompile(`^pin name is invalid$`),
}

func keep(l string) bool {
	return !slices.ContainsFunc(ignored, func(r *regexp.Regexp) bool { return r.MatchString(l) })
}

// temps blanks measured temperatures, which differ between boards.
var temps = regexp.MustCompile(`T:[0-9.]+ /([0-9.]+) B:[0-9.]+ /`)

func normalize(l string) string { return temps.ReplaceAllString(l, "T:_ /$1 B:_ /") }

// simBoard runs the simulator in virtual time.
type simBoard struct{ m *fakes.MarlinSim }

func (s simBoard) send(b []byte) { s.m.Feed(b) }

func (s simBoard) collect(limit time.Duration, done func([]string) bool) []string {
	var got []string
	const step = 10 * time.Millisecond
	for t := time.Duration(0); t < limit; t += step {
		s.m.Advance(step)
		got = append(got, lines(s.m.Output())...)
		if done(got) {
			break
		}
	}
	return got
}

func lines(b []byte) []string {
	var out []string
	for _, l := range strings.FieldsFunc(string(b), func(r rune) bool { return r == '\r' || r == '\n' }) {
		if keep(l) {
			out = append(out, normalize(l))
		}
	}
	return out
}

// procBoard runs a host build of the firmware in real time.
type procBoard struct {
	in io.WriteCloser

	mu   sync.Mutex
	out  []string
	more chan struct{}
}

func startProc(t *testing.T, path string) *procBoard {
	t.Helper()
	cmd := exec.Command("stdbuf", "-o0", path)
	cmd.Dir = t.TempDir() // the host build keeps its EEPROM in ./eeprom.dat
	in, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	p := &procBoard{in: in, more: make(chan struct{}, 1)}
	go func() {
		sc := bufio.NewScanner(out)
		for sc.Scan() {
			l := strings.TrimRight(sc.Text(), "\r")
			if l == "" || !keep(l) {
				continue
			}
			p.mu.Lock()
			p.out = append(p.out, normalize(l))
			p.mu.Unlock()
			select {
			case p.more <- struct{}{}:
			default:
			}
		}
	}()
	t.Cleanup(func() {
		_ = cmd.Process.Kill()
		_ = cmd.Wait()
	})
	// Boot output is not part of the contract; wait until the board is quiet.
	p.collect(10*time.Second, quietFor(p, 700*time.Millisecond))
	return p
}

func (p *procBoard) send(b []byte) { _, _ = p.in.Write(b) }

func (p *procBoard) collect(limit time.Duration, done func([]string) bool) []string {
	deadline := time.After(limit)
	var got []string
	for {
		p.mu.Lock()
		got, p.out = append(got, p.out...), nil
		p.mu.Unlock()
		if done(got) {
			return got
		}
		select {
		case <-p.more:
		case <-time.After(20 * time.Millisecond):
		case <-deadline:
			return got
		}
	}
}

// quietFor is a done func that fires once nothing new has arrived for d.
func quietFor(_ *procBoard, d time.Duration) func([]string) bool {
	n, since := -1, time.Now()
	return func(got []string) bool {
		if len(got) != n {
			n, since = len(got), time.Now()
		}
		return time.Since(since) >= d
	}
}
