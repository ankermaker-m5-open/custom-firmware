// Command m5-sv supervises the agent services. Spec: docs/design/boot-and-services.md.
//
// Unimplemented. It exits non-zero so it cannot be mistaken for a working
// service.
package main

import (
	"log/slog"
	"os"
)

func main() {
	slog.New(slog.NewJSONHandler(os.Stderr, nil)).Error("m5-sv is not implemented")
	os.Exit(1)
}
