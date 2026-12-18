package marlin

import (
	"strconv"
	"strings"
)

// Protocol lines the driver consumes itself. They are never emitted as events.
type (
	lineOK           struct{}
	lineRetry        struct{}
	lineCRCFailed    struct{ frame string }
	lineCollision    struct{}
	lineRepeat       struct{}
	lineWaiting      struct{}
	lineQueueFull    struct{}
	lineFrameTimeout struct{}
	lineFrameTooLong struct{}
)

// parseLine turns one line from the board, without its line ending, into a
// protocol line or an Event. Anything unrecognised is a Message.
func parseLine(s string) any {
	s = strings.TrimRight(s, "\r\n ")
	switch s {
	case "ok":
		return lineOK{}
	case "Request retry":
		return lineRetry{}
	case "crc collision...":
		return lineCollision{}
	case "Repeat packet":
		return lineRepeat{}
	case "waiting":
		return lineWaiting{}
	case "Insufficient queue space!":
		return lineQueueFull{}
	case "Multi pack recv timeout":
		return lineFrameTimeout{}
	case "Multi pack too long.":
		return lineFrameTooLong{}
	case "start":
		return Reset{}
	case "a-STOPDDD!":
		return Stopped{}
	}
	switch {
	case strings.HasPrefix(s, "Crc check failed,"):
		_, frame, _ := strings.Cut(strings.TrimPrefix(s, "Crc check failed,"), ",")
		return lineCRCFailed{frame: frame}
	case strings.HasPrefix(s, "+ringbuf:"):
		if r, ok := parseRingbuf(strings.TrimPrefix(s, "+ringbuf:")); ok {
			return r
		}
	case strings.HasPrefix(strings.TrimPrefix(strings.TrimSpace(s), "ok "), "T:"):
		if t, ok := parseTemps(strings.TrimPrefix(strings.TrimSpace(s), "ok ")); ok {
			return t
		}
	case strings.HasPrefix(s, "X:"):
		if p, ok := parsePosition(s); ok {
			return p
		}
	case strings.HasPrefix(s, "echo:M3003 V") && !strings.HasPrefix(s, "echo:M3003 V "):
		if v, err := strconv.Atoi(strings.TrimPrefix(s, "echo:M3003 V")); err == nil {
			return ProbeThreshold{Value: v}
		}
	case strings.Contains(s, "Printer halted") || strings.Contains(s, "kill() called"):
		return Halted{Line: s}
	case strings.HasPrefix(s, "Unknown command:"):
		return UnknownCommand{Cmd: strings.Trim(strings.TrimPrefix(s, "Unknown command:"), ` "`)}
	case strings.HasPrefix(s, "echo:Home ") && strings.HasSuffix(s, " First"):
		return NeedsHoming{Line: s}
	}
	return Message{Text: s}
}

func parseRingbuf(s string) (Ringbuf, bool) {
	f := strings.Split(s, ",")
	if len(f) != 3 {
		return Ringbuf{}, false
	}
	q, err1 := strconv.Atoi(f[0])
	c, err2 := strconv.Atoi(f[1])
	if err1 != nil || err2 != nil || (f[2] != "0" && f[2] != "1") {
		return Ringbuf{}, false
	}
	return Ringbuf{Queued: q, Capacity: c, Idle: f[2] == "1"}, true
}

// parseTemps reads "T:21.62 /0.00 B:22.81 /0.00 @:0 B@:0".
func parseTemps(s string) (Temps, bool) {
	f := strings.Fields(s)
	if len(f) != 6 {
		return Temps{}, false
	}
	var t Temps
	var errs [6]error
	t.Hotend, errs[0] = strconv.ParseFloat(strings.TrimPrefix(f[0], "T:"), 64)
	t.HotendTarget, errs[1] = strconv.ParseFloat(strings.TrimPrefix(f[1], "/"), 64)
	t.Bed, errs[2] = strconv.ParseFloat(strings.TrimPrefix(f[2], "B:"), 64)
	t.BedTarget, errs[3] = strconv.ParseFloat(strings.TrimPrefix(f[3], "/"), 64)
	t.HotendPower, errs[4] = strconv.Atoi(strings.TrimPrefix(f[4], "@:"))
	t.BedPower, errs[5] = strconv.Atoi(strings.TrimPrefix(f[5], "B@:"))
	for _, err := range errs {
		if err != nil {
			return Temps{}, false
		}
	}
	return t, strings.HasPrefix(f[2], "B:") && strings.HasPrefix(f[4], "@:")
}

// parsePosition reads "X:-1.00 Y:248.00 Z:-0.40 E:0.00 Count X:-128 ...".
func parsePosition(s string) (Position, bool) {
	head, _, _ := strings.Cut(s, " Count")
	f := strings.Fields(head)
	if len(f) != 4 {
		return Position{}, false
	}
	var v [4]float64
	for i, want := range []string{"X:", "Y:", "Z:", "E:"} {
		if !strings.HasPrefix(f[i], want) {
			return Position{}, false
		}
		n, err := strconv.ParseFloat(strings.TrimPrefix(f[i], want), 64)
		if err != nil {
			return Position{}, false
		}
		v[i] = n
	}
	return Position{X: v[0], Y: v[1], Z: v[2], E: v[3]}, true
}
