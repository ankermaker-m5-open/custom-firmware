package fakes_test

import (
	"bufio"
	"context"
	"errors"
	"io"
	"os"
	"regexp"
	"slices"
	"strings"
	"testing"
	"time"

	"custom-ankerm5/firmware/tests/fakes"
)

// send delivers one frame and returns the reply lines after d of virtual time.
func send(m *fakes.MarlinSim, d time.Duration, cmds ...string) []string {
	m.Feed(fakes.SimFrame(cmds...))
	m.Advance(d)
	return lines(m)
}

// lines returns the reply lines, without the board's 3 s temperature report.
func lines(m *fakes.MarlinSim) []string {
	return slices.DeleteFunc(allLines(m), func(l string) bool {
		return strings.HasPrefix(l, " T:") || strings.HasPrefix(l, "echo: DEBUG:")
	})
}

func allLines(m *fakes.MarlinSim) []string {
	return strings.FieldsFunc(string(m.Output()), func(r rune) bool { return r == '\r' || r == '\n' })
}

func wantLines(t *testing.T, got []string, want ...string) {
	t.Helper()
	if !slices.Equal(got, want) {
		t.Fatalf("got  %q\nwant %q", got, want)
	}
}

const tick = 10 * time.Millisecond

// Pairs captured from the real printer's log.
func TestSimCRC16_MatchesCapturedFrames(t *testing.T) {
	t.Parallel()
	for payload, want := range map[string]uint16{
		"M114": 0xE5FC, "M3003 V334": 0x3DA8, "G91": 0x0142, "G90": 0x1163,
		"G28 X Y Z": 0xC577, "M290 Z0.000": 0x9BBF, "M3035 H0": 0x4857,
		"M3011 S1": 0x098D, "G0 X10.0 F3000": 0x9F38, "M116": 0xC5BE,
		"G0 X-10.0 F3000": 0x7617, "M155 S3": 0x39C5, "M221": 0xB95A,
		"M420 S1": 0x8117, "M104 S200": 0x0E15,
	} {
		if got := fakes.SimCRC16(payload); got != want {
			t.Errorf("%s: %04X, want %04X", payload, got, want)
		}
	}
}

// Reply order as seen in the captured app log and probe traces.
func TestMarlinSim_RepliesMatchCaptures(t *testing.T) {
	t.Parallel()
	cases := []struct {
		cmd  string
		want []string
	}{
		{"M155 S0", []string{"ok", "+ringbuf:0,328,1"}},
		{"M3004", []string{"ok", "+ringbuf:1,328,0", "echo:M3004 2.0.3"}},
		{"M3005", []string{"ok", "+ringbuf:1,328,0", "echo:M3005,0"}},
		{"M3011 S0", []string{"ok", "+ringbuf:1,328,0", "ANKER_V8111_BOOT_V1.0.3"}},
		{"M3011 S1", []string{"ok", "+ringbuf:1,328,0", "ANKER_V8111_HW_V0.0.0_SW_V0.0.0"}},
		{"M221", []string{"ok", "+ringbuf:1,328,0", "echo:E0 Flow: 100%"}},
		{"M3003", []string{"ok", "+ringbuf:0,328,1", "echo:M3003 V 334", "echo:M3003 A0 0", "echo:M3003 A1 0", "echo:M3003 V334"}},
		{"M2021", []string{"ok", "+ringbuf:0,328,1"}},
		{"M3007", []string{"ok", "+ringbuf:1,328,0", `Unknown command: "M3007"`}},
		{"M115", []string{"ok", "+ringbuf:0,328,1", `Unknown command: "M115"`}},
		{"M3034", []string{"ok", "+ringbuf:0,328,1"}},
		{"M2022", []string{"ok", "+ringbuf:0,328,1", "echo:Home XY First"}},
		{"M114", []string{"X:-1.00 Y:248.00 Z:-0.40 E:0.00 Count X:-128 Y:31744 Z:0", "ok", "+ringbuf:1,328,0",
			"X:-1.00 Y:248.00 Z:-0.40 E:0.00 Count X:-128 Y:31744 Z:0"}},
		{"M105", []string{"ok", "+ringbuf:1,328,0", "ok T:22.00 /0.00 B:22.00 /0.00 @:0 B@:0"}},
	}
	for _, tc := range cases {
		t.Run(tc.cmd, func(t *testing.T) {
			t.Parallel()
			wantLines(t, send(fakes.NewMarlinSim(fakes.SimConfig{}), tick, tc.cmd), tc.want...)
		})
	}
}

