package fakes

import (
	"fmt"
	"strconv"
	"strings"
	"time"
)

const (
	simMaxFrame = 1022
	// The board only checks frames longer than this for repeats, and compares
	// only this many leading bytes.
	simRepeatMinStar = 16
	simRepeatPrefix  = 24
)

// simReceiver is the board's frame parser for "@<cmd>[,<cmd>...]*<CRC16>\n".
type simReceiver struct {
	buf      []byte
	star     int // index of '*' in buf, 0 until seen
	started  time.Duration
	lastCRC  int
	lastHead string
}

func (r *simReceiver) receive(m *MarlinSim, c byte) {
	r.expire(m)
	if len(r.buf) == 0 {
		if c == '@' {
			r.buf, r.star, r.started = append(r.buf, c), 0, m.now
		}
		return // Bytes outside a frame are line endings or noise.
	}
	if r.star > 0 && len(r.buf)-r.star > 4 {
		frame, star := string(r.buf), r.star
		r.buf = r.buf[:0]
		r.process(m, frame, star)
		return
	}
	if c == '*' && r.star == 0 {
		r.star = len(r.buf)
	}
	r.buf = append(r.buf, c)
	if len(r.buf) > simMaxFrame {
		r.buf = r.buf[:0]
		m.say("Request retry")
		m.say("Multi pack too long.")
	}
}

func (r *simReceiver) expire(m *MarlinSim) {
	if len(r.buf) > 0 && m.now-r.started > simFrameTimeout {
		r.buf = r.buf[:0]
		m.say("Multi pack recv timeout")
		m.say("Request retry")
	}
}

func (r *simReceiver) process(m *MarlinSim, frame string, star int) {
	payload := frame[1:star]
	want := int(SimCRC16(payload))
	got64, err := strconv.ParseUint(frame[star+1:], 16, 16)
	got := int(got64)
	if err != nil {
		got = 0 // The board reads a non-hex checksum as 0000.
	}
	if m.corruptNext > 0 {
		m.corruptNext--
		got = want ^ 0x0101
	}
	if got != want {
		m.say("Request retry")
		m.say("Crc check failed,%04X != %04X,%s", got&0xFFFF, want, frame)
		return
	}

	// The board checks room against the queue alone (200 - queued), so a
	// 200-command frame is refused even when the queue is empty.
	cmds := strings.Split(payload, ",")
	if m.cfg.QueueCapacity-m.queued() <= len(cmds) {
		m.sayRingbuf()
		if strings.HasPrefix(payload, "M2021") {
			m.say("ok")
			r.lastCRC = -1
			return
		}
		m.say("waiting")
		m.say("Insufficient queue space!")
		return
	}

	// A repeated long frame is acknowledged but thrown away, even when the
	// sender really meant to send the same command twice.
	head := frame[:min(len(frame), simRepeatPrefix)]
	if got == r.lastCRC && star > simRepeatMinStar {
		m.say("ok")
		m.say("crc collision...")
		if head == r.lastHead {
			m.say("Repeat packet")
			return
		}
	}
	r.lastCRC, r.lastHead = got, head
	m.accept(cmds)
}

// SimCRC16 is CRC-16/XMODEM, as the board computes it over the frame payload.
func SimCRC16(payload string) uint16 {
	var crc uint16
	for i := range len(payload) {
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

// SimFrame wraps commands the way Anker's Linux app does.
func SimFrame(cmds ...string) []byte {
	payload := strings.Join(cmds, ",")
	return []byte(fmt.Sprintf("@%s*%04X\n", payload, SimCRC16(payload)))
}
