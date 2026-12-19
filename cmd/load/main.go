// Command load drives a fresh ledger from a precomputed open-loop trace.
package main

import (
	"context"
	"encoding/csv"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log"
	"math/rand/v2"
	"os"
	"strconv"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"payout-ledger-lab/internal/ledger"
)

const (
	workers = 32
	budget  = 250 * time.Millisecond
)

type job struct {
	ledger.Transfer
	due, done, start time.Duration
	result, code     string
}

func trace(count, rate int, first int64, seed uint64, skew bool) []job {
	r := rand.New(rand.NewPCG(seed, uint64(first)))
	jobs := make([]job, count)
	hotIndex := 0
	for i := range jobs {
		if i%5 == 0 {
			hotIndex = r.IntN(5)
		}
		src := int32(2 + r.IntN(ledger.Accounts-1))
		dst := int32(2 + r.IntN(ledger.Accounts-2))
		if dst >= src {
			dst++
		}
		if skew && i%5 == hotIndex {
			dst = 1
		}
		jobs[i] = job{Transfer: ledger.Transfer{ID: first + int64(i), From: src, To: dst, Amount: 1 + int64(r.IntN(100))},
			due: time.Duration(i) * time.Second / time.Duration(rate)}
	}
	return jobs
}

func (j *job) finish(done time.Duration, err error) {
	j.done = done
	j.result = "ok"
	if err != nil {
		j.result = "error"
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) {
			j.code = pgErr.Code
		} else {
			j.code = fmt.Sprintf("%T", err)
		}
	}
}

func (j *job) expired(elapsed time.Duration) bool {
	j.start = elapsed
	if elapsed-j.due < budget {
		return false
	}
	j.done, j.result = elapsed, "expired"
	return true
}

type samples struct {
	Polls, Active, Waiting int
	Batches, Compactions   int
	Wait                   map[string]int
}

// Sample backends, including zero-wait samples. Use an independent connection.
func (s *samples) observe(ctx context.Context, conn *pgx.Conn, stop <-chan struct{}) error {
	ticker := time.NewTicker(10 * time.Millisecond)
	defer ticker.Stop()
	for {
		select {
		case <-stop:
			return nil
		case <-ticker.C:
			var active, waiting int
			var buckets map[string]int
			err := conn.QueryRow(ctx, `SELECT coalesce(sum(n),0)::int, coalesce(sum(n) FILTER (WHERE wait_event_type='Lock'),0)::int,
                coalesce(jsonb_object_agg(bucket,n),'{}') FROM (SELECT wait_event_type,
                coalesce(wait_event_type||':'||wait_event, 'running') bucket, count(*) n
                FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()
                AND backend_type='client backend' AND state='active' GROUP BY 1,2) sample`).Scan(&active, &waiting, &buckets)
			if err != nil {
				return err
			}
			for key, n := range buckets {
				s.Wait[key] += n
			}
			s.Polls++
			s.Active += active
			s.Waiting += waiting
		}
	}
}

func run(ctx context.Context, db *pgxpool.Pool, observer *pgx.Conn, jobs []job, mode string) (samples, error) {
	locks := samples{Wait: make(map[string]int)}
	stop := make(chan struct{})
	observed := make(chan error, 1)
	go func() { observed <- locks.observe(ctx, observer, stop) }()
	maintenance := make(chan error, 1)
	post := ledger.Post
	if mode == "H2" {
		post = ledger.PostDeferred
		go func() { maintenance <- compact(ctx, db, stop, &locks.Compactions) }()
	} else {
		maintenance <- nil
	}
	q := make(chan *job, len(jobs))
	var wg sync.WaitGroup
	start := time.Now()
	ordinary := workers
	var hot chan *job
	var groups chan group
	if mode == "H1" {
		ordinary--
		groups = make(chan group, len(jobs))
		wg.Go(func() { collectOrdinary(q, groups) })
		hot = make(chan *job, len(jobs))
		wg.Go(func() { locks.Batches = writeHot(ctx, db, hot, start) })
	}
	for range ordinary {
		wg.Go(func() {
			if mode == "H1" {
				writeOrdinary(ctx, db, groups, start)
				return
			}
			for j := range q {
				if j.expired(time.Since(start)) {
					continue
				}
				err := post(ctx, db, j.Transfer)
				j.finish(time.Since(start), err)
			}
		})
	}
	for i := range jobs {
		j := &jobs[i]
		time.Sleep(j.due - time.Since(start))
		if hot != nil && j.To == 1 {
			hot <- j
		} else {
			q <- j
		}
	}
	close(q)
	if hot != nil {
		close(hot)
	}
	wg.Wait()
	close(stop)
	err := errors.Join(<-observed, <-maintenance)
	return locks, err
}

func writeTrace(w *csv.Writer, phase string, jobs []job) error {
	for _, j := range jobs {
		if err := w.Write([]string{phase, strconv.FormatInt(j.ID, 10), fmt.Sprint(j.From), fmt.Sprint(j.To),
			fmt.Sprint(j.Amount), fmt.Sprint(j.due.Nanoseconds()), fmt.Sprint(j.done.Nanoseconds()), j.result, j.code, strconv.FormatInt(j.start.Nanoseconds(), 10)}); err != nil {
			return err
		}
	}
	w.Flush()
	return w.Error()
}

func main() {
	mode := flag.String("mode", "H0", "uniform, H0, H1 or H2")
	rate := flag.Int("rate", 4000, "offered transfers per second")
	seconds := flag.Int("seconds", 12, "measurement seconds")
	warm := flag.Int("warm", 2, "warmup seconds")
	seed := flag.Uint64("seed", 1, "trace seed")
	flag.Parse()
	switch *mode {
	case "uniform", "H0", "H1", "H2":
	default:
		log.Fatal("unknown mode")
	}
	if *rate <= 0 || *rate%5 != 0 || *warm < 1 || *seconds < 1 {
		log.Fatal("positive durations and a positive rate divisible by five required")
	}
	ctx := context.Background()
	cfg, err := pgxpool.ParseConfig(os.Getenv("LEDGER_DSN"))
	if err != nil {
		log.Fatal(err)
	}
	cfg.MaxConns = workers
	cfg.MinConns = workers
	db, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		log.Fatal(err)
	}
	defer db.Close()
	if err := ledger.Setup(ctx, db); err != nil {
		log.Fatal(err)
	}
	observer, err := pgx.ConnectConfig(ctx, cfg.ConnConfig.Copy())
	if err != nil {
		log.Fatal(err)
	}
	defer observer.Close(ctx)
	out, err := os.OpenFile("requests.csv", os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		log.Fatal(err)
	}
	w := csv.NewWriter(out)
	if err := w.Write([]string{"phase", "id", "payer", "payee", "amount", "due_ns", "done_ns", "result", "code", "start_ns"}); err != nil {
		log.Fatal(err)
	}
	first := int64(1)
	for _, p := range []struct {
		name     string
		duration int
	}{{"warm", *warm}, {"measure", *seconds}} {
		jobs := trace(*rate*p.duration, *rate, first, *seed, *mode != "uniform")
		first += int64(len(jobs))
		locks, err := run(ctx, db, observer, jobs, *mode)
		if err != nil {
			log.Fatal(err)
		}
		if err := writeTrace(w, p.name, jobs); err != nil {
			log.Fatal(err)
		}
		if p.name == "measure" {
			if err := json.NewEncoder(os.Stdout).Encode(locks); err != nil {
				log.Fatal(err)
			}
		}
	}
	if err := out.Close(); err != nil {
		log.Fatal(err)
	}
}
