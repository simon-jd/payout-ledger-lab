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

// Collect before distributing to workers. Sending single jobs straight to
// idle consumers prevents grouping until a substantial WAL queue has formed.
// Flush a partial group after 500 µs, including singles in the deadline.
const ordinaryLimit = 4

type group struct {
	jobs [ordinaryLimit]*job
	size int
}

func collectOrdinary(queue <-chan *job, groups chan<- group) {
	defer close(groups)
	for first := range queue {
		current := group{size: 1}
		current.jobs[0] = first
		timer := time.NewTimer(500 * time.Microsecond)
	collect:
		for current.size < ordinaryLimit {
			select {
			case next, ok := <-queue:
				if !ok {
					break collect
				}
				current.jobs[current.size] = next
				current.size++
			case <-timer.C:
				break collect
			}
		}
		timer.Stop()
		groups <- current
	}
}

func writeOrdinary(ctx context.Context, db *pgxpool.Pool, groups <-chan group, start time.Time) {
	var batch [ordinaryLimit]ledger.Transfer
	for g := range groups {
		pending := g.jobs[:g.size]
		now := time.Since(start)
		count := 0
		for _, j := range pending {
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
