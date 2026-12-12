package main

import (
	"testing"
	"time"
)

func TestTrace(t *testing.T) {
	uniform := trace(1000, 1000, 1, 42, false)
	skew := trace(1000, 1000, 1, 42, true)
	hot := 0
	for i, j := range skew {
		u := uniform[i]
		if j.From != u.From || j.From == j.To || u.From == u.To || u.To == 1 || j.ID != int64(i+1) ||
			j.Amount != u.Amount || j.due != time.Duration(i)*time.Millisecond {
			t.Fatal("trace mismatch", i)
		}
		if j.To == 1 {
			hot++
		} else if j.To != u.To {
			t.Fatal("ordinary transfer changed")
		}
	}
	if hot != 200 {
		t.Fatal("hot count", hot)
	}
}
