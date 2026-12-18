// Host test of feature/anker/homing_core: the sequence must print stock's
// G28 transcript line for line (firmware/tests/fakes/stock/g28.txt, from the
// 2026-12-11 capture) when the fake printer reports what that run measured.
// Build: tests/run.sh.

#include "../work/m5/Marlin/src/feature/anker/homing_core.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <fstream>
#include <map>
#include <string>
#include <vector>

static int failures = 0;
#define CHECK(c, ...) do { if (!(c)) { ++failures; std::printf("FAIL %s:%d: ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

using H = AnkerHomingCore;

// What the captured run measured, fed back through the IO interface.
struct FakePrinter : H::IO {
  std::vector<std::string> out, raw;          // raw keeps the line endings
  std::map<int, int> ma_report = { { 700, 673 }, { 900, 887 }, { 800, 795 }, { 1600, 1546 } };
  int set_ma[4] = { 800, 1600, 800, 800 };
  bool sc[4] = { false, false, true, true };
  uint32_t tc[4] = { 0, 0, 0, 0 };
  bool lev = true;
  float pos_z = -0.40f, hot = 22.0f;
  std::deque<std::string> positions;          // the position lines the run printed
  std::deque<H::Stall> stalls;
  std::deque<H::Touch> touches;
  std::deque<float> at_home_z;
  std::deque<uint32_t> clock;
  bool stop = false, killed = false;
  int rnd = 0;

  void print(const char *l) override {
    std::string t(l);
    raw.push_back(t);
    while (!t.empty() && (t.back() == '\n' || t.back() == '\r')) t.pop_back();
    out.push_back(t);
  }
  int current_ma(H::Driver d) override { return ma_report.at(set_ma[d]); }
  int current_setting_ma(H::Driver d) override { return set_ma[d]; }
  void set_current_ma(H::Driver d, int ma) override { set_ma[d] = ma; }
  bool stealthchop(H::Driver d) override { return sc[d]; }
  bool set_stealthchop(H::Driver d, bool on, int) override { sc[d] = on; return true; }
  uint32_t tcoolthrs(H::Driver d) override { return tc[d]; }
  void set_tcoolthrs(H::Driver d, uint32_t v) override { tc[d] = v; }
  int sgthrs(H::Driver d) override { return d < 2 ? 80 : 105; }
  bool leveling() override { return lev; }
  void set_leveling(bool on) override {
    char b[96];
    std::snprintf(b, sizeof(b), "echo:current bed leveling state: enabled-%d, valid-1, new state-%d", int(lev), int(on));
    out.push_back(b);
    lev = on;
  }
  float hotend_c() override { return hot; }
  float z() override { return pos_z; }
  void move_to(float, float, float z, float) override { pos_z = z; }
  void move_axis(H::Axis a, float d, float) override { if (a == H::AX_Z) pos_z += d; }
  void report_position() override { out.push_back(positions.front()); positions.pop_front(); }
  H::Stall stall_move(H::Axis, float, float) override { H::Stall s = stalls.front(); stalls.pop_front(); return s; }
  void move_z_motor(uint8_t, float, float) override {}
  float at_home(H::Axis a) override { if (a != H::AX_Z) return 0; float z = at_home_z.front(); at_home_z.pop_front(); return z; }
  float probe_offset_z() override { return 0.16f; }
  float z1_align() override { return 0.17f; }
  float z2_align() override { return 0.0f; }
  bool align_enabled() override { return true; }
  void nozzle_wipe() override { out.push_back("<wipe>"); }
  bool probe_arm() override { return true; }
  H::Touch probe_move(float, float, bool) override { H::Touch t = touches.front(); touches.pop_front(); return t; }
  void lift(float dz, float) override { pos_z += dz; }
  uint32_t millis() override { uint32_t t = clock.front(); clock.pop_front(); return t; }
  int rand() override { return rnd++; }
  void kill(const char *r) override { out.push_back(std::string("<kill ") + r + ">"); killed = true; }
  bool stopped() override { return stop; }
};

static std::vector<std::string> fixture(const char *path) {
  std::ifstream f(path);
  std::vector<std::string> lines;
  for (std::string l; std::getline(f, l); ) {
    if (l.empty() || l[0] == '#') continue;
    const std::string text = l.substr(l.find('\t') + 1);
    if (text == "pin name is invalid") continue;    // stock's pin-helper noise, not part of homing
    lines.push_back(text);
  }
  return lines;
}

static void load_captured_run(FakePrinter &p) {
  p.positions = { "X:-1.00 Y:248.00 Z:10.00 E:0.00 Count X:-128 Y:31744 Z:3958",
                  "X:1.00 Y:248.00 Z:6.01 E:0.00 Count X:128 Y:31744 Z:2405",
                  "X:117.00 Y:117.00 Z:2.00 E:0.00 Count X:14976 Y:14976 Z:760" };
  p.stalls = { { true, 200.0f, 0 }, { true, 10.0f, 0 },          // X
               { true, 200.0f, 0 }, { true, 10.007812f, 0 },     // Y
               { true, 100.0f, 2 }, { true, 6.0f, 1 } };         // Z: Z2 first, then Z1
  p.at_home_z = { -6.0025f, -3.86f };
  p.touches = { { true, -3.85f }, { true, -3.86f } };
  p.clock = { 1000, 3157 };
}

