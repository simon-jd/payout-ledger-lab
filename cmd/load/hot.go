package main

import (
	"context"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"payout-ledger-lab/internal/ledger"
)

// H1 has one FIFO consumer. All members see the same commit response time.
func writeHot(ctx context.Context, db *pgxpool.Pool, hot <-chan *job, start time.Time) int {
	batches := 0
	for first := range hot {
		pending := []*job{first}
		timer := time.NewTimer(2 * time.Millisecond)
	collect:
		for len(pending) < 16 {
			select {
			case j, ok := <-hot:
				if !ok {
					break collect
				}
				pending = append(pending, j)
			case <-timer.C:
				break collect
			}
		}
		timer.Stop()
		now := time.Since(start)
		batch := make([]ledger.Transfer, 0, len(pending))
		for _, j := range pending {
			if !j.expired(now) {
				batch = append(batch, j.Transfer)
			}
		}
		if len(batch) == 0 {
			continue
		}
		err := ledger.Batch(ctx, db, batch)
		done := time.Since(start)
		batches++
		for _, j := range pending {
			if j.result == "" {
				j.finish(done, err)
			}
		}
	}
	return batches
}

func compact(ctx context.Context, db *pgxpool.Pool, stop <-chan struct{}, count *int) error {
	ticker := time.NewTicker(250 * time.Millisecond)
	defer ticker.Stop()
	for {
		select {
		case <-stop:
			return nil
		case <-ticker.C:
			if err := ledger.Compact(ctx, db); err != nil {
				return err
			}
			*count++
		}
	}
}
