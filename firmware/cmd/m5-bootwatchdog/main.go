// Command m5-bootwatchdog reverts the OTA slot after a failed boot. Spec: docs/design/boot-and-services.md.
//
// Unimplemented. It exits non-zero so it cannot be mistaken for a working
// service.
package main

import (
	"log/slog"
	"os"
)

func main() {
	slog.New(slog.NewJSONHandler(os.Stderr, nil)).Error("m5-bootwatchdog is not implemented")
	os.Exit(1)
}
