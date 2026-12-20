package constitution

import (
	"errors"
	"testing"
	"time"
)

const gwei10 = "10000000000.000000000000000000" // today's fee floor, as the chain prints it

func withEnforced(t *testing.T, urls ...string) {
	saved := enforced
	enforced = map[string]bool{}
	for _, u := range urls {
		EnforceDial(u)
	}
	t.Cleanup(func() { enforced = saved })
}

func TestDialsFailClosedWithoutTheirHandler(t *testing.T) {
	withEnforced(t)
	for url := range Dials() {
		var v *Violation
		if err := Check(url); !errors.As(err, &v) || v.Article != ArticleDials {
			t.Errorf("%s must stay blocked until its bounds are enforced, got %v", url, err)
		}
	}
}

func TestDialsPassTheGuardOnceEnforced(t *testing.T) {
	withEnforced(t, "/cosmos.evm.feemarket.v1.MsgUpdateParams", "/cosmos.consensus.v1.MsgUpdateParams",
		"/cosmos.slashing.v1beta1.MsgUpdateParams")
	for url := range Dials() {
		if err := Check(url); err != nil {
			t.Errorf("%s blocked although enforced: %v", url, err)
		}
	}
	if Check("/cosmos.mint.v1beta1.MsgUpdateParams") == nil || Check("/cosmos.gov.v1.MsgUpdateParams") == nil {
		t.Fatal("money and governance rules must stay locked")
	}
}

func TestEnforceDialRejectsNonDials(t *testing.T) {
	defer func() {
		if recover() == nil {
			t.Fatal("EnforceDial on a locked module must panic")
		}
	}()
	EnforceDial("/cosmos.mint.v1beta1.MsgUpdateParams")
}

func TestFeeFloor(t *testing.T) {
	cases := []struct {
		to string
		ok bool
		id string
	}{
		{gwei10, true, "DIAL-01 no change"},
		{"6000000000", true, "DIAL-02 down to 6 gwei"},
		{"5000000000", true, "DIAL-03 exactly half"},
		{"4000000000", false, "DIAL-04 more than half in one step"},
		{"11000000000", false, "DIAL-05 up"},
	}
	for _, c := range cases {
		if err := CheckFeeFloor(gwei10, c.to); (err == nil) != c.ok {
			t.Errorf("%s: got %v", c.id, err)
		}
	}
	if CheckFeeFloor("150000000", "90000000") == nil {
		t.Error("DIAL-06 below 0.1 gwei must be refused")
	}
	if CheckFeeFloor(gwei10, "abc") == nil {
		t.Error("DIAL-07 garbage must be refused")
	}
}

func TestBlockGas(t *testing.T) {
	cases := []struct {
		from, to int64
		ok       bool
		id       string
	}{
		{25_000_000, 25_000_000, true, "DIAL-11 no change"},
		{25_000_000, 50_000_000, true, "DIAL-12 double"},
		{25_000_000, 60_000_000, false, "DIAL-13 more than double"},
		{25_000_000, 20_000_000, false, "DIAL-14 shrink"},
		{60_000_000, 120_000_000, false, "DIAL-15 above the 100M ceiling"},
		{25_000_000, 0, false, "DIAL-16 zero would stop the chain"},
		{25_000_000, -1, false, "DIAL-17 unlimited"},
	}
	for _, c := range cases {
		if err := CheckBlockGas(c.from, c.to); (err == nil) != c.ok {
			t.Errorf("%s: got %v", c.id, err)
		}
	}
}

func TestDowntimePenalty(t *testing.T) {
	if err := CheckDowntimeSlash("0.000100000000000000", "0"); err != nil {
		t.Errorf("DIAL-21 softer must pass: %v", err)
	}
	if CheckDowntimeSlash("0.000100000000000000", "0.010000000000000000") == nil {
		t.Error("DIAL-22 harsher must be refused")
	}
	if err := CheckJailDuration(10*time.Minute, 5*time.Minute); err != nil {
		t.Errorf("DIAL-23 shorter jail must pass: %v", err)
	}
	if CheckJailDuration(10*time.Minute, 10*time.Minute+time.Millisecond) == nil || CheckJailDuration(10*time.Minute, 30*time.Second) == nil {
		t.Error("DIAL-24 longer jail, or under a minute, must be refused")
	}
}
