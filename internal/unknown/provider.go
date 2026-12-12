package unknown

type Scenario string

const (
	Lost     Scenario = "lost_reply"
	Dropped  Scenario = "not_processed"
	Late     Scenario = "late_processing"
	Flaky    Scenario = "unstable_query"
	ShortKey Scenario = "key_expiry"
)

var Scenarios = []Scenario{Lost, Dropped, Late, Flaky, ShortKey}

type record struct {
	start, expires, settles, polls int
}

type payment struct {
	intent, at int
}

// Provider keeps the side effects separately from the expiring key index.
// A submission after expiry can schedule another payout for the same intent.
type Provider struct {
	scenario Scenario
	index    int
	keys     map[string]*record
	payments []payment
}

func Simulate(s Scenario, index int) *Provider {
	return &Provider{scenario: s, index: index, keys: make(map[string]*record)}
}

func (p *Provider) TTL() int {
	if p.scenario == ShortKey {
		return 1
	}
	return 60
}

func (p *Provider) Submit(id int, key string, at, expires int) {
	if prev := p.keys[key]; prev != nil && at < prev.expires {
		return
	}
	r := &record{start: at, expires: expires, settles: at}
	p.keys[key] = r
	if p.scenario == Dropped {
		return
	}
	if p.scenario == Late {
		r.settles += 2 + p.index%29
	}
	p.payments = append(p.payments, payment{id, r.settles})
}

func (p *Provider) Lookup(key string, at int) Reply {
	r := p.keys[key]
	if r == nil {
		return Missing
	}
	if at >= r.expires {
		return Expired
	}
	r.polls++
	if p.scenario == Dropped {
		// The simulated provider closes admission irrevocably at ten seconds.
		if at-r.start < 10 {
			return Missing
		}
		return Closed
	}
	if p.scenario == Flaky && r.polls <= 1+p.index%6 {
		return Unavailable
	}
	if at < r.settles {
		return Pending
	}
	return Confirmed
}

func (p *Provider) Settlements(id, horizon int) int {
	n := 0
	for _, payment := range p.payments {
		if payment.intent == id && payment.at <= horizon {
			n++
		}
	}
	return n
}
