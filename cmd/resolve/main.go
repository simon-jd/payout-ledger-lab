// Command resolve writes a per-intent trace. It does not use wall time.
package main

import (
	"encoding/csv"
	"fmt"
	"log"
	"os"
	"strconv"
	"strings"

	"payout-ledger-lab/internal/unknown"
)

func main() {
	out := csv.NewWriter(os.Stdout)
	if err := out.Write([]string{"id", "key", "scenario", "ttl_s", "state", "reason", "elapsed_s", "queries", "settlements"}); err != nil {
		log.Fatal(err)
	}
	id := 0
	for _, scenario := range unknown.Scenarios {
		for index := range 100 {
			id++
			p := unknown.Simulate(scenario, index)
			i := unknown.New(id)
			i.SendOnce(0, p.TTL(), p.Submit)
			i.Resolve(p.Lookup)
			err := out.Write([]string{strconv.Itoa(i.ID), i.Key, string(scenario), strconv.Itoa(i.Expires - i.Since),
				string(i.State), i.Reason, strconv.Itoa(i.End - i.Since), strings.Join(i.Queries, "|"), fmt.Sprint(p.Settlements(id, 60))})
			if err != nil {
				log.Fatal(err)
			}
		}
	}
	out.Flush()
	if err := out.Error(); err != nil {
		log.Fatal(err)
	}
}
