package monetary

import (
	"strings"
	"testing"

	pm "github.com/cosmos/evm/evmd/ownership/protocol/monetary"
)

// The genesis file decides whether a chain has the security fund. Anything but
// "exactly 10,000,000 COIN" or "no fund" must be refused before the chain starts.
func TestGenesisSecurityFundValidation(t *testing.T) {
	full := pm.SecurityFundTotal().String()
	cases := []struct {
		name, fund, released, wantErr string
	}{
		{"default: full fund, nothing released", full, "0", ""},
		{"chain without a fund (older genesis)", "", "", ""},
		{"explicit zero", "0", "0", ""},
		{"part released (exported state)", full, "1000000000000000000000000", ""},
		{"all released", full, full, ""},
		{"fund too small", "9999999000000000000000000", "0", "exactly"},
		{"fund too large", "10000000000000000000000001", "0", "exactly"},
		{"negative fund", "-1", "0", "non-negative"},
		{"not a number", "ten million", "0", "non-negative"},
		{"released more than the fund", full, "10000000000000000000000001", "above the fund"},
		{"released without a fund", "0", "1", "above the fund"},
	}
	for _, c := range cases {
		gs := DefaultGenesisState()
		gs.SecurityFund, gs.SecurityFundReleased = c.fund, c.released
		err := gs.Validate()
		switch {
		case c.wantErr == "" && err != nil:
			t.Errorf("%s: unexpected error %v", c.name, err)
		case c.wantErr != "" && (err == nil || !strings.Contains(err.Error(), c.wantErr)):
			t.Errorf("%s: want error containing %q, got %v", c.name, c.wantErr, err)
		}
	}
}

func TestDefaultGenesisHasTheFullFund(t *testing.T) {
	gs := DefaultGenesisState()
	if gs.SecurityFund != "10000000000000000000000000" || gs.SecurityFundReleased != "0" {
		t.Fatalf("default genesis fund = %s / %s", gs.SecurityFund, gs.SecurityFundReleased)
	}
	if err := gs.Validate(); err != nil {
		t.Fatal(err)
	}
}
