package fakes

import "time"

// The stock firmware's temperature safety layer (ANKER_TEMP_WATCH), as read
// from the V3.1.25 binary (custom-firmware/marlin/re/notes.md, "Temperature
// safety layer") and checked against the printer's own log. The port has the
// same logic in Marlin/src/feature/anker/temp_watch_core.cpp; both are tested
// against the same logged lines. Only what a healthy old-nozzle-board M5
// (board revision 0, like the printer this was read from) does is modelled:
// the checks, their report lines, and the halt when one fails.

const (
	simTempSample   = 80 * time.Millisecond // a reading every 80 ms (8 samples of 10 ISR ticks)
	simHotendMaxC   = 275
	simBedMaxC      = 110
	simHotendHyst   = 4 // runaway hysteresis
	simBedHyst      = 2
	simHotendPeriod = 20 // runaway period, seconds
	simBedPeriod    = 60
)

type tempRunaway struct {
	cnt     int
	timer   time.Duration
	state   int
	running float32
}

type tempWatch struct {
	cnt    int
	target int
}

type tempSlide struct {
	init     bool
	timer    time.Duration
	idx, len int
	cnt      int
	buf      []float32
}

type tempOffWatch struct {
	errCount int
	start    bool
	base     float32
}

type simTempWatch struct {
	nextSample time.Duration
	errcode    [2]int
	tr         [2]tempRunaway

	shockLast                   float32
	shockStable, shockStep, tec int
	shockCnt                    int
	shockTarget                 int
	shockChanged                bool

	hotInit                   bool
	hotTimer                  time.Duration
	segLast                   float32
	segTotal, segTime, segErr int
	watch, ankerWatch         tempWatch
	hotSlide, bedSlide        tempSlide

	bedInit  bool
	bedTimer time.Duration
	bedWatch tempWatch

	hmax, hshort, hopen, bmax, bshort, bopen int

	offInit        bool
	offTimeout     time.Duration
	hotOff, bedOff tempOffWatch
}

func newSimTempWatch() simTempWatch {
	return simTempWatch{
		hotSlide: tempSlide{buf: make([]float32, 20)},
		bedSlide: tempSlide{buf: make([]float32, 150)},
	}
}

// pendingAt is the stock timer test: (int32)(now - t) < 0.
func pendingAt(now, t time.Duration) bool { return now < t }

// hotendTargetSet is the stock M104/M109 setter (and disable_all_heaters).
func (w *simTempWatch) hotendTargetSet(target int, celsius float32) {
	w.segLast, w.segTotal, w.segTime = celsius, 0, 0
	armed := 0
	if target != 0 {
		armed = 1
	}
	w.watch, w.ankerWatch = tempWatch{cnt: armed}, tempWatch{cnt: armed}
}

func (w *simTempWatch) bedTargetSet(target int) {
	armed := 0
	if target != 0 {
		armed = 1
	}
	w.bedWatch = tempWatch{cnt: armed}
}

// temps runs the layer every 80 ms of virtual time.
func (m *MarlinSim) temps() {
	w := &m.tw
	if m.now < w.nextSample {
		return
	}
	w.nextSample = m.now + simTempSample
	h := float32(m.hotend.current)
	b := float32(m.bed.current)
	ht, bt := int(m.hotend.target), int(m.bed.target)
	hci, bci := int(h), int(b)

	m.tempShock(h, ht)
	m.tempHotendSeconds(hci, ht)
	m.tempBedSeconds(bci, bt)
	m.tempRunaway(0, float32(ht), h, simHotendPeriod, simHotendHyst)
	m.tempRange(h, b)
	m.tempOffWatch(h, ht, b, bt)
	if w.errcode[0] != 0 {
		m.tempError(0, w.errcode[0])
		return
	}
	m.tempRunaway(1, float32(bt), b, simBedPeriod, simBedHyst)
	if w.errcode[1] != 0 {
		m.tempError(1, w.errcode[1])
	}
}

func (m *MarlinSim) tempRunaway(id int, target, current float32, periodS, hyst int) {
	r := &m.tw.tr[id]
	if r.running != target {
		r.running = target
		r.state = 0
		if target > 0 {
			r.state = 1
		}
	}
	switch r.state {
	case 0:
		r.cnt = 0
	case 1:
		if r.running > current {
			return
		}
		r.timer = m.now + 3*time.Second
		r.state = 2
		m.say("=============enter prestable state")
	case 2:
		if r.running-float32(hyst) > current {
			r.cnt++
			r.state = 1
			if id == 0 {
				m.say("TempErrorCode:1002")
			} else {
				m.say("TempErrorCode:1013")
			}
			m.say("tr_state error: fallback, cnt %d, id %d, cur %f, tar %f", r.cnt, id, current, r.running)
		} else if !pendingAt(m.now, r.timer) {
			r.state = 3
			m.say("===========enter stable state")
		}
	case 3:
		if r.running-float32(hyst) > current {
			if !pendingAt(m.now, r.timer) {
				r.state = 4
			}
		} else {
			r.timer = m.now + time.Duration(periodS)*time.Second
		}
	case 4:
		m.tw.errcode[id] = 8
		m.say("==============enter runaway state")
	}
}