func TestMarlinSim_HomingBlocksItsOkButNotUrgentCommands(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	transcript := fakes.SimG28Transcript(-1, 248, 0)
	early := send(m, 10*time.Second, "G28")
	wantLines(t, early, transcript[:len(early)]...) // the transcript so far, no "ok"
	got := withoutLines(send(m, tick, "M114"), transcript)
	if len(got) != 3 || got[1] != "ok" || got[2] != "+ringbuf:1,200,0" {
		t.Fatalf("M114 while homing: %q", got)
	}
	m.Advance(40 * time.Second)
	pos := "X:117.00 Y:117.00 Z:2.00 E:0.00 Count X:14976 Y:14976 Z:760"
	// 3 = the queued M114 plus homing's last two moves, still planned when it
	// reports (G28 alone read 2 live). The queued M114 then reports again.
	wantLines(t, withoutLines(lines(m), transcript), pos, "+ringbuf:3,328,0", "ok",
		"X:117.00 Y:117.00 Z:2.00 E:0.00 Count X:14976 Y:14976 Z:800")
}

// withoutLines drops the lines that appear in drop (such as the G28
// transcript) from ls.
func withoutLines(ls, drop []string) []string {
	return slices.DeleteFunc(ls, func(l string) bool { return slices.Contains(drop, l) })
}

// The simulated G28 transcript comes from the 2026-12-11 motion capture.
// Another G28, captured separately (probe_z_final.txt, started from the bed
// centre), prints the same lines in the same order; only measured values
// (axis positions, probe heights, counts) differ, and are masked here.
func TestMarlinSim_G28TranscriptMatchesAnotherCapture(t *testing.T) {
	t.Parallel()
	data, err := os.ReadFile(captureDir + "probe_z_final.txt")
	if err != nil {
		t.Fatal(err)
	}
	var captured []string
	in := false
	for _, l := range strings.Split(string(data), "\n") {
		l = strings.TrimSpace(strings.TrimRight(l, "\r"))
		switch {
		case strings.HasPrefix(l, "=== @G28*"):
			in = true
		case !in || l == "" || strings.HasPrefix(l, "echo: DEBUG:") || strings.HasPrefix(l, "T:"):
		case strings.HasPrefix(l, "X:117.00 Y:117.00 Z:2.00"): // the final position
			in = false
		default:
			captured = append(captured, l)
		}
	}
	mask := regexp.MustCompile(`-?\d+\.\d+|Z:\d+$`)
	sim := fakes.SimG28Transcript(117, 117, 0)
	if len(captured) != len(sim) {
		t.Fatalf("captured %d lines, simulated %d", len(captured), len(sim))
	}
	for i := range sim {
		// The capture tool indents lines, so leading spaces are not compared.
		if a, b := mask.ReplaceAllString(captured[i], "_"), mask.ReplaceAllString(strings.TrimSpace(sim[i]), "_"); a != b {
			t.Errorf("line %d: captured %q, simulated %q", i+1, captured[i], sim[i])
		}
	}
}

func TestMarlinSim_MotionNeedsHoming(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	if got := send(m, tick, "G1 X10 F3000"); !slices.Contains(got, "echo:Home XYZ First") {
		t.Fatalf("got %q", got)
	}
}

func TestMarlinSim_ColdExtrusion(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
	if got := send(m, tick, "G1 E5 F300"); !slices.Contains(got, "echo: cold extrusion prevented") {
		t.Fatalf("got %q", got)
	}
}

func TestMarlinSim_HeatAndWait(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	if got := send(m, 30*time.Second, "M109 S200"); slices.Contains(got, "ok") {
		t.Fatalf("M109 acknowledged before reaching temperature: %q", got)
	}
	m.Advance(60 * time.Second)
	if got := lines(m); !slices.Contains(got, "ok") {
		t.Fatalf("M109 never finished: %q", got)
	}
}

func TestMarlinSim_TemperatureReports(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	send(m, tick, "M155 S0")
	m.Advance(9 * time.Second)
	got := allLines(m)
	if len(got) != 6 || got[0] != " T:22.00 /0.00 B:22.00 /0.00 @:0 B@:0" || got[1] != "echo: DEBUG:23 0 0 0 1999 1749 endstop:0 0 0 0 0 0 0" {
		t.Fatalf("got %q", got)
	}
}

func TestMarlinSim_BadChecksum(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	m.Feed([]byte("@M114*0000\n"))
	wantLines(t, lines(m), "Request retry", "Crc check failed,0000 != E5FC,@M114*0000")
	if len(m.Received()) != 0 {
		t.Fatal("a corrupt frame was executed")
	}
}

