package constitution

import (
	"fmt"
	"math/big"
	"time"
)

// Dials are the only network parameters a passed governance proposal may move, and only in
// the direction that protects users, by a bounded step, inside fixed outer limits:
//
//   - fee floor (feemarket min_gas_price): down only, at most halved per change, never below 0.1 gwei.
//     A payment network must stay cheap if the price of QDM rises.
//   - block gas limit (consensus block.max_gas): up only, at most doubled per change, never above 100M.
//     More room as use grows; never less room for the people already using it.
//   - downtime penalty (slashing slash_fraction_downtime, downtime_jail_duration): softer only.
//
// Every other field of those modules stays exactly as it is. Anything outside these limits
// needs new software that the validators choose to install, as before.
//
// Fail closed: a dial message is allowed only after the chain has installed the handler that
// enforces these bounds (EnforceDial). A binary without it keeps refusing the message.
const (
	FeeFloorMinWei  = "100000000" // 0.1 gwei per gas, in aqdm
	BlockGasCeiling = int64(100_000_000)
	JailMinimum     = time.Minute
)

// ArticleDials names the rule a refused dial change breaks.
const ArticleDials Article = "Article 3 (Openness), dials: the fee floor only goes down, block space only grows, the downtime penalty only softens, each by a bounded step"

var bounded = map[string]string{
	"/cosmos.evm.feemarket.v1.MsgUpdateParams": "fee floor: down only, at most half per change, never below 0.1 gwei",
	"/cosmos.consensus.v1.MsgUpdateParams":     "block gas limit: up only, at most 2x per change, never above 100M",
	"/cosmos.slashing.v1beta1.MsgUpdateParams": "downtime penalty and jail time: softer only",
}

var enforced = map[string]bool{}

// EnforceDial records that the handler which enforces the bounds for typeURL is installed.
// Called once per dial while the app is built, before any block runs.
func EnforceDial(typeURL string) {
	if _, ok := bounded[typeURL]; !ok {
		panic("constitution: " + typeURL + " is not a dial")
	}
	enforced[typeURL] = true
}

// Dials returns the dial message types and what each may do.
func Dials() map[string]string {
	out := make(map[string]string, len(bounded))
	for k, v := range bounded {
		out[k] = v
	}
	return out
}

func dialErr(format string, a ...any) error {
	return fmt.Errorf("constitution forbids this change — %s: %s", ArticleDials, fmt.Sprintf(format, a...))
}

func dec(s string) (*big.Rat, error) {
	r, ok := new(big.Rat).SetString(s)
	if !ok {
		return nil, fmt.Errorf("not a number: %q", s)
	}
	return r, nil
}

// CheckFeeFloor allows the fee floor to stay or go down, to no less than half and no less
// than FeeFloorMinWei. Values are decimal strings in aqdm per gas.
func CheckFeeFloor(oldS, newS string) error {
	o, err := dec(oldS)
	if err != nil {
		return err
	}
	n, err := dec(newS)
	if err != nil {
		return err
	}
	min, _ := dec(FeeFloorMinWei)
	switch {
	case n.Cmp(o) == 0:
		return nil
	case n.Cmp(o) > 0:
		return dialErr("the fee floor can only go down (from %s to %s)", oldS, newS)
	case new(big.Rat).Mul(n, big.NewRat(2, 1)).Cmp(o) < 0:
		return dialErr("the fee floor can at most halve in one change (from %s to %s)", oldS, newS)
	case n.Cmp(min) < 0:
		return dialErr("the fee floor can never go below %s aqdm per gas", FeeFloorMinWei)
	}
	return nil
}

// CheckBlockGas allows the block gas limit to stay or grow, to at most double and at most
// BlockGasCeiling.
func CheckBlockGas(oldV, newV int64) error {
	switch {
	case newV == oldV:
		return nil
	case oldV <= 0 || newV <= 0:
		return dialErr("an unlimited block gas limit is not a dial setting")
	case newV < oldV:
		return dialErr("block space can only grow (from %d to %d)", oldV, newV)
	case newV > 2*oldV:
		return dialErr("block space can at most double in one change (from %d to %d)", oldV, newV)
	case newV > BlockGasCeiling:
		return dialErr("block space can never exceed %d gas", BlockGasCeiling)
	}
	return nil
}

// CheckDowntimeSlash allows the downtime slash fraction to stay or go down (not below 0).
func CheckDowntimeSlash(oldS, newS string) error {
	o, err := dec(oldS)
	if err != nil {
		return err
	}
	n, err := dec(newS)
	if err != nil {
		return err
	}
	if n.Cmp(o) > 0 {
		return dialErr("the downtime penalty can only go down (from %s to %s)", oldS, newS)
	}
	if n.Sign() < 0 {
		return dialErr("the downtime penalty cannot be negative")
	}
	return nil
}

// CheckJailDuration allows the downtime jail time to stay or get shorter, never under JailMinimum.
func CheckJailDuration(oldV, newV time.Duration) error {
	if newV > oldV {
		return dialErr("the downtime jail time can only get shorter (from %s to %s)", oldV, newV)
	}
	if newV != oldV && newV < JailMinimum {
		return dialErr("the downtime jail time can never be under %s", JailMinimum)
	}
	return nil
}

// DialOnly is the error for a dial message that also touches a field that is not a dial.
func DialOnly(module, fields string) error {
	return dialErr("in the %s parameters only %s may change; every other field must stay exactly as it is", module, fields)
}
