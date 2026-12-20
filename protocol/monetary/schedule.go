// Package monetary holds the money rules of Ownership Network.
//
// It is plain Go (standard library only) so that anyone can read it, test it
// and re-implement it in another language to check the chain independently.
//
// Rules (Constitution, Article 2 — "Sound money"):
//
//   - Genesis supply: exactly 100,000,000 COIN.
//   - New issuance: a FIXED NUMBER of coins per year (1,000,000 COIN), not a
//     percentage, so the inflation rate falls every year: 1.0% of supply in
//     year 1, 0.67% in year 50, 0.5% in year 100 (lower still after burns).
//   - Issuance lasts 100 years and then stops forever.
//     Hard ceiling: 100,000,000 + 100,000,000 = 200,000,000 COIN, minus burns.
//   - Issuance is computed from consensus block time, continuously
//     (to the nanosecond), so irregular block times never change the total.
//   - Nothing outside this schedule may create COIN.
package monetary

import (
	"errors"
	"fmt"
	"math/big"
	"time"
)

// Decimals is the number of decimal places of COIN. 1 COIN = 10^18 base units
// (the base unit is "aqdm", like wei for ETH).
const Decimals = 18

// Fixed protocol constants. Changing any of these is a change to the
// constitution and requires a new software release that every node operator
// must choose to run.
const (
	GenesisSupplyCOIN  = 100_000_000
	AnnualIssuanceCOIN = 1_000_000
	IssuanceYears      = 100

	// YearLength is a Julian year (365.25 days), the standard astronomical year.
	YearLength = time.Duration(31_557_600) * time.Second

	// FeeBurnBasisPoints is the share of every transaction fee that is
	// destroyed (4000 = 40%, decided 8 December 2026). The rest goes to the
	// distribution module: stakers, minus the community tax set in genesis.
	FeeBurnBasisPoints = 4000
)

var (
	// ErrInvariant means the chain state contradicts the money rules.
	ErrInvariant = errors.New("monetary invariant violated")
)

// OneCOIN returns 10^18 base units.
func OneCOIN() *big.Int {
	return new(big.Int).Exp(big.NewInt(10), big.NewInt(Decimals), nil)
}

// COIN converts whole coins to base units.
func COIN(n int64) *big.Int {
	return new(big.Int).Mul(big.NewInt(n), OneCOIN())
}

// Policy describes an issuance schedule. Production uses DefaultPolicy();
// the struct exists so tests can check the arithmetic with other numbers.
type Policy struct {
	GenesisSupply  *big.Int      // base units
	AnnualIssuance *big.Int      // base units per year
	Years          int64         // number of years of issuance
	YearLength     time.Duration // length of one year

	// Tranches, if set, replaces AnnualIssuance with a different amount for
	// each year (len(Tranches) == Years). Within a year the amount is spread
	// linearly, exactly like AnnualIssuance. Used by the security fund.
	Tranches []*big.Int
}

// DefaultPolicy returns the constitutional schedule of Ownership Network.
func DefaultPolicy() Policy {
	return Policy{
		GenesisSupply:  COIN(GenesisSupplyCOIN),
		AnnualIssuance: COIN(AnnualIssuanceCOIN),
		Years:          IssuanceYears,
		YearLength:     YearLength,
	}
}

// Validate checks that a policy is well formed.
func (p Policy) Validate() error {
	switch {
	case p.GenesisSupply == nil || p.GenesisSupply.Sign() < 0:
		return fmt.Errorf("genesis supply must be >= 0")
	case p.AnnualIssuance == nil || p.AnnualIssuance.Sign() < 0:
		return fmt.Errorf("annual issuance must be >= 0")
	case p.Years <= 0:
		return fmt.Errorf("issuance years must be > 0")
	case p.YearLength <= 0:
		return fmt.Errorf("year length must be > 0")
	}
	if p.Tranches != nil {
		if int64(len(p.Tranches)) != p.Years {
			return fmt.Errorf("%d tranches for %d years", len(p.Tranches), p.Years)
		}
		for i, t := range p.Tranches {
			if t == nil || t.Sign() < 0 {
				return fmt.Errorf("tranche %d must be >= 0", i)
			}
		}
	}
	// The whole issuance period must fit in a time.Duration (about 292 years).
	if p.Years > int64((1<<63-1)/int64(p.YearLength)) {
		return fmt.Errorf("issuance period does not fit in time.Duration")
	}
	return nil
}

