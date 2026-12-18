package marlin

import (
	"reflect"
	"testing"
)

// Lines are from reference/captures/marlin/*2026-12-11.txt.
func TestParseLine(t *testing.T) {
	t.Parallel()
	tests := []struct {
		line string
		want any
	}{
		{"ok\r\n", lineOK{}},
		{"+ringbuf:4,328,0", Ringbuf{Queued: 4, Capacity: 328, Idle: false}},
		{"+ringbuf:0,200,1", Ringbuf{Queued: 0, Capacity: 200, Idle: true}},
		{" T:21.62 /0.00 B:22.81 /0.00 @:0 B@:0", Temps{Hotend: 21.62, Bed: 22.81}},
		{"ok T:210.00 /210.00 B:60.10 /60.00 @:127 B@:0", Temps{Hotend: 210, HotendTarget: 210, Bed: 60.1, BedTarget: 60, HotendPower: 127}},
		{"X:-1.00 Y:248.00 Z:-0.40 E:0.00 Count X:-128 Y:31744 Z:0", Position{X: -1, Y: 248, Z: -0.4}},
		{"echo:M3003 V334", ProbeThreshold{Value: 334}},
		{"echo:M3003 V 334", Message{Text: "echo:M3003 V 334"}},
		{"Request retry", lineRetry{}},
		{"Crc check failed,0000 != E5FC,@M114*0000", lineCRCFailed{frame: "@M114*0000"}},
		{"crc collision...", lineCollision{}},
		{"Repeat packet", lineRepeat{}},
		{"waiting", lineWaiting{}},
		{"Insufficient queue space!", lineQueueFull{}},
		{"Multi pack recv timeout", lineFrameTimeout{}},
		{"Multi pack too long.", lineFrameTooLong{}},
		{"Error:Printer halted. kill() called!", Halted{Line: "Error:Printer halted. kill() called!"}},
		{"start", Reset{}},
		{"a-STOPDDD!", Stopped{}},
		{`Unknown command: "M115"`, UnknownCommand{Cmd: "M115"}},
		{"echo:Home XY First", NeedsHoming{Line: "echo:Home XY First"}},
		{"X-STOPDDD!", Message{Text: "X-STOPDDD!"}},
		{" T:21.75 /0.00 B:23.11 /0.00 @:0ndstop:0 0 0", Message{Text: " T:21.75 /0.00 B:23.11 /0.00 @:0ndstop:0 0 0"}},
		{"+ringbuf:4,328", Message{Text: "+ringbuf:4,328"}},
	}
	for _, tc := range tests {
		t.Run(tc.line, func(t *testing.T) {
			t.Parallel()
			if got := parseLine(tc.line); !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("got %#v, want %#v", got, tc.want)
			}
		})
	}
}
