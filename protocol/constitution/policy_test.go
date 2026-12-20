package constitution

import (
	"errors"
	"testing"
)

// OWN / GOV tests: every known freeze or capture lever is refused.
func TestFreezeAndCaptureLeversAreForbidden(t *testing.T) {
	levers := map[string]string{
		"/cosmos.bank.v1beta1.MsgSetSendEnabled":        "OWN-01 freeze all COIN transfers",
		"/cosmos.bank.v1beta1.MsgUpdateParams":          "OWN-01 default_send_enabled=false",
		"/cosmos.evm.vm.v1.MsgUpdateParams":             "OWN-02 EVM address block-list",
		"/cosmos.circuit.v1.MsgTripCircuitBreaker":      "OWN-03 disable transfer messages",
		"/cosmos.mint.v1beta1.MsgUpdateParams":          "MON-08 change inflation",
		"/cosmos.distribution.v1beta1.MsgUpdateParams":  "MON-09 divert all rewards",
		"/cosmos.staking.v1beta1.MsgUpdateParams":       "OPN-01 100-year unbonding lock",
		"/cosmos.slashing.v1beta1.MsgUpdateParams":      "OPN-02 100% slash = confiscation",
		"/cosmos.evm.feemarket.v1.MsgUpdateParams":      "OPN-03 price users out",
		"/cosmos.consensus.v1.MsgUpdateParams":          "OPN-04 halt by block gas 0",
		"/cosmos.auth.v1beta1.MsgUpdateParams":          "OPN-05 absurd signature cost",
		"/cosmos.gov.v1.MsgUpdateParams":                "GOV-01 quorum to zero",
		"/some.future.module.v1.MsgUpdateParams":        "GOV-02 unknown future lever (deny by default)",
		"/cosmos.evm.vm.v1.MsgRegisterPreinstalls":      "OWN-04 code at chosen addresses",
		"/cosmos.circuit.v1.MsgAuthorizeCircuitBreaker": "OWN-03 grant circuit power",
	}
	for url, why := range levers {
		err := Check(url)
		var v *Violation
		if !errors.As(err, &v) {
			t.Errorf("%s (%s) was NOT blocked", url, why)
		}
	}
}

// Ordinary use of the chain must keep working — a guard that blocks normal
// payments would itself be a freeze.
func TestOrdinaryUseIsAllowed(t *testing.T) {
	ok := []string{
		"/cosmos.bank.v1beta1.MsgSend",
		"/cosmos.bank.v1beta1.MsgMultiSend",
		"/cosmos.evm.vm.v1.MsgEthereumTx",
		"/cosmos.staking.v1beta1.MsgDelegate",
		"/cosmos.staking.v1beta1.MsgUndelegate",
		"/cosmos.staking.v1beta1.MsgBeginRedelegate",
		"/cosmos.staking.v1beta1.MsgCreateValidator",
		"/cosmos.staking.v1beta1.MsgEditValidator",
		"/cosmos.distribution.v1beta1.MsgWithdrawDelegatorReward",
		"/cosmos.distribution.v1beta1.MsgCommunityPoolSpend",
		"/cosmos.gov.v1.MsgSubmitProposal",
		"/cosmos.gov.v1.MsgVote",
		"/cosmos.gov.v1.MsgDeposit",
		"/cosmos.authz.v1beta1.MsgExec",
		"/cosmos.authz.v1beta1.MsgGrant",
		"/cosmos.upgrade.v1beta1.MsgSoftwareUpgrade",
		"/cosmos.evm.erc20.v1.MsgConvertERC20",
		"/cosmos.evm.erc20.v1.MsgUpdateParams",
		"/ibc.applications.transfer.v1.MsgTransfer",
		"/cosmos.slashing.v1beta1.MsgUnjail",
	}
	for _, url := range ok {
		if err := Check(url); err != nil {
			t.Errorf("ordinary message %s blocked: %v", url, err)
		}
	}
}

func TestListsAreDisjointAndSorted(t *testing.T) {
	f := ForbiddenTypeURLs()
	for i := 1; i < len(f); i++ {
		if f[i-1] >= f[i] {
			t.Fatal("forbidden list not sorted/unique")
		}
	}
	for _, a := range AllowedParamUpdates() {
		if _, bad := forbidden[a]; bad {
			t.Fatalf("%s is both allowed and forbidden", a)
		}
		if Check(a) != nil {
			t.Fatalf("allow-listed %s is blocked", a)
		}
	}
}
