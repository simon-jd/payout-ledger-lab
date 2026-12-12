package ledger

import (
	"context"
	"os"
	"sync"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestTransfer(t *testing.T) {
	uri := os.Getenv("LEDGER_TEST_DSN")
	if uri == "" {
		t.Skip("requires a disposable PostgreSQL database")
	}
	ctx := context.Background()
	db, err := pgxpool.New(ctx, uri)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if err := Setup(ctx, db); err != nil {
		t.Fatal(err)
	}
	var wg sync.WaitGroup
	for i := 0; i < 12; i++ {
		wg.Go(func() {
			if err := Post(ctx, db, Transfer{1, 2, 3, 60}); err != nil {
				t.Error(err)
			}
		})
	}
	wg.Wait()
	for _, bad := range []Transfer{{1, 2, 3, 61}, {2, 2, 3, Opening}, {3, 2, 2, 1}, {4, 2, 3, -1}, {5, 2, 0, 1}} {
		if Post(ctx, db, bad) == nil {
			t.Fatalf("accepted %+v", bad)
		}
	}
	var ok bool
	err = db.QueryRow(ctx, `SELECT
      (SELECT count(*) FROM transfers)=1 AND (SELECT count(*) FROM outbox)=1 AND
      (SELECT count(*) FROM entries)=2 AND (SELECT sum(delta) FROM entries)=0 AND
      (SELECT balance FROM accounts WHERE id=2)=$1::bigint-60 AND
      (SELECT balance FROM accounts WHERE id=3)=$1::bigint+60`, int64(Opening)).Scan(&ok)
	if err != nil || !ok {
		t.Fatalf("transaction invariants: %v, %v", ok, err)
	}
}
