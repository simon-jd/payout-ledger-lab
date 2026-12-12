// Package unknown models one lost payout reply on a virtual clock in seconds.
package unknown

import "strconv"

type State string

const (
	Ready   State = "READY"
	Unknown State = "UNKNOWN"
	Paid    State = "PAID"
	Unpaid  State = "NOT_PAID"
	Manual  State = "MANUAL"
)

type Reply string

const (
	Confirmed   Reply = "paid"
	Closed      Reply = "closed_unprocessed"
	Missing     Reply = "not_found"
	Pending     Reply = "pending"
	Unavailable Reply = "unavailable"
	Expired     Reply = "expired"
)

type Intent struct {
	ID                  int
	Key                 string
	State               State
	Since, Expires, End int
	Reason              string
	Queries             []string
}

func New(id int) *Intent {
	return &Intent{ID: id, Key: "intent-" + strconv.Itoa(id), State: Ready}
}

// SendOnce models the initial submission with no usable reply. The key's
// expiry is a contract known at submission, independent of the lost reply.
func (i *Intent) SendOnce(now, ttl int, submit func(int, string, int, int)) {
	if i.State != Ready {
		return
	}
	i.State, i.Since, i.Expires = Unknown, now, now+ttl
	submit(i.ID, i.Key, now, i.Expires)
}

// Resolve has only a lookup capability. Absence does not rule out delayed
// acceptance. Only an authoritative negative can close an intent as unpaid.
func (i *Intent) Resolve(lookup func(string, int) Reply) {
	if i.State != Unknown {
		return
	}
	at := i.Since
	var last Reply
	for delay := 1; ; delay *= 2 {
		at += delay
		if at >= i.Expires {
			i.State, i.End, i.Reason = Manual, i.Expires, "ttl_before_lookup"
			if last != "" {
				i.Reason = "ttl_after_" + string(last)
			}
			return
		}
		last = lookup(i.Key, at)
		i.Queries = append(i.Queries, strconv.Itoa(at-i.Since)+"="+string(last))
		switch last {
		case Confirmed:
			i.State = Paid
		case Closed:
			i.State = Unpaid
		case Expired:
			i.State = Manual
		default:
			continue
		}
		i.End, i.Reason = at, string(last)
		return
	}
}
