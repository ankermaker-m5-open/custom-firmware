// Host tests for the nozzle board link (Marlin/src/feature/anker/nozzle_link.*).
// Build and run: marlin/tests/run.sh
#include "feature/anker/nozzle_link.h"

#include <cstdio>
#include <cstring>
#include <deque>
#include <string>
#include <vector>

static int failures = 0;
#define CHECK(cond) do { if (!(cond)) { std::printf("%s:%d: CHECK(%s) failed\n", __FILE__, __LINE__, #cond); ++failures; } } while (0)
#define CHECK_EQ(a, b) do { const std::string _a = (a), _b = (b); if (_a != _b) { std::printf("%s:%d: got\n  %s\nwant\n  %s\n", __FILE__, __LINE__, esc(_a).c_str(), esc(_b).c_str()); ++failures; } } while (0)

static std::string esc(const std::string &s) {
  std::string o;
  for (char c : s) { if (c == '\n') o += "\\n"; else if (c == '\r') o += "\\r"; else o += c; }
  return o;
}

struct FakeBoard : NozzleLink::IO {
  uint32_t t = 1000;
  bool powered = false, uart = false, old = true;
  int probe_off = 0, saves = 0, uart_begins = 0;
  std::string host_out, uart_out;
  std::deque<uint8_t> uart_in;
  std::vector<std::string> events;

  uint32_t now_ms() override { return t; }
  void delay_ms(uint32_t ms) override { t += ms; }
  void power(bool on) override { powered = on; events.push_back(on ? "power on" : "power off"); }
  void probe_line_off() override { ++probe_off; }
  void uart_begin() override { uart = true; ++uart_begins; events.push_back("uart begin"); }
  void uart_end() override { uart = false; events.push_back("uart end"); }
  int uart_read() override { if (uart_in.empty()) return -1; int c = uart_in.front(); uart_in.pop_front(); return c; }
  void uart_write(const char *s) override { uart_out += s; }
  void host(const char *s) override { host_out += s; }
  void save_settings() override { ++saves; }
  bool board_is_old() override { return old; }

  void reply(const std::string &s) { for (char c : s) uart_in.push_back(uint8_t(c)); }
  std::string take_host() { std::string s = host_out; host_out.clear(); return s; }
  std::string take_uart() { std::string s = uart_out; uart_out.clear(); return s; }
};

// Runs the link for `ms` milliseconds in 1 ms steps.
static void run(NozzleLink &link, FakeBoard &b, uint32_t ms) {
  for (uint32_t end = b.t + ms; int32_t(b.t - end) < 0; ++b.t) link.task();
}

static void test_crc8() {
  auto crc = [](const char *s) { return nozzle_crc8((const uint8_t *)s, std::strlen(s)); };
  CHECK(crc("M3003 400 ") == 249);
  CHECK(crc("M3010 ") == 6);
  CHECK(crc("M3003 334 ") == 159);
}

static void test_startup_sends_threshold_then_leaves_uart_mode() {
  FakeBoard b;
  NozzleLink link(b);
  link.threshold = 334;
  link.init();
  CHECK(link.serial_open());

  run(link, b, 5);
  // Step 0: threshold queued, nozzle power-cycled, UART reopened.
  CHECK_EQ(b.take_host(), "echo: nozzle_board power_reset\n");
  CHECK(b.powered);

  run(link, b, 150);
  CHECK_EQ(b.take_uart(), "M3003 334 *159\n\n");
  b.reply("M3003 OK\r\n");
  run(link, b, 150);
  CHECK_EQ(b.take_uart(), "M3010 *6\n\n");
  b.reply("M3010 OK\r\n");
  const int probe_off = b.probe_off;
  run(link, b, 100);
  // quit_txrx_mode: the UART is closed and reopened for receiving, and PC10
  // is then driven as the probe line (stock step 10 does both).
  CHECK(link.serial_open());
  CHECK(b.probe_off > probe_off);
  CHECK(link.step() == 10);
  CHECK_EQ(b.take_host(), "");

  // Nothing more is sent.
  run(link, b, 3000);
  CHECK_EQ(b.take_uart(), "");

  // While probing (G29 sets serial_disable_state) the UART is shut.
  link.serial_disable_state = 1;
  run(link, b, 5);
  CHECK(!link.serial_open());
}

static void test_unanswered_command_is_retried_then_reported() {
  FakeBoard b;
  NozzleLink link(b);
  link.threshold = 400;
  link.init();
  run(link, b, 5);
  b.take_host();

  run(link, b, 6350);   // three tries of 100 ms + 2 s each
  CHECK_EQ(b.take_uart(),
    "M3003 400 *249\n\n TX_TOUT_STATE\r\n"
    "M3003 400 *249\n\n TX_TOUT_STATE\r\n"
    "M3003 400 *249\n\n TX_TOUT_STATE\r\n"
    " TX_ERROR_STATE\r\n");
  const std::string host = b.take_host();
  CHECK(host.find("[nozzle-507]:step 13 TX_TOUT_STATE\r\n") != std::string::npos);
  CHECK(host.find("[nozzle-525]:TX_ERROR_TIMES: 1\r\n") != std::string::npos);
  CHECK(link.com_abnormal_flag == 1);

  // Every 10 s while it stays silent, the host is told.
  run(link, b, 10500);
  CHECK(b.take_host().find("echo:M3005,1\r\n") != std::string::npos);
}

