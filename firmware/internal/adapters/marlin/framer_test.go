package marlin

import (
	"errors"
	"testing"
)

func TestCRC16MatchesBoard(t *testing.T) {
	t.Parallel()
	for payload, want := range map[string]uint16{
		"M114": 0xE5FC, "M3003 V334": 0x3DA8, "M2021": 0x71B3, "G28": 0x4C91, "M155 S0": 0x09A6,
	} {
		if got := crc16(payload); got != want {
			t.Errorf("crc16(%q) = %04X, want %04X", payload, got, want)
		}
	}
	if got := string(encodeFrame("M114")); got != "@M114*E5FC\n" {
		t.Errorf("frame = %q", got)
	}
}

func TestFramerNeverRepeatsLastPayload(t *testing.T) {
	t.Parallel()
	var f framer
	move := []string{"G1 X10.000 Y0.000 F1200"}
	first := f.payload(move)
	f.accepted(first)
	second := f.payload(move)
	f.accepted(second)
	third := f.payload(move)
	if first == second || second == third || first != third {
		t.Fatalf("payloads %q %q %q", first, second, third)
	}
}

func TestCheckCommand(t *testing.T) {
	t.Parallel()
	tests := []struct {
		cmd  string
		want error
	}{
		{"G1 X10 F3000", nil},
		{"M3003", nil},
		{"m105", nil},
		{"G28", nil},
		{"G4 S3", ErrUnsafeCommand},
		{"G4", ErrUnsafeCommand},
		{"M3003 V334", ErrUnsafeCommand},
		{"M3003 v0", ErrUnsafeCommand},
		{"M112", ErrUnsafeCommand},
		{"M2024", ErrUnsafeCommand},
		{"M2022", ErrUnsafeCommand},
		{"G1 X1,G1 X2", ErrBadCommand},
		{"G1 X1 ; comment", ErrBadCommand},
		{"M117 a*b", ErrBadCommand},
		{"", ErrBadCommand},
		{"hello", ErrBadCommand},
	}
	for _, tc := range tests {
		if err := checkCommand(tc.cmd); !errors.Is(err, tc.want) {
			t.Errorf("checkCommand(%q) = %v, want %v", tc.cmd, err, tc.want)
		}
	}
}
