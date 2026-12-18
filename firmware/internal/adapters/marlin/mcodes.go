package marlin

import (
	"errors"
	"fmt"
	"strconv"
	"strings"
)

var (
	// ErrBadCommand is a command the frame format can't carry.
	ErrBadCommand = errors.New("marlin: malformed command")
	// ErrUnsafeCommand is a command the driver refuses to send.
	ErrUnsafeCommand = errors.New("marlin: unsafe command")
)

// Commands whose "ok" comes only when they finish. They go in a frame alone.
var blockingCodes = map[string]bool{
	"G4": true, "G28": true, "G29": true, "G30": true, "G36": true,
	"M48": true, "M109": true, "M190": true, "M303": true, "M400": true, "M420": true,
}

// Commands the driver sends only through its own methods.
var reservedCodes = map[string]string{
	"M112":  "use Emergency",
	"M2022": "use Pause",
	"M2023": "use Resume",
	"M2024": "use Stop",
	"M2025": "use Stop",
}

// code returns the command word in upper case, such as "G1" or "M3003".
func code(cmd string) string {
	word, _, _ := strings.Cut(strings.TrimSpace(cmd), " ")
	return strings.ToUpper(word)
}

// checkCommand rejects commands that break framing or are unsafe on this
// board. G4 is refused: dwells end on time, but on firmware V3.1.25 a stop
// sent during one waits for it to end, with the board deaf to serial
// meanwhile. Wait with M400 and a host-side timer instead.
func checkCommand(cmd string) error {
	c := strings.TrimSpace(cmd)
	if c == "" || strings.ContainsAny(c, ",*@;\r\n") || len(c) > maxPayload {
		return fmt.Errorf("%w: %q", ErrBadCommand, cmd)
	}
	switch word := code(c); {
	case word == "G4":
		return fmt.Errorf("%w: %q: dwells hang the board; use M400 and wait on the host", ErrUnsafeCommand, cmd)
	case word == "M3003" && hasParam(c, 'V'):
		return fmt.Errorf("%w: %q: writes the nozzle probe threshold", ErrUnsafeCommand, cmd)
	case reservedCodes[word] != "":
		return fmt.Errorf("%w: %q: %s", ErrUnsafeCommand, cmd, reservedCodes[word])
	case len(word) < 2 || (word[0] != 'G' && word[0] != 'M') || !isDigits(word[1:]):
		return fmt.Errorf("%w: %q", ErrBadCommand, cmd)
	}
	return nil
}

func hasParam(cmd string, letter byte) bool {
	for _, f := range strings.Fields(cmd)[1:] {
		if f[0] == letter || f[0] == letter+'a'-'A' {
			return true
		}
	}
	return false
}

func isDigits(s string) bool {
	_, err := strconv.Atoi(s)
	return err == nil
}
