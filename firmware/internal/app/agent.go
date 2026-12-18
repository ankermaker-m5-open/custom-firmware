// Package app composes the domain, ports and adapters into the running agent.
package app

import (
	"context"
	"errors"
	"fmt"
	"log/slog"

	"custom-ankerm5/firmware/internal/domain/state"
)

// Config holds the Agent's injected dependencies.
type Config struct {
	Log *slog.Logger
}

// Agent owns the state machine and the main loop. Construct with NewAgent.
type Agent struct {
	machine *state.Machine
	log     *slog.Logger
}

// NewAgent constructs an Agent in the offline state. It does no I/O.
func NewAgent(cfg Config) (*Agent, error) {
	if cfg.Log == nil {
		return nil, errors.New("app: Log required")
	}
	machine, err := state.New(state.Offline)
	if err != nil {
		return nil, fmt.Errorf("app: state machine: %w", err)
	}
	return &Agent{machine: machine, log: cfg.Log}, nil
}

// Run owns the Agent's lifetime and returns ctx.Err() when ctx ends. No
// adapters are wired yet, so the agent stays offline.
func (a *Agent) Run(ctx context.Context) error {
	a.log.Info("agent started", "state", a.machine.Current())
	<-ctx.Done()
	a.log.Info("agent stopped", "state", a.machine.Current())
	return ctx.Err()
}
