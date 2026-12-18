package job_test

import (
	"math"
	"testing"
	"time"

	"custom-ankerm5/firmware/internal/domain/job"
)

func TestDecideRecovery(t *testing.T) {
	t.Parallel()
	at := job.Position{X: 117, Y: 80, Z: 12.4}
	// Marlin drained its queue and stopped exactly where expected.
	base := job.Evidence{
		SinceFirstQuery: job.RecoveryGrace, Replied: true,
		Expected: at, Actual: at, LineAligned: true, HasLayerIndex: true,
	}
	wait := job.Decision{Action: job.Wait}
	next := job.Decision{Action: job.Resume, From: job.NextCommand}
	layer := job.Decision{Action: job.Resume, From: job.LayerBoundary}
	abort := func(r job.AbortReason) job.Decision { return job.Decision{Action: job.Abort, Reason: r} }

	cases := []struct {
		name string
		edit func(*job.Evidence)
		want job.Decision
	}{
		{"idle in position", func(*job.Evidence) {}, next},
		{"still executing ignores position", func(e *job.Evidence) { e.QueuedCommands = 3; e.Actual = job.Position{} }, next},
		{"inside grace period", func(e *job.Evidence) { e.SinceFirstQuery = job.RecoveryGrace - 1 }, wait},
		{"silent at the limit", func(e *job.Evidence) { e.Replied = false; e.SinceFirstQuery = job.MarlinSilenceLimit }, wait},
		{"silent past the limit", func(e *job.Evidence) { e.Replied = false; e.SinceFirstQuery = job.MarlinSilenceLimit + 1 }, abort(job.ReasonMarlinDisconnect)},
		{"replied late is fine", func(e *job.Evidence) { e.SinceFirstQuery = time.Minute }, next},
		{"rebooted beats everything", func(e *job.Evidence) { e.MarlinRebooted = true; e.QueuedCommands = 3; e.SinceFirstQuery = 0 }, abort(job.ReasonMarlinRebooted)},
		{"small position error", func(e *job.Evidence) { e.Actual.X += 0.4 }, next},
		{"x off", func(e *job.Evidence) { e.Actual.X += 0.6 }, abort(job.ReasonLostSync)},
		{"y off", func(e *job.Evidence) { e.Actual.Y -= 0.6 }, abort(job.ReasonLostSync)},
		{"one layer off in z", func(e *job.Evidence) { e.Actual.Z += 0.2 }, abort(job.ReasonLostSync)},
		{"unparsed position", func(e *job.Evidence) { e.Actual.Z = math.NaN() }, abort(job.ReasonLostSync)},
		{"misaligned backs up a layer", func(e *job.Evidence) { e.LineAligned = false }, layer},
		{"misaligned while executing", func(e *job.Evidence) { e.LineAligned = false; e.QueuedCommands = 3 }, layer},
		{"misaligned without index", func(e *job.Evidence) { e.LineAligned = false; e.HasLayerIndex = false }, abort(job.ReasonLostSync)},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			e := base
			tc.edit(&e)
			if got := job.DecideRecovery(e); got != tc.want {
				t.Fatalf("got %+v, want %+v", got, tc.want)
			}
		})
	}
}
