// Package ledger posts transfers to a fresh PostgreSQL database.
package ledger

import (
	"context"
	_ "embed"
	"fmt"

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
	ids, sources, destinations, amounts := columns(items)
	_, err := db.Exec(ctx, "SELECT post_batch($1,$2,$3,$4)", ids, sources, destinations, amounts)
	return err
}

// GroupLimit bounds the locks taken by an ordinary writer in one transaction.
const GroupLimit = 16

// PostGroup returns one SQLSTATE per transfer in order. An empty code is
// success. A transaction-level error invalidates all results, including
// ambiguous network failures, and must never trigger blind resubmission.
func PostGroup(ctx context.Context, db *pgxpool.Pool, items []Transfer) ([]string, error) {
	if len(items) == 0 || len(items) > GroupLimit {
		return nil, fmt.Errorf("invalid group size %d", len(items))
	}
	ids, sources, destinations, amounts := columns(items)
	var codes []string
	err := db.QueryRow(ctx, "SELECT post_group($1,$2,$3,$4)", ids, sources, destinations, amounts).Scan(&codes)
	if err != nil {
		return nil, err
	}
	if len(codes) != len(items) {
		return nil, fmt.Errorf("expected %d results, got %d", len(items), len(codes))
	}
	return codes, nil
}

func columns(items []Transfer) ([]int64, []int32, []int32, []int64) {
	n := len(items)
	ids, amounts := make([]int64, n), make([]int64, n)
	sources, destinations := make([]int32, n), make([]int32, n)
	for i, t := range items {
		ids[i], sources[i], destinations[i], amounts[i] = t.ID, t.From, t.To, t.Amount
	}
	return ids, sources, destinations, amounts
}

func PostDeferred(ctx context.Context, db *pgxpool.Pool, t Transfer) error {
	_, err := db.Exec(ctx, "SELECT post($1,$2,$3,$4,true)", t.ID, t.From, t.To, t.Amount)
	return err
}

func Compact(ctx context.Context, db *pgxpool.Pool) error {
	_, err := db.Exec(ctx, "SELECT fold_credits()")
	return err
}
