package monetary

import (
	"math/big"
	"math/rand"
	"testing"
	"time"
)

var genesis = time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC)

func coins(n int64) *big.Int { return COIN(n) }

func eq(t *testing.T, name string, got, want *big.Int) {
	t.Helper()
	if got.Cmp(want) != 0 {
		t.Fatalf("%s: got %s want %s", name, got, want)
	}
}

// MON-01: the published numbers are exactly what the code does.
func TestScheduleMatchesPublishedNumbers(t *testing.T) {
	p := DefaultPolicy()
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
	eq(t, "genesis supply", p.GenesisSupply, coins(100_000_000))
	eq(t, "lifetime issuance cap", p.TotalIssuanceCap(), coins(100_000_000))
	eq(t, "max supply ever", p.MaxSupply(), coins(200_000_000))

	cases := []struct {
		after time.Duration
		want  *big.Int
	}{
		{0, coins(0)},
		{-time.Hour, coins(0)},
		{YearLength, coins(1_000_000)},
		{YearLength / 2, coins(500_000)},
		{10 * YearLength, coins(10_000_000)},
		{50 * YearLength, coins(50_000_000)},
		{100 * YearLength, coins(100_000_000)},
		{150 * YearLength, coins(100_000_000)}, // issuance stops after 100 years
	}
	for _, c := range cases {
		eq(t, c.after.String(), p.CumulativeIssuance(c.after), c.want)
	}
}

// MON-02: the cumulative schedule never decreases.
func TestScheduleIsMonotonic(t *testing.T) {
	p := DefaultPolicy()
	r := rand.New(rand.NewSource(1))
	prev := new(big.Int)
	var t0 time.Duration
	for i := 0; i < 200_000; i++ {
		t0 += time.Duration(r.Int63n(int64(30 * 24 * time.Hour / 1000)))
		cur := p.CumulativeIssuance(t0)
		if cur.Cmp(prev) < 0 {
			t.Fatalf("schedule decreased at %v", t0)
		}
		prev = cur
	}
}

// MON-03: realistic 1-second blocks with jitter for one full day. Whatever the
// block times, the running total equals the schedule exactly.
func TestIrregularBlocksSumToScheduleExactly(t *testing.T) {
	p := DefaultPolicy()
	r := rand.New(rand.NewSource(42))
	issued := new(big.Int)
	now := genesis
	end := genesis.Add(24 * time.Hour)
	blocks := 0
	for now.Before(end) {
		// 0.4s .. 3s, plus a rare 10-minute halt
		step := 400*time.Millisecond + time.Duration(r.Int63n(int64(2600*time.Millisecond)))
		if r.Intn(5000) == 0 {
			step = 10 * time.Minute
		}
		now = now.Add(step)
		amt, err := p.IssueForBlock(genesis, now, issued)
		if err != nil {
			t.Fatal(err)
		}
		if amt.Sign() < 0 {
			t.Fatal("negative issuance")
		}
		issued.Add(issued, amt)
		blocks++
	}
	eq(t, "running total", issued, p.CumulativeIssuance(now.Sub(genesis)))
	t.Logf("%d blocks in one day, issued %s base units", blocks, issued)
}

// MON-04: the whole 100-year life of the chain (with big gaps between
// blocks) issues exactly 100,000,000 COIN and not one base unit more —
// including after issuance has ended.
func TestLifetimeIssuanceHitsCapExactlyAndStops(t *testing.T) {
	p := DefaultPolicy()
	r := rand.New(rand.NewSource(7))
	issued := new(big.Int)
	now := genesis
	end := genesis.Add(130 * YearLength)
	for now.Before(end) {
		now = now.Add(time.Duration(r.Int63n(int64(20*24*time.Hour))) + time.Second)
		amt, err := p.IssueForBlock(genesis, now, issued)
		if err != nil {
			t.Fatal(err)
		}
		issued.Add(issued, amt)
		if issued.Cmp(p.TotalIssuanceCap()) > 0 {
			t.Fatalf("issued %s above cap", issued)
		}
	}
	eq(t, "issued after 130 years", issued, coins(100_000_000))

	// One more block, far in the future: nothing more is created.
	amt, err := p.IssueForBlock(genesis, now.Add(50*YearLength), issued)
	if err != nil {
		t.Fatal(err)
	}
	eq(t, "issuance after the end", amt, coins(0))
}

// MON-05: time going backwards (impossible under BFT time) issues nothing.
func TestClockGoingBackwardsIssuesNothing(t *testing.T) {
	p := DefaultPolicy()
	issued := p.CumulativeIssuance(YearLength)
	amt, err := p.IssueForBlock(genesis, genesis.Add(YearLength/2), issued)
	if err != nil {
		t.Fatal(err)
	}
	eq(t, "backwards", amt, coins(0))
}

// MON-06: a state that claims more was issued than the lifetime cap is
// rejected, so a corrupted counter cannot be used to hide extra coins.
func TestCorruptedCounterIsRejected(t *testing.T) {
	p := DefaultPolicy()
	tooMuch := new(big.Int).Add(p.TotalIssuanceCap(), big.NewInt(1))
	if _, err := p.IssueForBlock(genesis, genesis.Add(YearLength), tooMuch); err == nil {
		t.Fatal("expected invariant error")
	}
	if _, err := p.IssueForBlock(genesis, genesis.Add(YearLength), big.NewInt(-1)); err == nil {
		t.Fatal("expected invariant error for negative counter")
	}
}

// MON-07: supply above genesis+issued is detected; anything at or below passes.
func TestSupplyInvariant(t *testing.T) {
	p := DefaultPolicy()
	issued := coins(1_000_000)
	limit := new(big.Int).Add(p.GenesisSupply, issued)
	if err := p.CheckSupply(limit, issued); err != nil {
		t.Fatalf("exact supply rejected: %v", err)
	}
	afterBurn := new(big.Int).Sub(limit, coins(1000))
	if err := p.CheckSupply(afterBurn, issued); err != nil {
		t.Fatalf("burned supply rejected: %v", err)
	}
	oneTooMany := new(big.Int).Add(limit, big.NewInt(1))
	if err := p.CheckSupply(oneTooMany, issued); err == nil {
		t.Fatal("one extra base unit was not detected")
	}
}

// The inflation rate falls every year because issuance is a fixed amount.
func TestInflationRateFalls(t *testing.T) {
	p := DefaultPolicy()
	prev := 1.0
	for year := int64(0); year <= 100; year += 10 {
		supply := new(big.Int).Add(p.GenesisSupply, p.CumulativeIssuance(time.Duration(year)*YearLength))
		r := p.InflationRate(supply)
		if r >= prev {
			t.Fatalf("rate did not fall at year %d", year)
		}
		prev = r
	}
	if got := p.InflationRate(p.GenesisSupply); got != 0.01 {
		t.Fatalf("year-0 rate %v, want 0.01", got)
	}
}

func TestPolicyValidation(t *testing.T) {
	bad := []Policy{
		{GenesisSupply: big.NewInt(-1), AnnualIssuance: big.NewInt(1), Years: 1, YearLength: time.Second},
		{GenesisSupply: big.NewInt(1), AnnualIssuance: big.NewInt(1), Years: 0, YearLength: time.Second},
		{GenesisSupply: big.NewInt(1), AnnualIssuance: big.NewInt(1), Years: 1000, YearLength: YearLength},
		{GenesisSupply: big.NewInt(1), AnnualIssuance: nil, Years: 1, YearLength: time.Second},
	}
	for i, p := range bad {
		if p.Validate() == nil {
			t.Fatalf("bad policy %d accepted", i)
		}
	}
}
