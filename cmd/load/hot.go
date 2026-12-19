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

// Drain only requests already queued. When demand is low a singleton
// follows the original transaction path with no collection delay.
func writeOrdinary(ctx context.Context, db *pgxpool.Pool, q <-chan *job, start time.Time) {
	// A wide union of independently locked accounts creates lock convoys.
	const ordinaryLimit = 4
	var pending [ordinaryLimit]*job
	var batch [ordinaryLimit]ledger.Transfer
	for first := range q {
		pending[0] = first
		n := 1
	collect:
		for n < len(pending) {
			select {
			case j, ok := <-q:
				if !ok {
					break collect
				}
				pending[n] = j
				n++
			default:
				break collect
			}
		}
		now := time.Since(start)
		count := 0
		for _, j := range pending[:n] {
			if !j.expired(now) {
				pending[count] = j
				batch[count] = j.Transfer
				count++
			}
		}
		switch count {
		case 0:
			continue
		case 1:
			err := ledger.Post(ctx, db, batch[0])
			pending[0].finish(time.Since(start), err)
		default:
			codes, err := ledger.PostGroup(ctx, db, batch[:count])
			done := time.Since(start)
			for i, j := range pending[:count] {
				j.finish(done, err)
				if err == nil && codes[i] != "" {
					j.result, j.code = "error", codes[i]
				}
			}
		}
	}
}
