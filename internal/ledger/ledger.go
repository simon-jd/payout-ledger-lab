// Package ledger posts transfers to a fresh PostgreSQL database.
package ledger

import (
	"context"
	_ "embed"

	"github.com/jackc/pgx/v5/pgxpool"
)

//go:embed schema.sql
var schema string

const (
	Accounts = 10001
	Opening  = 1_000_000_000
)

type Transfer struct {
	ID       int64
	From, To int32
	Amount   int64
}

func Setup(ctx context.Context, db *pgxpool.Pool) error {
	if _, err := db.Exec(ctx, schema); err != nil {
		return err
	}
	_, err := db.Exec(ctx, "INSERT INTO accounts SELECT i, $1::bigint FROM generate_series(1,$2::integer) AS i", int64(Opening), int32(Accounts))
	return err
}

func Post(ctx context.Context, db *pgxpool.Pool, t Transfer) error {
	_, err := db.Exec(ctx, "SELECT post($1,$2,$3,$4,false)", t.ID, t.From, t.To, t.Amount)
	return err
}

// Batch commits every member together, or none of them.
func Batch(ctx context.Context, db *pgxpool.Pool, items []Transfer) error {
	n := len(items)
	ids, amounts := make([]int64, n), make([]int64, n)
	sources, destinations := make([]int32, n), make([]int32, n)
	for i, t := range items {
		ids[i], sources[i], destinations[i], amounts[i] = t.ID, t.From, t.To, t.Amount
	}
	_, err := db.Exec(ctx, "SELECT post_batch($1,$2,$3,$4)", ids, sources, destinations, amounts)
	return err
}

func PostDeferred(ctx context.Context, db *pgxpool.Pool, t Transfer) error {
	_, err := db.Exec(ctx, "SELECT post($1,$2,$3,$4,true)", t.ID, t.From, t.To, t.Amount)
	return err
}

func Compact(ctx context.Context, db *pgxpool.Pool) error {
	_, err := db.Exec(ctx, "SELECT fold_credits()")
	return err
}