func (m *MarlinSim) tempShock(c float32, t int) {
	w := &m.tw
	if w.shockTarget != t {
		w.shockTarget, w.shockChanged = t, true
	}
	if w.shockStep == 0 {
		if t >= 1 && c >= float32(t-3) && c <= float32(t+3) {
			if w.shockStable++; w.shockStable >= 20 {
				w.shockStable, w.shockChanged, w.shockLast, w.shockStep, w.shockCnt = 0, false, c, 1, 0
				m.say("=========hotend: shock start: cur %.2f, tar %d", c, t)
			}
		} else {
			w.shockStable = 0
		}
		return
	}
	switch {
	case w.shockChanged:
		w.shockCnt, w.shockStable, w.shockStep = 0, 0, 0
	case c < float32(t-15) || c > float32(t+15):
		w.shockCnt++
		m.say("========hotend: shock error: cnt %d, cur %.2f, tar %.2f, last %.2f", w.shockCnt, c, float32(t), w.shockLast)
		if w.shockCnt >= 50 {
			w.tec++
			m.say("========hotend: shock error: temp_error_count %d", w.tec)
			if w.tec >= 5 {
				w.errcode[0] = 9
			}
		}
		w.shockStable = 0
	default:
		if w.shockStable++; w.shockStable >= 20 {
			w.shockStable, w.shockCnt, w.shockLast = 0, 0, c
		}
	}
}

func (m *MarlinSim) tempWatchCheck(w *tempWatch, id, ci, t, period, increase, code int) {
	switch {
	case w.cnt == 0:
	case w.cnt < period+1:
		w.cnt++
	case w.target <= ci:
		if t != 0 && t-4 > ci+increase {
			w.target = ci + increase
		}
		w.cnt = 1
	case w.target >= t:
		w.cnt++
	default:
		m.say("check_heating_increase error %d, %d, %d, %d", w.cnt, ci, t, w.target)
		m.tw.errcode[id] = code
		w.cnt++
	}
}

func (m *MarlinSim) tempHotendSeconds(ci, t int) {
	w := &m.tw
	if !w.hotInit {
		w.hotInit, w.hotTimer = true, m.now
	}
	if !w.hotSlide.init {
		w.hotSlide.init, w.hotSlide.timer = true, m.now
	}
	if !pendingAt(m.now, w.hotTimer) {
		w.hotTimer = m.now + time.Second
		fc := float32(ci)
		if ci >= 100 && t >= 100 && !(float32(t)-10-1 < fc) {
			w.segTime++
			need := float32(4)
			if ci > 270 {
				need = 2
			} else if ci > 240 {
				need = 3
			}
			if fc-w.segLast >= need {
				w.segTotal += w.segTime
				w.segLast, w.segErr, w.segTime = fc, 0, 0
			} else if w.segTime >= 6 {
				w.segTotal += w.segTime
				w.segErr++
				m.say("%s: segment error: cnt %d, last %.2f, cur %.2f, tar %.2f, total_time %d",
					"hotend", w.segErr, w.segLast, float32(ci), float32(t), w.segTotal)
				if w.segErr >= 4 {
					w.errcode[0] = 10
				}
				w.segLast, w.segTime = fc, 0
			}
			limit := float32(105)
			if t > 260 {
				limit = (float32(t)-260)*0.5 + 105
			}
			if !(limit >= float32(w.segTotal)) {
				w.errcode[0] = 10
				m.say("%s: segment total_time error: total_time %d", "hotend", w.segTotal)
			}
		} else {
			w.segLast, w.segTotal, w.segTime = fc, 0, 0
		}
		m.tempWatchCheck(&w.watch, 0, ci, t, 20, 5, 12)
		m.tempWatchCheck(&w.ankerWatch, 0, ci, t, 60, 40, 12)
	}
	m.tempSlide(&w.hotSlide, ci, t, "echo: hotendtemp count %d, crr1 %d, cur %.2f",
		"hotend: slide_window error: cnt %d, pre %3.1f, cur %d", 5, 5, 0)
}

func (m *MarlinSim) tempBedSeconds(ci, t int) {
	w := &m.tw
	if !w.bedInit {
		w.bedInit, w.bedTimer = true, m.now
	}
	if !w.bedSlide.init {
		w.bedSlide.init, w.bedSlide.timer = true, m.now
	}
	if !pendingAt(m.now, w.bedTimer) {
		w.bedTimer = m.now + time.Second
		m.tempWatchCheck(&w.bedWatch, 1, ci, t, 150, 2, 13)
	}
	m.tempSlide(&w.bedSlide, ci, t, "echo: bedtemp count %d, crr1 %d, cur %.1f",
		"bed: slide_window error: cnt %d, pre %3.1f, cur %d", 2, 37, 1)
}