func TestMarlinSim_FrameTimeout(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	m.Feed([]byte("@M11"))
	m.Advance(300 * time.Millisecond)
	wantLines(t, lines(m)) // The board notices only when the next byte arrives.
	got := send(m, tick, "M155 S0")
	wantLines(t, got, "Multi pack recv timeout", "Request retry", "ok", "+ringbuf:0,328,1")
}

func TestMarlinSim_FrameTooLong(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	m.Feed([]byte("@" + strings.Repeat("M", 1100)))
	if got := lines(m); len(got) < 2 || got[1] != "Multi pack too long." {
		t.Fatalf("got %q", got)
	}
}

// The trap a driver must handle: an identical long command sent twice on
// purpose is acknowledged but only runs once.
func TestMarlinSim_DropsRepeatedLongFrames(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
	send(m, tick, "G91")
	send(m, tick, "G1 X1.000 Y1.000 F3000")
	wantLines(t, send(m, 0, "G1 X1.000 Y1.000 F3000"), "ok", "crc collision...", "Repeat packet")
	if n := len(m.Received()); n != 2 {
		t.Fatalf("%d commands ran, want 2", n)
	}
	short := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
	send(short, tick, "G1 X1")
	send(short, tick, "G1 X1")
	if n := len(short.Received()); n != 2 {
		t.Fatalf("short repeats: %d commands ran, want 2", n)
	}
}

func TestMarlinSim_QueueFillsAndDrains(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true, QueueCapacity: 8})
	rejected := false
	for i := range 300 { // the planner takes 128 moves before the queue fills
		x := "G1 X0 F600"
		if i%2 == 0 {
			x = "G1 X100 F600"
		}
		if slices.Contains(send(m, tick, x), "Insufficient queue space!") {
			rejected = true
			break
		}
	}
	if !rejected {
		t.Fatal("queue never filled")
	}
	m.Advance(time.Hour)
	lines(m)
	wantLines(t, send(m, 0, "M2021"), "ok", "+ringbuf:0,136,1") // 8 + 128 planner moves
}

func TestMarlinSim_MultipleCommandsPerFrame(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
	wantLines(t, send(m, 0, "G91", "G1 X5 F3000", "G90"), "ok", "+ringbuf:3,328,0")
	if got := m.Received(); !slices.Equal(got, []string{"G91", "G1 X5 F3000", "G90"}) {
		t.Fatalf("got %q", got)
	}
}

func TestMarlinSim_PauseResumeKeepsQueue(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
	send(m, 0, "G1 X100 Y100 F600", "G1 X50 Y50 F600")
	m.Advance(tick)
	send(m, 0, "M400")
	send(m, time.Minute, "M2022")
	if got := send(m, tick, "M114"); !strings.HasPrefix(got[0], "X:10.00 Y:0.00") {
		t.Fatalf("not parked: %q", got)
	}
	send(m, time.Minute, "M2023")
	if got := send(m, tick, "M114"); !strings.HasPrefix(got[0], "X:50.00 Y:50.00") {
		t.Fatalf("did not return: %q", got)
	}
}

func TestMarlinSim_StopClearsAndCools(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
	send(m, 0, "M104 S200", "G1 X100 F60", "G1 X0 F60")
	wantLines(t, send(m, tick, "M2024"), "ok", "+ringbuf:3,328,0", "a-STOPDDD!")
	wantLines(t, send(m, 0, "M2021"), "ok", "+ringbuf:0,328,1")
	if got := send(m, tick, "M105"); !strings.Contains(strings.Join(got, "\n"), "/0.00 B:") {
		t.Fatalf("hotend still heating: %q", got)
	}
}

func TestMarlinSim_ThresholdWriteIsVisible(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{ProbeThreshold: 310})
	if got := send(m, tick, "M3003"); !slices.Contains(got, "echo:M3003 V310") || m.ThresholdWrites() != 0 {
		t.Fatalf("read: %q, writes %d", got, m.ThresholdWrites())
	}
	m.Advance(5 * time.Second)
	send(m, tick, "M3003 V310")
	if m.ThresholdWrites() != 1 {
		t.Fatal("write not counted")
	}
	if got := send(m, tick, "M3011 S1"); !slices.Contains(got, "ANKER_V8111_HW_V0.0.0_SW_V0.0.0") {
		t.Fatalf("nozzle board did not reset: %q", got)
	}
}