static void test_version_and_reports() {
  FakeBoard b;
  NozzleLink link(b);
  link.init();
  b.reply("software_version: 2.0.3\r\n");
  run(link, b, 1);
  CHECK(b.take_host().find("[nozzle-558]:software_version: 2.0.3\r\n") != std::string::npos);
  link.M3004();
  CHECK_EQ(b.take_host(), "echo:M3004 2.0.3\r\n");
  link.M3005();
  CHECK_EQ(b.take_host(), "echo:M3005,0\r\n");
}

static void test_m3004_without_version() {
  FakeBoard b;
  NozzleLink link(b);
  link.M3004();
  CHECK_EQ(b.take_host(), "echo:M3004 0.0.0\r\n");
}

// Bare M3003 prints what the printer printed (reference/captures/marlin).
static void test_m3003_report_matches_capture() {
  FakeBoard b;
  NozzleLink link(b);
  link.threshold = 334;
  link.M3003(false, 0, false, 0, false, 0);
  CHECK_EQ(b.take_host(), "echo:M3003 V 334\r\necho:M3003 A0 0\r\necho:M3003 A1 0\r\necho:M3003 V334\r\n");
  CHECK(b.saves == 0);
}

static void test_m3003_set_saves_and_resends() {
  FakeBoard b;
  NozzleLink link(b);
  link.init();
  link.M3003(true, 334, false, 0, false, 0);
  CHECK(b.saves == 1);
  CHECK_EQ(b.take_host(), "echo:M3003 V334\r\necho: nozzle_board power_reset\n");
}

static void test_no_heartbeat_supervision_before_2_0_5() {
  FakeBoard b;
  NozzleLink link(b);
  link.init();
  b.reply("software_version: 2.0.3\r\n");
  run(link, b, 30000);
  CHECK(link.heartbeat_abnormal_flag == 0);
}

static void test_heartbeat_lost_and_back() {
  FakeBoard b;
  NozzleLink link(b);
  link.threshold = 334;
  link.init();
  b.reply("software_version: 2.0.6\r\n");
  run(link, b, 1);
  for (int i = 0; i < 3; ++i) { b.reply("heartbeat 2.0.6\r\n"); run(link, b, 5000); }
  CHECK(link.heartbeat_abnormal_flag == 0);
  b.take_host();
  run(link, b, 11000);    // silence
  CHECK(link.heartbeat_abnormal_flag == 1);
  CHECK(b.take_host().find("echo:M3005,1\r\n") != std::string::npos);
  b.reply("heartbeat 2.0.6\r\n");
  run(link, b, 20);
  const std::string host = b.take_host();
  CHECK(host.find("echo:M3005,0\r\n") != std::string::npos);
  CHECK(host.find("echo:M3003 V334\r\n") != std::string::npos);   // threshold re-sent
}

static void test_power_off() {
  FakeBoard b;
  NozzleLink link(b);
  link.init();
  b.powered = true;
  link.power_off();
  CHECK(!b.powered);
  CHECK(b.probe_off > 0);
  CHECK(link.step() == 0);
}

static std::vector<uint8_t> gcp(uint8_t type, uint8_t srcdst, uint8_t cmd, std::vector<uint8_t> content) {
  std::vector<uint8_t> f = { 0xAA, 0x55, uint8_t(content.size()), uint8_t(content.size() >> 8), type, 0, srcdst, cmd };
  f.insert(f.end(), content.begin(), content.end());
  uint8_t sum = 0;
  for (size_t i = 0; i < f.size(); ++i) if (i != 5) sum += f[i];
  f[5] = sum;
  return f;
}

static int frames(GcpFrameParser &p, const std::vector<uint8_t> &bytes, uint32_t t = 0) {
  int n = 0;
  for (uint8_t c : bytes) n += p.feed(c, t);
  return n;
}

static void test_gcp_frames() {
  GcpFrameParser p;
  // Temperature report from the nozzle (cmd 0x20), as uart_nozzle_rx.cpp reads it.
  CHECK(frames(p, gcp(5, 0x12, 0x20, { 1, 0xC8, 0x00 })) == 1);
  CHECK(p.cmd() == 0x20 && p.content_len() == 3 && p.content()[1] == 0xC8);
  // No content.
  CHECK(frames(p, gcp(4, 0x12, 0x24, {})) == 1);
  // Wrong direction (Marlin -> nozzle), bad check, too long: ignored.
  CHECK(frames(p, gcp(4, 0x21, 0x24, {})) == 0);
  auto bad = gcp(5, 0x12, 0x20, { 1, 2, 3 }); bad[5] ^= 1;
  CHECK(frames(p, bad) == 0);
  CHECK(frames(p, gcp(5, 0x12, 0x20, std::vector<uint8_t>(200, 7))) == 0);
  // Text from an old board never makes a frame.
  const char *text = "software_version: 2.0.3\r\nM3003 OK\r\n";
  CHECK(frames(p, std::vector<uint8_t>(text, text + std::strlen(text))) == 0);
  // A frame split by a gap of more than 10 ms is dropped.
  auto f = gcp(5, 0x12, 0x20, { 1, 2, 3 });
  int n = 0;
  for (size_t i = 0; i < f.size(); ++i) n += p.feed(f[i], i < 4 ? 0 : 50);
  CHECK(n == 0);
}

int main() {
  test_crc8();
  test_startup_sends_threshold_then_leaves_uart_mode();
  test_unanswered_command_is_retried_then_reported();
  test_version_and_reports();
  test_m3004_without_version();
  test_m3003_report_matches_capture();
  test_m3003_set_saves_and_resends();
  test_no_heartbeat_supervision_before_2_0_5();
  test_heartbeat_lost_and_back();
  test_power_off();
  test_gcp_frames();
  if (failures) { std::printf("FAIL: %d\n", failures); return 1; }
  std::printf("ok\n");
  return 0;
}
