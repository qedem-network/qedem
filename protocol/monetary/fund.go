package monetary

import "math/big"

// Security fund (decided 7 December 2026, docs/TOKENOMICS.md chapter 3).
//
// 10,000,000 COIN of the 100,000,000 genesis supply are set aside at genesis
// in the account of the monetary module, which has no private key. The code
// releases them to stakers on a fixed, falling schedule over 10 years
// (decided 8 December 2026): 1.9M COIN in year 1, then 0.2M less each year,
// down to 0.1M in year 10. More reward early, when the network most needs
// validators. It goes through the fee collector (the same path as issuance). Releasing
// never creates coins: the money already exists, so the genesis supply, the
// issuance schedule and the supply invariant are all unchanged.
//
// Nothing else can move the fund: the module has no messages, and the bank
// module refuses transfers out of module accounts except by module code.
const (
	SecurityFundCOIN  = 10_000_000
	SecurityFundYears = 10
)

// SecurityFundTranchesCOIN is the release for each year, in COIN. It sums to
// SecurityFundCOIN exactly (checked by Validate in the tests and at startup).
var SecurityFundTranchesCOIN = [SecurityFundYears]int64{
	1_900_000, 1_700_000, 1_500_000, 1_300_000, 1_100_000,
	900_000, 700_000, 500_000, 300_000, 100_000,
}

// SecurityFundPolicy returns the release schedule of the security fund. It
// reuses the issuance arithmetic with one amount per year (Tranches), spread
// linearly inside each year, capped at 10,000,000 COIN after 10 years,
// rounded down, never decreasing. GenesisSupply is zero because the fund is
// not new money. AnnualIssuance is the 10-year average, for display only.
func SecurityFundPolicy() Policy {
	tr := make([]*big.Int, SecurityFundYears)
	for i, c := range SecurityFundTranchesCOIN {
		tr[i] = COIN(c)
	}
	return Policy{
		GenesisSupply:  new(big.Int),
		AnnualIssuance: COIN(SecurityFundCOIN / SecurityFundYears),
		Years:          SecurityFundYears,
		YearLength:     YearLength,
		Tranches:       tr,
	}
}

// SecurityFundTotal is the size of the fund in base units.
func SecurityFundTotal() *big.Int { return COIN(SecurityFundCOIN) }
