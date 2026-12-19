package ledger

import (
	"context"
	"errors"
	"math"
	"math/rand/v2"
	"os"
	"sync"
	"testing"

	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Compare the entire durable state, including outbox records, to independent
// single-transaction posts in a fresh schema on the same database.
func TestPostingGroups(t *testing.T) {
	dsn := os.Getenv("LEDGER_TEST_DSN")
	if dsn == "" {
		t.Skip("requires disposable PostgreSQL")
	}
	ctx := context.Background()
	schema := func(name string) *pgxpool.Pool {
		cfg, err := pgxpool.ParseConfig(dsn)
		if err != nil {
			t.Fatal(err)
		}
		cfg.ConnConfig.RuntimeParams["search_path"] = name
		db, err := pgxpool.NewWithConfig(ctx, cfg)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(db.Close)
		if _, err := db.Exec(ctx, "CREATE SCHEMA "+name); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() {
			if _, err := db.Exec(ctx, "DROP SCHEMA "+name+" CASCADE"); err != nil {
				t.Error(err)
			}
		})
		if err := Setup(ctx, db); err != nil {
			t.Fatal(err)
		}
		return db
	}
	ref, db := schema("ref_ledger"), schema("group_ledger")
	code := func(err error) string {
		if err == nil {
			return ""
		}
		var p *pgconn.PgError
		if !errors.As(err, &p) {
			t.Fatal(err)
		}
		return p.Code
	}
	compare := func(group []Transfer) {
		t.Helper()
		results, err := PostGroup(ctx, db, group)
		if err != nil || len(results) != len(group) {
			t.Fatalf("results=%v err=%v", results, err)
		}
		for i, v := range group {
			want, got := code(Post(ctx, ref, v)), results[i]
			if got != want {
				t.Fatalf("%+v code %s, expected %s", v, got, want)
			}
		}
	}
	compare([]Transfer{{1, 2, 3, 10}, {1, 2, 3, 10}, {1, 2, 3, 20}, {3, 2, 4, Opening}, {4, 3, 4, Opening + 10},
		{5, 5, 5, 10}, {6, 2, -1, 1}, {7, 5, 6, 0}, {8, 5, 6, -1}, {9, 6, 5, math.MaxInt64}, {10, 4, 5, 2}, {3, 2, 4, 1}})
	rng := rand.New(rand.NewPCG(18, 29))
	for n := 0; n < 64; n++ {
		x := make([]Transfer, 16)
		for j := range x {
			x[j] = Transfer{int64(11 + rng.IntN(2500)), int32(2 + rng.IntN(75)), int32(2 + rng.IntN(75)), int64(1 + rng.IntN(100000))}
		}
		compare(x)
	}
	for _, table := range []string{"accounts", "balances", "entries", "transfers", "outbox"} {
		a, b := "TABLE ref_ledger."+table, "TABLE group_ledger."+table
		var equal bool
		if err := db.QueryRow(ctx, "SELECT NOT EXISTS (("+a+" EXCEPT ALL "+b+") UNION ALL ("+b+" EXCEPT ALL "+a+"))").Scan(&equal); err != nil || !equal {
			t.Fatalf("%s diff=%v, err=%v", table, !equal, err)
		}
	}
	cancelled, cancel := context.WithCancel(ctx)
	cancel()
	if _, err := PostGroup(cancelled, db, []Transfer{{10001, 2, 3, 1}}); err == nil {
		t.Fatal("accepted cancelled context")
	}
	var wg sync.WaitGroup
	for i := range 32 {
		wg.Go(func() {
			pair := []Transfer{{10002, 92, 93, 7}, {10003, 93, 92, 11}}
			if i%2 == 0 {
				pair[0], pair[1] = pair[1], pair[0]
			}
			res, err := PostGroup(ctx, db, pair)
			if err != nil || len(res) != 2 || res[0] != "" || res[1] != "" {
				t.Errorf("duplicate replay: %v, %v", res, err)
			}
		})
	}
	wg.Wait()
	var ok bool
	if err := db.QueryRow(ctx, "SELECT (SELECT count(*) FROM transfers WHERE request_id>=10001)=2 AND (SELECT sum(delta) FROM entries WHERE request_id>=10001)=0 AND (SELECT count(*) FROM outbox WHERE request_id>=10001)=2 AND (SELECT balance FROM accounts WHERE id=92)=$1", int64(Opening+4)).Scan(&ok); err != nil || !ok {
		t.Fatal("concurrent replay failed", err)
	}
}