func TestMarlinSim_Faults(t *testing.T) {
	t.Parallel()
	t.Run("corrupt frames", func(t *testing.T) {
		t.Parallel()
		m := fakes.NewMarlinSim(fakes.SimConfig{})
		m.Inject(func(f fakes.Fault) { f.CorruptFrames(1) })
		if got := send(m, 0, "M114"); got[0] != "Request retry" {
			t.Fatalf("got %q", got)
		}
		if got := send(m, 0, "M114"); got[1] != "ok" {
			t.Fatalf("retry failed: %q", got)
		}
	})
	t.Run("unplug keeps printing", func(t *testing.T) {
		t.Parallel()
		m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
		send(m, tick, "G1 X100 F600", "G1 X0 F600")
		m.Inject(func(f fakes.Fault) { f.Unplug(5 * time.Second) })
		wantLines(t, send(m, 2*time.Second, "M114"))
		m.Advance(4 * time.Second)
		if got := send(m, 0, "M114"); !strings.HasPrefix(got[0], "X:0.00 Y:248.00") {
			t.Fatalf("position lost: %q", got)
		}
	})
	t.Run("scripted reboot", func(t *testing.T) {
		t.Parallel()
		m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
		m.At(5*time.Second, func(f fakes.Fault) { f.Reboot() })
		send(m, 4*time.Second, "M104 S200")
		m.Advance(2 * time.Second)
		lines(m)
		wantLines(t, send(m, 0, "M114"))
		m.Advance(2 * time.Second)
		wantLines(t, lines(m), "start", "hw_ver = 0")
		if got := send(m, tick, "G1 X1"); !slices.Contains(got, "echo:Home XYZ First") {
			t.Fatalf("homing survived a reboot: %q", got)
		}
	})
	t.Run("emergency stop halts until power-cycled", func(t *testing.T) {
		t.Parallel()
		m := fakes.NewMarlinSim(fakes.SimConfig{})
		wantLines(t, send(m, time.Minute, "M112"), "ok", "+ringbuf:1,328,0",
			"echo:M112 Shutdown", "M112 Shutdown", "Error:Printer halted. kill() called!")
		if got := allLines(m); len(got) != 0 {
			t.Fatalf("halted board spoke: %q", got)
		}
		wantLines(t, send(m, time.Second, "M2021"))
		m.Inject(func(f fakes.Fault) { f.Reboot() })
		m.Advance(3 * time.Second)
		wantLines(t, lines(m), "start", "hw_ver = 0")
	})
}

func TestMarlinPort_LiveReadWrite(t *testing.T) {
	t.Parallel()
	port := fakes.NewMarlinPort(fakes.NewMarlinSim(fakes.SimConfig{}), 100)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	done := make(chan error, 1)
	go func() { done <- port.Run(ctx) }()

	if _, err := port.Write(fakes.SimFrame("G28")); err != nil {
		t.Fatal(err)
	}
	r := bufio.NewScanner(port)
	for r.Scan() && r.Text() != "ok" {
	}
	if r.Text() != "ok" {
		t.Fatalf("homing never finished: %v", r.Err())
	}
	if err := port.Close(); err != nil {
		t.Fatal(err)
	}
	if err := <-done; err != nil {
		t.Fatalf("Run: %v", err)
	}
	if _, err := port.Write(nil); !errors.Is(err, io.ErrClosedPipe) {
		t.Fatalf("write after close: %v", err)
	}
}

// Live 2026-12-12 (reference/captures/marlin/dwell_timing_2026-12-12.txt):
// dwells end on time, and a command queued behind one runs after it.
func TestMarlinSim_DwellsEndOnTime(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	wantLines(t, send(m, 900*time.Millisecond, "G4 P1000"))
	m.Advance(200 * time.Millisecond)
	wantLines(t, lines(m), "+ringbuf:0,328,1", "ok")
	wantLines(t, send(m, time.Second, "G4 S3"))
	wantLines(t, send(m, tick, "M105"), "ok", "+ringbuf:1,328,0")
	m.Advance(2 * time.Second)
	wantLines(t, lines(m), "+ringbuf:1,328,0", "ok", "ok T:22.00 /0.00 B:22.00 /0.00 @:0 B@:0")
}

// Live 2026-12-12: M2024 during a dwell is acknowledged at once, but the
// stop waits for the dwell to end; M2025 replaces the dwell at once (live
// 2026-12-11, motion capture).
func TestMarlinSim_StopWaitsForTheRunningCommand(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	send(m, time.Second, "G4 S3")
	wantLines(t, send(m, tick, "M2024"), "ok", "+ringbuf:0,328,1")
	wantLines(t, send(m, time.Second, "M2021")) // deaf until the stop has run
	m.Advance(time.Second)
	wantLines(t, lines(m), "+ringbuf:0,328,1", "ok", "a-STOPDDD!", "ok", "+ringbuf:0,328,1")
	send(m, time.Second, "G4 S15")
	wantLines(t, send(m, tick, "M2025"), "ok", "+ringbuf:0,328,1",
		"Warning: Current command 2 is being overridden by command 17.", "+ringbuf:0,328,1", "ok", "a-STOPDDD!")
}

