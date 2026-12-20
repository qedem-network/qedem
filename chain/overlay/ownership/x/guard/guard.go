// Package guard enforces the constitution at the message router.
//
// The Cosmos SDK checks a "circuit breaker" before EVERY message it executes:
// messages in user transactions, messages run by a passed governance
// proposal, and messages nested in authz MsgExec. Upstream this hook is used
// by x/circuit, which lets privileged accounts switch message types OFF
// (for example all transfers). Here the hook is used the other way round: a
// fixed, keyless rule set that refuses the messages that could freeze, seize,
// or change the money rules. There is no admin, no key, and no message that
// can switch the guard off.
package guard

import (
	"context"

	"github.com/cosmos/evm/evmd/ownership/protocol/constitution"
)

// Guard implements baseapp.CircuitBreaker.
type Guard struct{}

// New returns the constitutional guard.
func New() Guard { return Guard{} }

// IsAllowed refuses any message the constitution forbids. The returned error
// text names the article, so a failed governance proposal records why.
func (Guard) IsAllowed(_ context.Context, typeURL string) (bool, error) {
	if err := constitution.Check(typeURL); err != nil {
		return false, err
	}
	return true, nil
}
