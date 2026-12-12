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
	t.Run("atomic batch", func(t *testing.T) {
		batch := []Transfer{{6, 4, 1, 30}, {7, 5, 1, Opening + 1}}
		if Batch(ctx, db, batch) == nil {
			t.Fatal("overspend in batch accepted")
		}
		batch[0].Amount = 31 // conflicts if the first member survived
		batch[1].Amount = 9
		for range 2 {
			if err := Batch(ctx, db, batch); err != nil {
				t.Fatal(err)
			}
		}
		var v int64
		if err := db.QueryRow(ctx, "SELECT balance FROM accounts WHERE id=1").Scan(&v); err != nil || v != Opening+40 {
			t.Fatal(v, err)
		}
	})
	t.Run("pending and folded credits", func(t *testing.T) {
		credit := Transfer{8, 4, 1, 25}
		for range 2 {
			if err := PostDeferred(ctx, db, credit); err != nil {
				t.Fatal(err)
			}
		}
		var before, visible int64
		if err := db.QueryRow(ctx, "SELECT a.balance,b.balance::bigint FROM accounts a JOIN balances b USING(id) WHERE id=1").Scan(&before, &visible); err != nil || visible != before+25 {
			t.Fatal(before, visible, err)
		}
		if PostDeferred(ctx, db, Transfer{9, 1, 3, visible + 1}) == nil {
			t.Fatal("overdraft")
		}
		if err := PostDeferred(ctx, db, Transfer{10, 1, 3, visible}); err != nil {
			t.Fatal(err)
		}
		if err := PostDeferred(ctx, db, Transfer{11, 4, 1, 31}); err != nil {
			t.Fatal(err)
		}
		for range 2 {
			if err := Compact(ctx, db); err != nil {
				t.Fatal(err)
			}
		}
		var v int64
		if err := db.QueryRow(ctx, "SELECT balance FROM accounts WHERE id=1").Scan(&v); err != nil || v != 31 {
			t.Fatal(v, err)
		}
	})
}
