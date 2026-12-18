package app_test

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"testing"

	"custom-ankerm5/firmware/internal/app"
)

func TestNewAgent_RequiresLog(t *testing.T) {
	t.Parallel()
	if _, err := app.NewAgent(app.Config{}); err == nil {
		t.Fatal("NewAgent accepted a nil logger")
	}
}

func TestAgent_RunStopsOnCancel(t *testing.T) {
	t.Parallel()
	a, err := app.NewAgent(app.Config{Log: slog.New(slog.NewTextHandler(io.Discard, nil))})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := a.Run(ctx); !errors.Is(err, context.Canceled) {
		t.Fatalf("Run = %v, want context.Canceled", err)
	}
}
