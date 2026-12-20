package monetary

import (
	"fmt"
	"math/big"
)

// SplitFees divides collected fees into the part that is burned and the part
// that goes to stakers. Rounding favours the stakers by at most one base unit.
func SplitFees(fees *big.Int, burnBasisPoints uint32) (burn, toStakers *big.Int, err error) {
	if fees == nil || fees.Sign() < 0 {
		return nil, nil, fmt.Errorf("fees must be >= 0")
	}
	if burnBasisPoints > 10_000 {
		return nil, nil, fmt.Errorf("burn share %d bps is above 100%%", burnBasisPoints)
	}
	burn = new(big.Int).Mul(fees, big.NewInt(int64(burnBasisPoints)))
	burn.Quo(burn, big.NewInt(10_000))
	toStakers = new(big.Int).Sub(fees, burn)
	return burn, toStakers, nil
}
