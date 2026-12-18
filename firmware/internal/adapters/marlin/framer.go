package marlin

import (
	"fmt"
	"strings"
)

const (
	// maxPayload keeps a frame well under the board's 1022-byte limit.
	maxPayload = 960
	// maxFrameCmds caps commands per frame; the board took 199 when idle.
	maxFrameCmds = 64
	// queueReserve is ringbuf space left free, for urgent frames and for the
	// capacity drop (328 to 200) seen while homing.
	queueReserve = 8
)

// framer builds "@<payload>*<CRC16>\n" frames. The board silently drops a
// frame equal to the last one it accepted, so framer makes sure the next
// payload differs, by trailing spaces, which the board ignores.
type framer struct {
	lastAccepted string
}

func (f *framer) payload(cmds []string) string {
	p := strings.Join(cmds, ",")
	for p == f.lastAccepted {
		p += " "
	}
	return p
}

func (f *framer) accepted(payload string) { f.lastAccepted = payload }

func encodeFrame(payload string) []byte {
	return []byte(fmt.Sprintf("@%s*%04X\n", payload, crc16(payload)))
}

// crc16 is CRC-16/XMODEM, as the board computes it over the payload.
func crc16(payload string) uint16 {
	var crc uint16
	for i := 0; i < len(payload); i++ {
		crc ^= uint16(payload[i]) << 8
		for range 8 {
			if crc&0x8000 != 0 {
				crc = crc<<1 ^ 0x1021
			} else {
				crc <<= 1
			}
		}
	}
	return crc
}