static void test_captured_transcript(const char *path) {
  FakePrinter p;
  load_captured_run(p);
  H core(p);
  CHECK(core.home(0, false, false), "home() failed");

  std::vector<std::string> want = fixture(path);
  for (auto &w : want) if (w == "{start}") w = "X:-1.00 Y:248.00 Z:10.00 E:0.00 Count X:-128 Y:31744 Z:3958";
  want.push_back("X:117.00 Y:117.00 Z:2.00 E:0.00 Count X:14976 Y:14976 Z:760");

  CHECK(p.out.size() == want.size(), "%zu lines, stock printed %zu", p.out.size(), want.size());
  for (size_t i = 0; i < std::min(p.out.size(), want.size()); ++i)
    if (p.out[i] != want[i]) { CHECK(false, "line %zu:\n  got  %s\n  want %s", i + 1, p.out[i].c_str(), want[i].c_str()); break; }
}

// Every line carries stock's ending (format strings in V3.1.25).
static void test_line_endings() {
  FakePrinter p;
  load_captured_run(p);
  H core(p);
  core.home(0, false, false);
  const std::map<std::string, std::string> want = {
    { "X-STOPDDD!", "\r\n" }, { " trigger!!", "\r\n" }, { " probe trigger!!", "\r\n" },
    { "probe_start", "\r\n" }, { "echo: run_align closed", "\n" },
    { "echo: save_hominng_current=", "\n" }, { "echo: endstop-hitZ2=", "\n" },
    { "echo_<2-0> = Z homing try:", "\n" }, { "echo: Z homing first=", "\n" },
  };
  for (const auto &w : want) {
    bool seen = false;
    for (const auto &r : p.raw)
      if (r.compare(0, w.first.size(), w.first) == 0 && r.size() >= w.second.size()) {
        seen = true;
        const std::string end = r.substr(r.find_last_not_of("\r\n") + 1);
        CHECK(end == w.second, "'%s' ends wrong", w.first.c_str());
        break;
      }
    CHECK(seen || w.first == "echo: run_align closed", "no '%s' line", w.first.c_str());
  }
  for (const auto &r : p.raw)
    if (r[0] != '<' && r.compare(0, 2, "X:") != 0 && r.compare(0, 5, "echo:") != 0)
      CHECK(r.back() == '\n', "line without an ending: %s", r.c_str());
}

// A second pass that travels further than 1.5 x the back-off fails homing.
static void test_travel_check_fails() {
  FakePrinter p;
  load_captured_run(p);
  p.stalls[1] = { true, 15.5f, 0 };
  H core(p);
  CHECK(!core.home(0, false, false), "homing should fail");
  CHECK(p.killed && p.out.back() == "<kill Homing Failed>", "last line: %s", p.out.back().c_str());
  bool seen = false;
  for (auto &l : p.out) seen |= l == "======axis: 0======pos: -15.500000, threshold: -15.000000=======";
  CHECK(seen, "travel check line missing");
}

// A hot nozzle (165 C or more) wipes with G12 before probing.
static void test_hot_nozzle_wipes() {
  FakePrinter p;
  load_captured_run(p);
  p.hot = 165.0f;
  H core(p);
  CHECK(core.home(0, false, false), "home() failed");
  size_t wipe = 0, clean = 0, probe = 0;
  for (size_t i = 0; i < p.out.size(); ++i) {
    if (p.out[i] == "<wipe>") wipe = i;
    if (p.out[i] == "debug:G28_NOZZLE_CLEAN") clean = i;
    if (!probe && p.out[i] == "probe_start") probe = i;
  }
  CHECK(wipe && clean == wipe + 1 && probe > clean, "wipe %zu, clean %zu, probe %zu", wipe, clean, probe);
}

// Three failed probe passes end in "Homing try 3 times" and a kill.
static void test_three_failed_passes_kill() {
  FakePrinter p;
  load_captured_run(p);
  // every touch disagrees by 0.1 mm: five touches, then the pass fails
  p.touches.clear();
  p.clock.clear();
  for (int pass = 0; pass < 3; ++pass) {
    for (int t = 0; t < 5; ++t) { p.touches.push_back({ true, -3.85f - 0.1f * t }); p.clock.push_back(0); p.clock.push_back(1); }
    p.at_home_z.push_back(-6.0f);
    p.stalls.push_back({ true, 100.0f, 2 });
    p.stalls.push_back({ true, 6.0f, 1 });
    p.positions.push_back("X:1.00 Y:248.00 Z:6.01 E:0.00 Count X:128 Y:31744 Z:2405");
  }
  H core(p);
  CHECK(!core.home(0, false, false), "homing should fail");
  CHECK(p.out.size() >= 2 && p.out[p.out.size() - 2] == "echo:Homing try 3 times" && p.out.back() == "<kill Homing Failed>",
        "end: %s / %s", p.out[p.out.size() - 2].c_str(), p.out.back().c_str());
}

// M2024 during homing gives up at once (the port's deliberate change: stock
// finishes homing first).
static void test_stop_gives_up() {
  FakePrinter p;
  load_captured_run(p);
  p.stop = true;
  H core(p);
  CHECK(!core.home(0, false, false), "a stop should end homing");
  for (auto &l : p.out) CHECK(l.find("STOPDDD") == std::string::npos || l == "X-STOPDDD!", "went on after the stop: %s", l.c_str());
}

int main(int argc, char **argv) {
  if (argc < 2) { std::printf("usage: homing_test g28.txt\n"); return 2; }
  test_captured_transcript(argv[1]);
  test_line_endings();
  test_travel_check_fails();
  test_hot_nozzle_wipes();
  test_three_failed_passes_kill();
  test_stop_gives_up();
  if (failures) { std::printf("homing_test: %d failure(s)\n", failures); return 1; }
  std::printf("homing_test: ok\n");
  return 0;
}