// IssuancePeriod is the total length of the issuance phase.
func (p Policy) IssuancePeriod() time.Duration {
	return time.Duration(p.Years) * p.YearLength
}

// TotalIssuanceCap is the most COIN that issuance can ever create.
func (p Policy) TotalIssuanceCap() *big.Int {
	if p.Tranches != nil {
		sum := new(big.Int)
		for _, t := range p.Tranches {
			sum.Add(sum, t)
		}
		return sum
	}
	return new(big.Int).Mul(p.AnnualIssuance, big.NewInt(p.Years))
}

// MaxSupply is the highest total supply that can ever exist
// (genesis + every coin issuance will ever create). Burns only lower it.
func (p Policy) MaxSupply() *big.Int {
	return new(big.Int).Add(p.GenesisSupply, p.TotalIssuanceCap())
}

// CumulativeIssuance returns how many base units the schedule allows to have
// been issued in total after `elapsed` time since issuance started.
//
//	issued(t) = AnnualIssuance * t / YearLength      for 0 <= t < period
//	issued(t) = AnnualIssuance * Years               for t >= period
//
// With Tranches, after y whole years and r more time:
//
//	issued(t) = Tranches[0] + ... + Tranches[y-1] + Tranches[y] * r / YearLength
//
// The division rounds down, so the function never runs ahead of the
// schedule, and it never decreases as t grows.
func (p Policy) CumulativeIssuance(elapsed time.Duration) *big.Int {
	if elapsed <= 0 {
		return new(big.Int)
	}
	if elapsed >= p.IssuancePeriod() {
		return p.TotalIssuanceCap()
	}
	if p.Tranches != nil {
		years, rest := int64(elapsed/p.YearLength), int64(elapsed%p.YearLength)
		sum := new(big.Int)
		for _, t := range p.Tranches[:years] {
			sum.Add(sum, t)
		}
		part := new(big.Int).Mul(p.Tranches[years], big.NewInt(rest))
		return sum.Add(sum, part.Quo(part, big.NewInt(int64(p.YearLength))))
	}
	num := new(big.Int).Mul(p.AnnualIssuance, big.NewInt(int64(elapsed)))
	return num.Quo(num, big.NewInt(int64(p.YearLength)))
}

// IssueForBlock returns how many base units to create in a block with
// time `blockTime`, given the issuance start time and the amount already
// issued. Because it tops up to the schedule instead of adding a fixed
// amount per block, the running total always equals the schedule exactly,
// however irregular block times are.
func (p Policy) IssueForBlock(start, blockTime time.Time, alreadyIssued *big.Int) (*big.Int, error) {
	if alreadyIssued == nil || alreadyIssued.Sign() < 0 {
		return nil, fmt.Errorf("%w: issued amount is negative or missing", ErrInvariant)
	}
	if alreadyIssued.Cmp(p.TotalIssuanceCap()) > 0 {
		return nil, fmt.Errorf("%w: issued %s exceeds lifetime cap %s",
			ErrInvariant, alreadyIssued, p.TotalIssuanceCap())
	}
	target := p.CumulativeIssuance(blockTime.Sub(start))
	if target.Cmp(alreadyIssued) <= 0 {
		// Consensus time never runs backwards; if it ever did, issue nothing.
		return new(big.Int), nil
	}
	return target.Sub(target, alreadyIssued), nil
}

// CheckSupply verifies the core money invariant: the total supply of COIN can
// never be above genesis supply plus what the schedule has issued so far.
// (Burns, slashing and burned deposits only lower the supply.)
func (p Policy) CheckSupply(totalSupply, issuedSoFar *big.Int) error {
	limit := new(big.Int).Add(p.GenesisSupply, issuedSoFar)
	if totalSupply.Cmp(limit) > 0 {
		return fmt.Errorf("%w: supply %s is above genesis+issued %s", ErrInvariant, totalSupply, limit)
	}
	return nil
}

// InflationRate returns the yearly issuance divided by a given supply, as a
// float, for display only (never used in consensus).
func (p Policy) InflationRate(supply *big.Int) float64 {
	if supply.Sign() == 0 {
		return 0
	}
	r, _ := new(big.Rat).SetFrac(p.AnnualIssuance, supply).Float64()
	return r
}
