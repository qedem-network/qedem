package monetary

import (
	"math/big"
	"math/rand"
	"testing"
	"time"
)

// The published numbers: 10M in total over 10 years, 1.9M in year 1 falling
// by 0.2M a year to 0.1M in year 10, then nothing.
func TestSecurityFundMatchesPublishedNumbers(t *testing.T) {
	p := SecurityFundPolicy()
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
	eq(t, "total", p.TotalIssuanceCap(), SecurityFundTotal())
	eq(t, "total = 10M", SecurityFundTotal(), coins(10_000_000))
	eq(t, "after 1 year", p.CumulativeIssuance(YearLength), coins(1_900_000))
	eq(t, "after half a year", p.CumulativeIssuance(YearLength/2), coins(950_000))
	eq(t, "after 2 years", p.CumulativeIssuance(2*YearLength), coins(3_600_000))
	eq(t, "after 5 years", p.CumulativeIssuance(5*YearLength), coins(7_500_000))
	eq(t, "after 9.5 years", p.CumulativeIssuance(9*YearLength+YearLength/2), coins(9_950_000))
	eq(t, "after 10 years", p.CumulativeIssuance(10*YearLength), coins(10_000_000))
	eq(t, "after 50 years", p.CumulativeIssuance(50*YearLength), coins(10_000_000))
	if p.GenesisSupply.Sign() != 0 {
		t.Fatal("the fund must not count as new genesis money")
	}
	// The fund is part of the 100M genesis supply, not on top of it.
	if SecurityFundTotal().Cmp(DefaultPolicy().GenesisSupply) >= 0 {
		t.Fatal("fund must be smaller than the genesis supply")
	}
}

// Irregular blocks over the whole 10 years release exactly 10M, never more.
func TestSecurityFundIrregularBlocksReleaseExactlyOnce(t *testing.T) {
	p := SecurityFundPolicy()
	r := rand.New(rand.NewSource(7))
	released := new(big.Int)
	now := genesis
	end := genesis.Add(10*YearLength + 30*24*time.Hour)
	for now.Before(end) {
		now = now.Add(time.Duration(r.Int63n(int64(36 * time.Hour))))
		got, err := p.IssueForBlock(genesis, now, released)
		if err != nil {
			t.Fatal(err)
		}
		released.Add(released, got)
		if released.Cmp(SecurityFundTotal()) > 0 {
			t.Fatalf("released %s, above the fund", released)
		}
	}
	eq(t, "released after 10 years", released, SecurityFundTotal())
}

// The fund pays stakers 10M over years 1-10 on top of 1M/year issuance,
// while total supply still grows only by issuance.
func TestSecurityFundDoesNotChangeSupplyRules(t *testing.T) {
	issuance, fund := DefaultPolicy(), SecurityFundPolicy()
	tenYears := 10 * YearLength
	eq(t, "issued in 10 years", issuance.CumulativeIssuance(tenYears), coins(10_000_000))
	eq(t, "released in 10 years", fund.CumulativeIssuance(tenYears), coins(10_000_000))
	// supply = genesis + issued; releasing the fund only moves existing coins.
	if err := issuance.CheckSupply(coins(110_000_000), coins(10_000_000)); err != nil {
		t.Fatal(err)
	}
}

// Each year releases less than the year before, and a bad tranche list is refused.
func TestSecurityFundFallsEveryYear(t *testing.T) {
	p := SecurityFundPolicy()
	prev := p.CumulativeIssuance(YearLength)
	for y := int64(2); y <= SecurityFundYears; y++ {
		cum := p.CumulativeIssuance(time.Duration(y) * YearLength)
		this := new(big.Int).Sub(cum, p.CumulativeIssuance(time.Duration(y-1)*YearLength))
		if this.Cmp(prev) >= 0 {
			t.Fatalf("year %d releases %s, not less than year %d (%s)", y, this, y-1, prev)
		}
		prev = this
	}
	bad := p
	bad.Tranches = bad.Tranches[:9]
	if bad.Validate() == nil {
		t.Fatal("9 tranches for 10 years accepted")
	}
}
