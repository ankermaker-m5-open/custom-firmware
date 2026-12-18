// Host tests for the temperature safety layer (Marlin/src/feature/anker/temp_watch_core.*).
// Build and run: marlin/tests/run.sh
//
// Expected lines come from two places: the printer's own log of what the
// stock V3.1.25 firmware sent (firmware/reference/captures/marlin/
// temp_watch_lines.txt, the program's argument), and the decoded binary
// (re/notes.md, "Temperature safety layer").
#include "feature/anker/temp_watch_core.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

// The capture: sections "== cooling" (one per run) and "== heatup".
struct Capture { std::vector<std::vector<std::string>> cooling; std::vector<std::string> heatup; };
static Capture capture;
static bool load_capture(const char *path) {
  std::ifstream in(path);
  std::vector<std::string> *cur = nullptr;
  for (std::string l; std::getline(in, l);) {
    if (l.empty() || l[0] == '#') continue;
    if (l == "== cooling") { capture.cooling.emplace_back(); cur = &capture.cooling.back(); }
    else if (l == "== heatup") cur = &capture.heatup;
    else if (cur) cur->push_back(l);
  }
  return capture.cooling.size() == 2 && capture.heatup.size() == 10;
}

static int failures = 0;
static std::string esc(const std::string &s) {
  std::string o;
  for (char c : s) { if (c == '\n') o += "\\n"; else if (c == '\r') o += "\\r"; else o += c; }
  return o;
}
#define CHECK(cond) do { if (!(cond)) { std::printf("%s:%d: CHECK(%s) failed\n", __FILE__, __LINE__, #cond); ++failures; } } while (0)
#define CHECK_EQ(a, b) do { const std::string _a = (a), _b = (b); if (_a != _b) { std::printf("%s:%d: got\n  %s\nwant\n  %s\n", __FILE__, __LINE__, esc(_a).c_str(), esc(_b).c_str()); ++failures; } } while (0)

struct FakeBoard : AnkerTempWatch::IO {
  std::string out;
  int saves = 0, nozzle_off = 0, offs = 0;
  std::vector<int> ctrl2;
  void print(const char *s) override { out += s; }
  void save_settings() override { ++saves; }
  void nozzle_power_off() override { ++nozzle_off; }
  void bed_ctrl2(bool high) override { ctrl2.push_back(high); }
  void heaters_off() override { ++offs; }
  std::string take() { std::string s = out; out.clear(); return s; }
};

// A board feeding readings every 80 ms (OVERSAMPLENR 8, as stock).
struct Rig {
  FakeBoard io;
  AnkerTempWatch w{io};
  uint32_t t = 10000;
  AnkerTempWatch::Reading h{25, 0}, b{25, 0};
  bool erred = false;
  AnkerTempWatch::Error err{AnkerTempWatch::HOTEND, AnkerTempWatch::E_NONE};

  Rig(bool old = true, bool hw = false) { w.old_nozzle = old; w.hw_ver = hw; }
  bool step() { t += 80; if (w.sample(t, h, b, err)) erred = true; return erred; }
  void run_ms(uint32_t ms) { for (uint32_t end = t + ms; int32_t(t - end) < 0 && !erred;) step(); }
  void hotend_target(int16_t target) { h.target = target; w.hotend_target_set(target, h.celsius); }
  void bed_target(int16_t target) { b.target = target; w.bed_target_set(target); }
};

static std::vector<std::string> lines(const std::string &s) {
  std::vector<std::string> v; size_t p = 0;
  while (p < s.size()) {
    size_t e = s.find('\n', p);
    if (e == std::string::npos) e = s.size();
    std::string l = s.substr(p, e - p);
    if (!l.empty() && l.back() == '\r') l.pop_back();
    v.push_back(l); p = e + 1;
  }
  return v;
}

static size_t count_prefix(const std::string &s, const char *prefix) {
  size_t n = 0;
  for (const auto &l : lines(s)) if (l.rfind(prefix, 0) == 0) ++n;
  return n;
}

// ---------------------------------------------------------------------------

