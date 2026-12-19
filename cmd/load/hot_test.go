package main

import (
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"payout-ledger-lab/internal/ledger"
)

// A rejection or expired member must not shift receipts onto another job.
func TestIndependentReceipts(t *testing.T) {
	dsn := os.Getenv("LEDGER_TEST_DSN")
	if dsn == "" {
		t.Skip("requires disposable PostgreSQL")
	}
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		t.Fatal(err)
	}
	cfg.ConnConfig.RuntimeParams["search_path"] = "receipts"
	ctx := t.Context()
	db, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if _, err := db.Exec(ctx, "CREATE SCHEMA receipts"); err != nil {
		t.Fatal(err)
	}
	defer func() {
		if _, err := db.Exec(ctx, "DROP SCHEMA receipts CASCADE"); err != nil {
			t.Error(err)
		}
	}()
	if err := ledger.Setup(ctx, db); err != nil {
		t.Fatal(err)
	}
	jobs := trace(9, 12000, 1, 404, false)
	jobs[0].due = -time.Second
	jobs[2].Amount = 0
	jobs[4].due = -time.Second
	jobs[5].due = -time.Second
	jobs[6].due = -time.Second
	jobs[7].Amount = ledger.Opening * 2
	q := make(chan *job, len(jobs))
	for i := range jobs {
		q <- &jobs[i]
	}
	close(q)
	writeOrdinary(ctx, db, q, time.Now())
	want := []string{"expired", "ok", "error", "ok", "expired", "expired", "expired", "error", "ok"}
	for i, j := range jobs {
		if j.result != want[i] || j.result == "error" && j.code != "23514" {
			t.Errorf("job %d: %s %s", i, j.result, j.code)
		}
	}
	var ids string
	if err := db.QueryRow(ctx, "SELECT string_agg(request_id::text,',' ORDER BY request_id) FROM outbox").Scan(&ids); err != nil || ids != "2,4,9" {
		t.Fatalf("wrong outbox: %s %v", ids, err)
	}
}
