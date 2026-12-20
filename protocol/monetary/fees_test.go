package monetary

import (
	"math/big"
	"math/rand"
	"testing"
)

// FEE-01: burn + stakers always equals the fees collected; nothing is
// created or lost by rounding.
func TestSplitFeesConservesValue(t *testing.T) {
	r := rand.New(rand.NewSource(3))
	for i := 0; i < 100_000; i++ {
		fees := new(big.Int).Rand(r, COIN(1_000_000))
		bps := uint32(r.Intn(10_001))
		burn, rest, err := SplitFees(fees, bps)
		if err != nil {
			t.Fatal(err)
		}
		if new(big.Int).Add(burn, rest).Cmp(fees) != 0 {
			t.Fatalf("split of %s at %d bps does not add up", fees, bps)
		}
		if burn.Sign() < 0 || rest.Sign() < 0 {
			t.Fatal("negative part")
		}
	}
}

func TestSplitFeesProtocolShare(t *testing.T) {
	burn, rest, err := SplitFees(COIN(100), FeeBurnBasisPoints)
	if err != nil {
		t.Fatal(err)
	}
	if burn.Cmp(COIN(40)) != 0 || rest.Cmp(COIN(60)) != 0 {
		t.Fatalf("40%% burn of 100 COIN gave burn=%s rest=%s", burn, rest)
	}
	if _, _, err := SplitFees(COIN(1), 10_001); err == nil {
		t.Fatal("burn share above 100% accepted")
	}
	if _, _, err := SplitFees(big.NewInt(-5), 5000); err == nil {
		t.Fatal("negative fees accepted")
	}
}