static void test_format() {
  char b[64];
  auto f = [&](const char *fmt, auto... a) { AnkerTempWatch::format(b, sizeof(b), fmt, a...); return std::string(b); };
  CHECK_EQ(f("%f", double(131.540573f)), "131.540573");
  CHECK_EQ(f("%f", 0.0), "0.000000");
  CHECK_EQ(f("%.2f", double(199.17f)), "199.17");
  CHECK_EQ(f("%.2f", 199.125), "199.12");     // exact tie: to even
  CHECK_EQ(f("%.2f", 199.375), "199.38");
  CHECK_EQ(f("%.2f", -0.5), "-0.50");
  CHECK_EQ(f("%3.1f", 5.0), "5.0");
  CHECK_EQ(f("%3.1f", 60.0), "60.0");
  CHECK_EQ(f("%#x", 0x5a02), "0x5a02");
  CHECK_EQ(f("%#x", 0), "0");
  CHECK_EQ(f("%d|%s|%d", -3, "hotend", 105), "-3|hotend|105");
  // Truncation keeps the terminator inside the buffer.
  char small[7];
  CHECK(AnkerTempWatch::format(small, sizeof(small), "%s", "hotend: maxtemp") == 15);
  CHECK_EQ(std::string(small), "hotend");
}

// The stock cooling lines, replayed: each run starts one tick after the base
// was taken (that "err_count: 1" line is not in the log).
static void test_cooling_replay_matches_stock_log() {
  for (const auto &run : capture.cooling) {
    Rig r;
    auto field = [](const std::string &line, const char *name) { return std::strtof(std::strstr(line.c_str(), name) + std::strlen(name), nullptr); };
    const float base = field(run[0], "base_temp: ");
    r.h = { base, 0 };
    r.step();                                 // starts the one-second timer
    r.t += 1040; r.step();                    // takes the base
    char first[160];
    AnkerTempWatch::format(first, sizeof(first),
      "=============hotend: err_count: 1, cur_temp: %f, target_temp: 0.000000, base_temp: %f\r\n", double(base), double(base));
    CHECK_EQ(r.io.take(), first);
    for (const auto &line : run) {
      r.h.celsius = field(line, "cur_temp: ");
      r.t += 1040;
      r.step();
      CHECK_EQ(r.io.take(), line + "\r\n");
    }
    CHECK(!r.erred && !r.w.is_error());
  }
}

// Stock heat-up to 200 (log of 2026-12-08): the slide window's report lines,
// with the logged values, then shock start, prestable and stable. Each logged
// report gives the temperature at two ticks (its own and, as the oldest
// window entry, 20 ticks earlier); the readings in between are interpolated.
static void test_heatup_matches_stock_log() {
  struct P { int k; float c; } pts[] = {
    {1, 24}, {2, 24}, {16, 57}, {17, 60}, {21, 71}, {22, 74}, {36, 115}, {37, 118},
    {41, 128}, {42, 131}, {56, 164}, {57, 167}, {61, 175}, {70, 185}
  };
  auto at = [&](int k) {
    for (size_t i = 0; i + 1 < sizeof(pts) / sizeof(pts[0]); ++i)
      if (k >= pts[i].k && k <= pts[i + 1].k)
        return pts[i].c + (pts[i + 1].c - pts[i].c) * float(k - pts[i].k) / float(pts[i + 1].k - pts[i].k);
    return pts[sizeof(pts) / sizeof(pts[0]) - 1].c;
  };
  Rig r;
  r.h.celsius = 24;
  r.step();
  r.hotend_target(200);
  std::string got;
  // Tick k is the k-th write of the slide window (every 1040 ms: 13 readings).
  for (int k = 1; k <= 70; ++k) {
    r.h.celsius = at(k);
    for (int i = 0; i < 13; ++i) r.step();
  }
  // Settle at the target: 20 readings within 3 °C start the shock watch; the
  // first reading at the target enters prestable, 3 s later stable.
  r.h.celsius = 199.17f;
  for (int i = 0; i < 20; ++i) r.step();
  r.h.celsius = 200.0f;
  r.run_ms(3100);
  std::string want;
  for (const auto &l : capture.heatup) want += l + "\r\n";
  CHECK_EQ(r.io.take(), want);
  r.run_ms(60000);
  CHECK_EQ(r.io.take(), "");
  CHECK(!r.erred);
}

