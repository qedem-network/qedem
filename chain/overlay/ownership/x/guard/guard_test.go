package guard

import (
	"context"
	"testing"

	"github.com/cosmos/cosmos-sdk/baseapp"
)

// The guard must satisfy the SDK hook that runs before every message.
var _ baseapp.CircuitBreaker = Guard{}

func TestGuardRefusesFreeze(t *testing.T) {
	for _, url := range []string{
		"/cosmos.bank.v1beta1.MsgSetSendEnabled",
		"/cosmos.evm.vm.v1.MsgUpdateParams",
		"/cosmos.mint.v1beta1.MsgUpdateParams",
	} {
		ok, err := New().IsAllowed(context.Background(), url)
		if ok || err == nil {
			t.Fatalf("%s was allowed", url)
		}
	}
}

func TestGuardAllowsPayments(t *testing.T) {
	for _, url := range []string{
		"/cosmos.bank.v1beta1.MsgSend",
		"/cosmos.evm.vm.v1.MsgEthereumTx",
		"/cosmos.gov.v1.MsgVote",
	} {
		ok, err := New().IsAllowed(context.Background(), url)
		if !ok || err != nil {
			t.Fatalf("%s was refused: %v", url, err)
		}
	}
}