func (m *MarlinSim) tempSlide(s *tempSlide, ci, t int, countFmt, errFmt string, rise float32, limit, id int) {
	if !(t >= 1 && t-4 > ci) {
		s.timer, s.cnt, s.idx, s.len = m.now, 0, 0, 0
		return
	}
	if pendingAt(m.now, s.timer) {
		return
	}
	s.timer = m.now + time.Second
	size := len(s.buf)
	fc := float32(ci)
	s.buf[s.idx] = fc
	s.idx = (s.idx + 1) % size
	if s.len > size {
		s.len = size
	} else {
		s.len++
	}
	if s.idx%15 == 1 {
		m.say(countFmt, s.len, ci, s.buf[s.idx])
	}
	if s.len < size {
		return
	}
	pre := s.buf[s.idx]
	if fc-pre >= rise {
		s.cnt = 0
		return
	}
	s.cnt++
	m.say(errFmt, s.cnt, pre, ci)
	if s.cnt >= limit {
		m.tw.errcode[id] = 14
	}
}

func (m *MarlinSim) tempRange(h, b float32) {
	w := &m.tw
	count := func(bad bool, n *int, id, code int) {
		if !bad {
			*n = 0
			return
		}
		if *n++; *n >= 20 {
			w.errcode[id] = code
		}
	}
	if h >= simHotendMaxC {
		w.hmax++
		m.say("hotend: maxtemp error: cnt %d, cur %.2f, maxtemp %d", w.hmax, h, simHotendMaxC)
		if w.hmax >= 20 {
			w.errcode[0] = 2
		}
	} else {
		w.hmax = 0
	}
	count(h >= 712.9, &w.hshort, 0, 2)
	count(h <= 0.1, &w.hopen, 0, 1)
	if b > simBedMaxC {
		w.bmax++
		m.say("bed: maxtemp error: cnt %d, cur %.2f, maxtemp %d", w.bmax, b, simBedMaxC)
		if w.bmax >= 20 {
			w.errcode[1] = 2
		}
	} else {
		w.bmax = 0
	}
	count(b >= 299.9, &w.bshort, 1, 2)
	count(b <= -14.9, &w.bopen, 1, 1)
}

// tempOffWatch is the once-a-second check for a heater that heats while
// switched off. Only its report lines are modelled: a heater that runs away
// with no target is not something the simulated heaters do.
func (m *MarlinSim) tempOffWatch(h float32, ht int, b float32, bt int) {
	w := &m.tw
	if !w.offInit {
		w.offInit, w.offTimeout = true, m.now
	}
	if !(m.now-w.offTimeout > time.Second) {
		return
	}
	w.offTimeout = m.now
	o := &w.hotOff
	if !(h > 80 && ht <= 29 && h > float32(ht+30)) {
		*o = tempOffWatch{}
	} else {
		if h >= o.base+3 {
			if !o.start {
				o.base, o.start = h, true
			}
			o.errCount++
		} else {
			o.errCount = 0
		}
		m.say("=============hotend: err_count: %d, cur_temp: %f, target_temp: %f, base_temp: %f", o.errCount, h, float32(ht), o.base)
	}
	o = &w.bedOff
	if !(b > 50 && bt <= 29 && b > float32(bt)+20) {
		*o = tempOffWatch{}
	} else if b >= o.base+3 {
		if !o.start {
			o.base, o.start = b, true
		}
		o.errCount++
		m.say("bed: err_count: %d, cur_temp: %f, target_temp: %f, base_temp: %f", o.errCount, b, float32(bt), o.base)
	} else {
		o.errCount = 0
	}
}

// tempError reports a failed check the way the stock dispatcher (0x080506ac)
// does, then halts like M112.
func (m *MarlinSim) tempError(id, code int) {
	runaway, heating := "THERMAL RUNAWAY", "Heating Failed"
	rows := map[int][3]string{
		1:  {"TempErrorCode:1004", "TempErrorCode:1015", "Err: MINTEMP"},
		2:  {"TempErrorCode:1003", "TempErrorCode:1014", "Err: MAXTEMP"},
		8:  {"TempErrorCode:1007", "TempErrorCode:1017", runaway},
		9:  {"TempErrorCode:1009", "TempErrorCode:1019", runaway},
		10: {"TempErrorCode:1010", "", heating},
		12: {"hotend: watch error\r\nTempErrorCode:1005", "bed: watch error\r\nTempErrorCode:1015", heating},
		13: {"hotend: anker watch error\r\nTempErrorCode:1006", "bed: watch error\r\nTempErrorCode:1016", heating},
		14: {"TempErrorCode:1008", "TempErrorCode:1018", heating},
	}
	r := rows[code]
	if line := r[id]; line != "" {
		m.say("%s", line)
	}
	serial := "Heating failed"
	switch code {
	case 1:
		serial = "MINTEMP triggered"
	case 2:
		serial = "MAXTEMP triggered"
	}
	who := "E0"
	if id == 1 {
		who = "bed"
	}
	m.say("Error:%s %s %s", serial, ", system stopped! Heater_ID: ", who)
	m.say("echo:%s", r[2])
	m.say("%s", r[2])
	m.say("Error:Printer halted. kill() called!")
	m.kill()
}
