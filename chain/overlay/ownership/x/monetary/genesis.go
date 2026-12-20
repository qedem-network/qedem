package monetary

import (
	"encoding/json"
	"fmt"
	"time"

	sdkmath "cosmossdk.io/math"

	sdk "github.com/cosmos/cosmos-sdk/types"

	pm "github.com/cosmos/evm/evmd/ownership/protocol/monetary"
)

// GenesisState is plain JSON (no protobuf needed). Only running totals live
// here; the money rules themselves are compiled into the binary.
type GenesisState struct {
	// StartTime is when issuance began (RFC 3339). Empty = the chain's
	// genesis time.
	StartTime string `json:"start_time"`
	// TotalIssued / TotalBurned are base units (aqdm), as decimal strings.
	TotalIssued string `json:"total_issued"`
	TotalBurned string `json:"total_burned"`
	// EnforceGenesisSupply makes the chain refuse to start unless the total
	// supply at genesis is exactly 100,000,000 COIN and the security fund is
	// set aside in full in this module's account.
	EnforceGenesisSupply bool `json:"enforce_genesis_supply"`
	// SecurityFund is the size of the security fund in base units: exactly
	// 10,000,000 COIN, or empty / "0" on a chain that has no fund. The coins
	// themselves are a genesis balance of this module's account.
	SecurityFund string `json:"security_fund"`
	// SecurityFundReleased is how much of the fund has been paid out so far.
	SecurityFundReleased string `json:"security_fund_released"`
}

// DefaultGenesisState returns a fresh chain's state.
func DefaultGenesisState() GenesisState {
	return GenesisState{StartTime: "", TotalIssued: "0", TotalBurned: "0", EnforceGenesisSupply: true,
		SecurityFund: pm.SecurityFundTotal().String(), SecurityFundReleased: "0"}
}

// Validate checks the JSON is well formed and within the constitution.
func (gs GenesisState) Validate() error {
	if gs.StartTime != "" {
		if _, err := time.Parse(time.RFC3339Nano, gs.StartTime); err != nil {
			return fmt.Errorf("start_time: %w", err)
		}
	}
	issued, ok := sdkmath.NewIntFromString(gs.TotalIssued)
	if !ok || issued.IsNegative() {
		return fmt.Errorf("total_issued must be a non-negative integer")
	}
	burned, ok := sdkmath.NewIntFromString(gs.TotalBurned)
	if !ok || burned.IsNegative() {
		return fmt.Errorf("total_burned must be a non-negative integer")
	}
	if issued.BigInt().Cmp(DefaultPolicyCap()) > 0 {
		return fmt.Errorf("total_issued %s is above the lifetime issuance cap", issued)
	}
	fund, released, err := gs.fund()
	if err != nil {
		return err
	}
	if !fund.IsZero() && fund.BigInt().Cmp(pm.SecurityFundTotal()) != 0 {
		return fmt.Errorf("security_fund must be exactly %s (10,000,000 COIN) or 0, got %s", pm.SecurityFundTotal(), fund)
	}
	if released.GT(fund) {
		return fmt.Errorf("security_fund_released %s is above the fund %s", released, fund)
	}
	return nil
}

// fund parses the security fund fields; empty means zero.
func (gs GenesisState) fund() (fund, released sdkmath.Int, err error) {
	parse := func(name, v string) (sdkmath.Int, error) {
		if v == "" {
			return sdkmath.ZeroInt(), nil
		}
		x, ok := sdkmath.NewIntFromString(v)
		if !ok || x.IsNegative() {
			return sdkmath.Int{}, fmt.Errorf("%s must be a non-negative integer", name)
		}
		return x, nil
	}
	if fund, err = parse("security_fund", gs.SecurityFund); err != nil {
		return
	}
	released, err = parse("security_fund_released", gs.SecurityFundReleased)
	return
}

// InitGenesis loads the state. On a fresh chain it also checks the genesis
// supply against the constitution.
func (k Keeper) InitGenesis(ctx sdk.Context, gs GenesisState) error {
	if err := gs.Validate(); err != nil {
		return err
	}
	start := ctx.BlockTime()
	if gs.StartTime != "" {
		start, _ = time.Parse(time.RFC3339Nano, gs.StartTime)
	}
	if start.IsZero() {
		return fmt.Errorf("issuance start time is zero; set genesis_time or monetary.start_time")
	}
	issued, _ := sdkmath.NewIntFromString(gs.TotalIssued)
	burned, _ := sdkmath.NewIntFromString(gs.TotalBurned)

	fund, released, _ := gs.fund()

	if gs.EnforceGenesisSupply && issued.IsZero() && burned.IsZero() {
		denom, err := k.staking.BondDenom(ctx)
		if err != nil {
			return err
		}
		supply := k.bank.GetSupply(ctx, denom).Amount
		want := sdkmath.NewIntFromBigInt(k.policy.GenesisSupply)
		if !supply.Equal(want) {
			return fmt.Errorf("constitution: genesis supply of %s is %s, must be exactly %s (100,000,000 COIN)",
				denom, supply, want)
		}
		// The security fund must be set aside in full, out of those 100,000,000.
		wantFund := sdkmath.NewIntFromBigInt(pm.SecurityFundTotal())
		if !fund.Equal(wantFund) || !released.IsZero() {
			return fmt.Errorf("constitution: security_fund must be %s (10,000,000 COIN), none released, got %s / %s",
				wantFund, fund, released)
		}
		held := k.bank.GetBalance(ctx, k.ak.GetModuleAddress(ModuleName), denom).Amount
		if !held.Equal(wantFund) {
			return fmt.Errorf("constitution: the %s module account must hold the security fund of %s at genesis, holds %s",
				ModuleName, wantFund, held)
		}
	}
	if err := k.FundTotal.Set(ctx, fund); err != nil {
		return err
	}
	if err := k.FundReleased.Set(ctx, released); err != nil {
		return err
	}

	if err := k.StartTime.Set(ctx, start.UTC().UnixNano()); err != nil {
		return err
	}
	if err := k.TotalIssued.Set(ctx, issued); err != nil {
		return err
	}
	return k.TotalBurned.Set(ctx, burned)
}

// ExportGenesis writes the running totals.
func (k Keeper) ExportGenesis(ctx sdk.Context) (GenesisState, error) {
	start, err := k.StartTime.Get(ctx)
	if err != nil {
		return GenesisState{}, err
	}
	issued, err := k.TotalIssued.Get(ctx)
	if err != nil {
		return GenesisState{}, err
	}
	burned, err := k.TotalBurned.Get(ctx)
	if err != nil {
		return GenesisState{}, err
	}
	fund, released := sdkmath.ZeroInt(), sdkmath.ZeroInt()
	if v, err := k.FundTotal.Get(ctx); err == nil {
		fund = v
	}
	if v, err := k.FundReleased.Get(ctx); err == nil {
		released = v
	}
	return GenesisState{
		StartTime:            time.Unix(0, start).UTC().Format(time.RFC3339Nano),
		TotalIssued:          issued.String(),
		TotalBurned:          burned.String(),
		EnforceGenesisSupply: true,
		SecurityFund:         fund.String(),
		SecurityFundReleased: released.String(),
	}, nil
}

func mustJSON(v any) json.RawMessage {
	bz, err := json.Marshal(v)
	if err != nil {
		panic(err)
	}
	return bz
}
