package unknown

import (
	"reflect"
	"testing"
)

func TestLifecycle(t *testing.T) {
	cases := []struct {
		scenario               Scenario
		index                  int
		state                  State
		elapsed, queries, paid int
	}{
		{Lost, 0, Paid, 1, 1, 1},
		{Dropped, 0, Unpaid, 15, 4, 0},
		{Late, 28, Paid, 31, 5, 1},
		{Flaky, 2, Paid, 15, 4, 1},
		{Flaky, 5, Manual, 60, 5, 1},
		{ShortKey, 0, Manual, 1, 0, 1},
	}
	for _, tc := range cases {
		t.Run(string(tc.scenario), func(t *testing.T) {
			p := Simulate(tc.scenario, tc.index)
			i := New(17)
			i.SendOnce(9, p.TTL(), p.Submit)
			if i.State != Unknown {
				t.Fatal(i.State)
			}
			for range 2 {
				i.Resolve(p.Lookup)
				i.SendOnce(100, p.TTL(), p.Submit)
			}
			if i.State != tc.state || i.End-i.Since != tc.elapsed || len(i.Queries) != tc.queries || p.Settlements(i.ID, 200) != tc.paid {
				t.Fatalf("state or payment mismatch %+v", i)
			}
		})
	}
}

func TestMissingIsNotFinal(t *testing.T) {
	i := New(1)
	i.SendOnce(5, 10, func(int, string, int, int) {})
	var polls []int
	i.Resolve(func(key string, at int) Reply {
		if key != i.Key {
			t.Fatal(key)
		}
		polls = append(polls, at)
		return Missing
	})
	if !reflect.DeepEqual(polls, []int{6, 8, 12}) || i.State != Manual || i.End != 15 {
		t.Fatal(polls, i)
	}
}

func TestProviderCountsPostExpiryReplay(t *testing.T) {
	p := Simulate(ShortKey, 0)
	p.Submit(1, "a", 0, 1)
	p.Submit(1, "a", 0, 1)
	if p.Settlements(1, 0) != 1 {
		t.Fatal("same-key deduplication failed")
	}
	p.Submit(1, "a", 1, 2)
	if p.Settlements(1, 1) != 2 {
		t.Fatal("expired-key duplicate invisible")
	}
}
