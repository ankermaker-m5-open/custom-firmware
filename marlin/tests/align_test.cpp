// Host test for align_core: G36's letter commands, G28's hand-off and the
// M503 block, against stock V3.1.25 (re/notes.md, "G36") and the M503
// capture. Usage: align_test <captures/marlin/m503.txt>
#include "feature/anker/align_core.h"

#include <cmath>
#include <cstdio>
#include <fstream>
#include <string>
#include <vector>

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d: ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

struct Move { uint8_t motor; float dz, feed; };

struct FakeIO : AnkerAlignCore::IO {
  std::string out;
  std::vector<Move> moves;
  void print(const char *text) override { out += text; }
  void move_z_motor(uint8_t motor, float dz, float feed) override { moves.push_back({ motor, dz, feed }); }
};

static bool near(float a, float b) { return std::fabs(a - b) < 1e-5f; }

int main(int argc, char **argv) {
  using C = AnkerAlignCore;

  // L/F add to the running value and move that motor alone at 10 mm/s.
  {
    C core; FakeIO io;
    CHECK(core.g36(io, C::CMD_L, 0.12f), "L handled");
    CHECK(core.g36(io, C::CMD_L, 0.05f), "L handled");
    CHECK(core.g36(io, C::CMD_F, -0.03f), "F handled");
    CHECK(near(core.z1_value, 0.17f) && near(core.z2_value, -0.03f), "running values %f %f", core.z1_value, core.z2_value);
    CHECK(io.moves.size() == 3, "three moves, got %zu", io.moves.size());
    CHECK(io.moves[0].motor == 1 && near(io.moves[0].dz, 0.12f) && near(io.moves[0].feed, 10.0f), "L moves Z1 at 10 mm/s");
    CHECK(io.moves[2].motor == 2 && near(io.moves[2].dz, -0.03f), "F moves Z2");
    CHECK(near(core.z1_stored, 0) && near(core.z2_stored, 0), "L/F do not touch the stored values");
    CHECK(io.out.empty(), "L/F print nothing");
  }

  // A/B move without keeping anything.
  {
    C core; FakeIO io;
    core.g36(io, C::CMD_A, 0.2f);
    core.g36(io, C::CMD_B, -0.1f);
    CHECK(io.moves.size() == 2 && io.moves[0].motor == 1 && io.moves[1].motor == 2, "A moves Z1, B moves Z2");
    CHECK(near(core.z1_value, 0) && near(core.z2_value, 0), "A/B keep nothing");
  }

  // S clears the running values, no move; T prints them with stock's \r\n.
  {
    C core; FakeIO io;
    core.z1_value = 0.17f; core.z2_value = -0.05f;
    core.g36(io, C::CMD_T, 0);
    CHECK(io.out == " Z1_value:0.17 Z2_value:-0.05\r\n", "T line '%s'", io.out.c_str());
    io.out.clear();
    core.g36(io, C::CMD_S, 0);
    CHECK(near(core.z1_value, 0) && near(core.z2_value, 0) && io.moves.empty(), "S clears, no move");
    core.g36(io, C::CMD_T, 0);
    CHECK(io.out == " Z1_value:0.00 Z2_value:0.00\r\n", "T after S '%s'", io.out.c_str());
  }

  // G36 without letters (auto-align) is not ported: refused, nothing moves.
  {
    C core; FakeIO io;
    CHECK(!core.g36(io, C::CMD_AUTO, 0) && io.moves.empty() && io.out.empty(), "auto-align refused");
  }

  // G28: the running values restart from the stored ones; not while the
  // auto-align runs ("run_align closed").
  {
    C core;
    core.z1_stored = 0.17f; core.z2_stored = 0.0f;
    core.z1_value = 0.5f; core.z2_value = 0.5f;
    CHECK(core.homing_align_begin(), "applies");
    CHECK(near(core.z1_value, 0.17f) && near(core.z2_value, 0.0f), "running = stored");
    core.auto_align_running = true;
    core.z1_value = 0.5f;
    CHECK(!core.homing_align_begin() && near(core.z1_value, 0.5f), "closed while auto-align runs");
  }

  // M502 zeroes the stored values.
  {
    C core; core.z1_stored = 0.17f; core.z2_stored = 0.3f;
    core.reset_settings();
    CHECK(near(core.z1_stored, 0) && near(core.z2_stored, 0), "M502");
  }

  // M503 block: matches the capture (stock prints z1:0.17, z2:0.00 on this
  // printer) when the stored values are those.
  {
    C core; core.z1_stored = 0.17f; core.z2_stored = 0.0f;
    std::vector<std::string> want;
    if (argc > 1) {
      std::ifstream f(argv[1]);
      std::string l; bool in = false;
      while (std::getline(f, l)) {
        const auto p = l.find("echo:");
        if (p == std::string::npos) continue;
        std::string s = l.substr(p + 5);
        while (!s.empty() && (s.back() == '\r' || s.back() == ' ')) s.pop_back();
        if (s == C::report_heading) { in = true; continue; }
        if (in) { if (s.rfind("  z", 0) == 0) want.push_back(s); else break; }
      }
    }
    CHECK(want.size() == 2, "capture has the z1/z2 lines (%zu)", want.size());
    char line[32];
    for (uint8_t m = 1; m <= 2 && m <= want.size(); ++m) {
      core.report_line(line, sizeof(line), m);
      CHECK(want[m - 1] == line, "M503 '%s' vs capture '%s'", line, want[m - 1].c_str());
    }
    core.z1_stored = -0.05f;
    core.report_line(line, sizeof(line), 1);
    CHECK(std::string(line) == "  z1:-0.05", "negative '%s'", line);
  }

  if (failures) { std::printf("align_test: %d failure(s)\n", failures); return 1; }
  std::printf("align_test: ok\n");
  return 0;
}