// ---------------------------------------------------------------------------

static Rig heated(int16_t target = 200) {
  Rig r;
  r.h.celsius = float(target) - 50; r.step();
  r.hotend_target(target);
  for (float c = float(target) - 50; c < float(target); c += 0.4f) { r.h.celsius = c; r.step(); }
  r.h.celsius = float(target);
  r.run_ms(4000);
  r.io.take();
  return r;
}

static void test_runaway_after_stable() {
  Rig r = heated();
  CHECK(!r.erred);
  r.h.celsius = 190;                       // more than 4 °C low
  r.run_ms(19900);
  CHECK(!r.erred);
  r.run_ms(500);
  CHECK(r.erred);
  CHECK(r.err.heater == AnkerTempWatch::HOTEND && r.err.code == AnkerTempWatch::E_RUNAWAY);
  CHECK(r.io.take().find("==============enter runaway state\r\n") != std::string::npos);
  const char *lcd = r.w.report_error(r.err, true);
  CHECK_EQ(r.io.take(), "TempErrorCode:1007\r\nError:Heating failed , system stopped! Heater_ID:  E0\r\n");
  CHECK_EQ(lcd, "THERMAL RUNAWAY");
  CHECK(r.io.offs >= 1);
}

static void test_prestable_fallback() {
  Rig r;
  r.h.celsius = 150; r.step();
  r.hotend_target(200);
  r.h.celsius = 200; r.step();
  CHECK(r.io.take().find("=============enter prestable state\r\n") != std::string::npos);
  r.h.celsius = 195.5f; r.step();
  // (The slide window starts again below target - 4 and reports its first entry.)
  CHECK_EQ(r.io.take(), "echo: hotendtemp count 1, crr1 195, cur 0.00\r\n"
                        "TempErrorCode:1002\r\ntr_state error: fallback, cnt 1, id 0, cur 195.500000, tar 200.000000\r\n");
}

static void test_maxtemp_needs_20_readings() {
  Rig r;
  r.h.celsius = 280;
  for (int i = 0; i < 19; ++i) r.step();
  CHECK(!r.erred);
  const std::string out = r.io.take();
  CHECK(count_prefix(out, "hotend: maxtemp error: cnt ") == 19);
  CHECK(lines(out)[0] == "hotend: maxtemp error: cnt 1, cur 280.00, maxtemp 275");
  r.step();
  CHECK(r.erred && r.err.code == AnkerTempWatch::E_MAXTEMP);
  r.io.take();
  CHECK_EQ(r.w.report_error(r.err, true), "Err: MAXTEMP");
  CHECK_EQ(r.io.take(), "TempErrorCode:1003\r\nError:MAXTEMP triggered , system stopped! Heater_ID:  E0\r\n");

  // One bad reading (the stock boot glitch reads the bed at 300): a line, no error.
  Rig g;
  g.b.celsius = 300; g.step();
  g.b.celsius = 25; g.step();
  CHECK(!g.erred);
  CHECK_EQ(g.io.take(), "bed: maxtemp error: cnt 1, cur 300.00, maxtemp 110\r\n");
}

static void test_open_thermistors() {
  Rig r;
  r.h.celsius = 0;
  for (int i = 0; i < 20; ++i) r.step();
  CHECK(r.erred && r.err.heater == AnkerTempWatch::HOTEND && r.err.code == AnkerTempWatch::E_MINTEMP);
  CHECK_EQ(r.io.take(), "");
  r.w.report_error(r.err, true);
  CHECK_EQ(r.io.take(), "TempErrorCode:1004\r\nError:MINTEMP triggered , system stopped! Heater_ID:  E0\r\n");

  // Not before the nozzle board type is known (stock: hotend range checks
  // beyond maxtemp need the old board).
  Rig n(false);
  n.h.celsius = 0;
  n.run_ms(5000);
  CHECK(!n.erred);

  Rig b;
  b.b.celsius = -15;
  for (int i = 0; i < 20; ++i) b.step();
  CHECK(b.erred && b.err.heater == AnkerTempWatch::BED && b.err.code == AnkerTempWatch::E_MINTEMP);
  b.w.report_error(b.err, true);
  CHECK_EQ(b.io.take(), "TempErrorCode:1015\r\nError:MINTEMP triggered , system stopped! Heater_ID:  bed\r\n");
}

