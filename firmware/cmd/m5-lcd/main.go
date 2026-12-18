// Command m5-lcd is the LCD process; LVGL arrives via cgo later. Spec: docs/design/lcd-ipc.md.
//
// Unimplemented. It exits non-zero so it cannot be mistaken for a working
// service.
package main

import (
	"log/slog"
	"os"
)

func main() {
	slog.New(slog.NewJSONHandler(os.Stderr, nil)).Error("m5-lcd is not implemented")
	os.Exit(1)
}