// Stock reads nothing while a resume runs its return sequence, until the
// commands kept at the pause are queued again, so commands sent right after
// M2023 run after them (re/notes.md "Pause and resume").
func TestMarlinSim_ResumeKeepsThePrintsOrder(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
	send(m, 0, "G90", "G1 X60 Y60 F600", "G1 X80 Y80 F600")
	send(m, 30*time.Second, "M2022") // parks once the planned moves finish
	send(m, tick, "M2023")
	send(m, tick, "G1 X100 Y100 F6000") // held until the kept commands are back
	m.Advance(time.Minute)
	lines(m)
	got := send(m, tick, "M114")
	if len(got) == 0 || !strings.HasPrefix(got[0], "X:100.00 Y:100.00") {
		t.Fatalf("after resume: %q", got)
	}
}

// Seen 2026-12-11: after M2022 the board read nothing for 22 s, until both
// planned moves had finished, then parked at X10 Y0.
func TestMarlinSim_PauseIsDeafUntilPlannedMovesFinish(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{Homed: true})
	send(m, tick, "G1 X60 Y60 F600", "G1 X170 Y170 F600")
	wantLines(t, send(m, 2*time.Second, "M2022"), "ok", "+ringbuf:2,328,1") // the two moves, as seen live
	wantLines(t, send(m, 5*time.Second, "M114"))
	wantLines(t, send(m, 5*time.Second, "M2024"))
	m.Advance(time.Minute)
	got := lines(m)
	// The held M114 reports the planned end, as the printer did; then M2024 runs.
	if len(got) == 0 || !strings.HasPrefix(got[0], "X:170.00 Y:170.00 Z:0.00") || !slices.Contains(got, "a-STOPDDD!") {
		t.Fatalf("held frames not run after parking: %q", got)
	}
}

// reference/captures/marlin/m503.txt: queued, then the settings dump.
func TestMarlinSim_M503MatchesStock(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	got := send(m, time.Second, "M503")
	if len(got) != 102 || got[0] != "ok" || got[1] != "+ringbuf:1,328,0" ||
		got[2] != "echo:  G21    ; Units in mm (mm)" || got[101] != "echo:  M4808 S10" ||
		!slices.Contains(got, "echo:  M851 X0 Y0 Z0.16") {
		t.Fatalf("M503 reply (%d lines): %q", len(got), got)
	}
}

// From the printer's own log: a frame holding only "M420 S1" gets no "ok" on
// arrival. M420 runs from the priority buffer as state command 18, reports
// the check, and closes itself with "+ringbuf" and "ok".
func TestMarlinSim_M420AcknowledgesWhenItHasRun(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	wantLines(t, send(m, tick, "M420 S1"), "is_state_cmd:M420 3 23",
		"echo:current bed leveling state: enabled-0, valid-1, new state-1",
		"echo:Bed Leveling ON", "echo:Fade Height 1.00", "+ringbuf:0,328,1", "ok")
}

// A state command in the priority buffer waits for the one running (G28 is
// number 4 and sets the machine state to 4); the check is reported once while
// it waits and again when it runs.
func TestMarlinSim_M420WaitsForHoming(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	send(m, 10*time.Second, "G28")
	wantLines(t, send(m, tick, "M420 S1"), "is_state_cmd:M420 4 4")
	m.Advance(40 * time.Second)
	pos := "X:117.00 Y:117.00 Z:2.00 E:0.00 Count X:14976 Y:14976 Z:760"
	wantLines(t, withoutLines(lines(m), fakes.SimG28Transcript(-1, 248, 0)), pos, "+ringbuf:2,328,1", "ok", "is_state_cmd:M420 3 23",
		"echo:current bed leveling state: enabled-1, valid-1, new state-1",
		"echo:Bed Leveling ON", "echo:Fade Height 1.00", "+ringbuf:2,328,1", "ok")
}

// M2025 names the command it replaces by its table number.
func TestMarlinSim_StopDuringHomingNamesG28(t *testing.T) {
	t.Parallel()
	m := fakes.NewMarlinSim(fakes.SimConfig{})
	send(m, 10*time.Second, "G28")
	wantLines(t, send(m, tick, "M2025"), "ok", "+ringbuf:0,200,1",
		"Warning: Current command 4 is being overridden by command 17.", "+ringbuf:0,328,1", "ok", "a-STOPDDD!")
}