static void test_shock() {
  Rig r = heated();
  // The shock watch started while settling in heated(). 16 °C above the
  // target counts (the runaway check only looks below the target).
  r.h.celsius = 216;
  for (int i = 0; i < 49; ++i) r.step();
  std::string out = r.io.take();
  CHECK(count_prefix(out, "========hotend: shock error: cnt ") == 49);
  CHECK(lines(out)[0] == "========hotend: shock error: cnt 1, cur 216.00, tar 200.00, last 200.00");
  r.step();
  out = r.io.take();
  CHECK(out.find("========hotend: shock error: temp_error_count 1\r\n") != std::string::npos);
  CHECK(!r.erred);
  for (int i = 0; i < 4; ++i) r.step();
  CHECK(r.erred && r.err.code == AnkerTempWatch::E_SHOCK);
  r.io.take();
  CHECK_EQ(r.w.report_error(r.err, true), "THERMAL RUNAWAY");
  CHECK_EQ(r.io.take(), "TempErrorCode:1009\r\nError:Heating failed , system stopped! Heater_ID:  E0\r\n");
}

static void test_hotend_slide_window() {
  Rig r;
  r.h.celsius = 60; r.step();
  r.hotend_target(200);
  // Stuck at 60: the window fills in 20 s, then 5 failing seconds halt. The
  // watches (20 s, 60 s) would come later.
  r.run_ms(30000);
  CHECK(r.erred && r.err.code == AnkerTempWatch::E_SLIDE);
  const std::string out = r.io.take();
  CHECK(out.find("hotend: slide_window error: cnt 1, pre 60.0, cur 60\r\n") != std::string::npos);
  CHECK(count_prefix(out, "hotend: slide_window error") == 5);
  r.w.report_error(r.err, true);
  CHECK_EQ(r.io.take(), "TempErrorCode:1008\r\nError:Heating failed , system stopped! Heater_ID:  E0\r\n");
}

static void test_bed_slide_window_and_watch() {
  Rig r;
  r.b.celsius = 25; r.step();
  r.bed_target(60);
  r.run_ms(185 * 1040);                     // 150 s to fill the window, 35 failures
  CHECK(!r.erred);
  r.run_ms(2 * 1040);
  CHECK(r.erred && r.err.heater == AnkerTempWatch::BED && r.err.code == AnkerTempWatch::E_SLIDE);
  const std::string out = r.io.take();
  CHECK(out.find("echo: bedtemp count 1, crr1 25, cur 0.0\r\n") != std::string::npos);
  CHECK(out.find("bed: slide_window error: cnt 37, pre 25.0, cur 25\r\n") != std::string::npos);
  // The watch armed after 150 s and needs 2 °C by 300 s; the window halts first.
  CHECK(out.find("check_heating_increase") == std::string::npos);
  r.w.report_error(r.err, true);
  CHECK_EQ(r.io.take(), "TempErrorCode:1018\r\nError:Heating failed , system stopped! Heater_ID:  bed\r\n");
}

static void test_segment_too_slow() {
  Rig r;
  r.h.celsius = 100; r.step();
  r.hotend_target(250);
  // 1 °C per second: each 4 °C takes 4 s... make it 0.5 °C/s: 8 s per segment.
  float c = 100;
  std::string out;
  for (int s = 0; s < 40 && !r.erred; ++s) {
    for (int i = 0; i < 13 && !r.erred; ++i) r.step();
    c += 0.52f; r.h.celsius = c;
    out += r.io.take();
  }
  CHECK(r.erred && r.err.code == AnkerTempWatch::E_SEGMENT);
  CHECK(count_prefix(out, "hotend: segment error: cnt ") == 4);
  r.w.report_error(r.err, true);
  CHECK_EQ(r.io.take(), "TempErrorCode:1010\r\nError:Heating failed , system stopped! Heater_ID:  E0\r\n");
}

static void test_hotend_heats_while_off() {
  Rig r;
  r.h.celsius = 85; r.step();
  r.t += 1040; r.step(); r.io.take();       // base taken at 85
  // Keeps rising 2 °C a second with no target: 16 counts and 30 °C up.
  float c = 85;
  int ticks = 0;
  while (!r.w.is_error() && ticks < 40) { c += 2; r.h.celsius = c; r.t += 1040; r.step(); ++ticks; }
  CHECK(r.w.is_error());
  CHECK((r.w.flag & 0xFF00) == 0x5A00);
  std::string out = r.io.take();
  CHECK(out.find("============set hot watch error\r\n") != std::string::npos);
  // Stage two: heaters and nozzle board off every second, PB12 to its off
  // level (HIGH on a revision-0 board), and 20 s of watching.
  r.t += 1040; r.step();
  CHECK(r.io.offs == 1 && r.io.nozzle_off == 1);
  CHECK(!r.io.ctrl2.empty() && r.io.ctrl2.back() == 1);
  CHECK(r.io.take().find("hotend: base_temp=") == 0);
  for (int i = 0; i < 20; ++i) { c += 2; r.h.celsius = c; r.t += 1040; r.step(); }
  CHECK((r.w.flag & 0x0002) != 0);           // still rising: both MOSFETs
  CHECK(r.io.saves == 1);
  out = r.io.take();
  CHECK(out.find("=======5=====enter temp error\r\n======10====temp_watch_error_flag: 0x5a00\r\n==========OLD_MOTIONBOARD_OLD_NOZZLE\n") != std::string::npos);
  CHECK(out.find("hotend: time_count=20, cur_temp=") != std::string::npos);
  r.t += 1040; r.step();
  CHECK(r.io.take().find("temp_watch_error_flag: 0x5a02\r\nTempErrorCode:1001\r\nError:Demage:2 hotend\r\n") != std::string::npos);
  // Ten reports 5 s apart, then only the final line.
  for (int i = 0; i < 60; ++i) { r.t += 1040; r.step(); }
  out = r.io.take();
  CHECK(out.find("heater off and nozzle power off!\r\n") != std::string::npos);
}

static void test_bed_ctrl2_levels() {
  Rig r0(true, false);
  r0.step(); r0.t += 1040; r0.step();
  CHECK(r0.io.ctrl2.size() == 1 && r0.io.ctrl2[0] == 0);  // revision 0: on = LOW
  Rig r1(true, true);
  r1.step(); r1.t += 1040; r1.step();
  CHECK(r1.io.ctrl2.size() == 1 && r1.io.ctrl2[0] == 1);  // revision 1: on = HIGH
  // A latched fault from the settings is acted on at the first check.
  Rig r2(true, false);
  r2.w.flag = 0x5A02;
  r2.step(); r2.t += 1040; r2.step();
  CHECK(r2.io.offs == 1 && r2.io.ctrl2.back() == 1);
}

static void test_error_report_newer_board_powers_off_nozzle() {
  Rig r(true, true);
  r.w.report_error({AnkerTempWatch::BED, AnkerTempWatch::E_BED_WATCH}, false);
  CHECK_EQ(r.io.take(), "bed: watch error\r\nTempErrorCode:1016\r\ntemp error power off\n");
  CHECK(r.io.nozzle_off == 1 && r.io.offs == 1);
}

int main(int argc, char **argv) {
  if (argc < 2 || !load_capture(argv[1])) {
    std::printf("usage: temp_watch_test firmware/reference/captures/marlin/temp_watch_lines.txt\n");
    return 2;
  }
  test_format();
  test_cooling_replay_matches_stock_log();
  test_heatup_matches_stock_log();
  test_runaway_after_stable();
  test_prestable_fallback();
  test_maxtemp_needs_20_readings();
  test_open_thermistors();
  test_shock();
  test_hotend_slide_window();
  test_bed_slide_window_and_watch();
  test_segment_too_slow();
  test_hotend_heats_while_off();
  test_bed_ctrl2_levels();
  test_error_report_newer_board_powers_off_nozzle();
  if (failures) { std::printf("temp_watch_test: %d failure(s)\n", failures); return 1; }
  std::printf("temp_watch_test: ok\n");
  return 0;
}
