// Package monetary is the only module allowed to create COIN after genesis.
//
// Every block it:
//  1. burns the protocol share of the fees collected in the previous block;
//  2. tops issuance up to the fixed schedule (1,000,000 COIN/year for 100 years);
//  3. releases the security fund to stakers (1,000,000 COIN/year for 10 years,
//     from the 10,000,000 COIN set aside at genesis in this module's account);
//  4. checks that total supply never exceeds genesis + scheduled issuance.
//
// It has NO transaction messages and NO parameters that can be changed on
// chain. The numbers live in code (ownership/protocol/monetary), so changing
// them means shipping new software that every node operator must choose to run.
package monetary

import (
	"context"
	"errors"
	"fmt"
	"time"

	"cosmossdk.io/collections"
	corestore "cosmossdk.io/core/store"
	sdkmath "cosmossdk.io/math"

	sdk "github.com/cosmos/cosmos-sdk/types"
	authtypes "github.com/cosmos/cosmos-sdk/x/auth/types"

	pm "github.com/cosmos/evm/evmd/ownership/protocol/monetary"
)

const (
	ModuleName = "monetary"
	StoreKey   = ModuleName

	EventTypeBlock     = "monetary_block"
	EventTypeViolation = "constitution_violation"
)

var (
	StartTimeKey    = collections.NewPrefix(0)
	TotalIssuedKey  = collections.NewPrefix(1)
	TotalBurnedKey  = collections.NewPrefix(2)
	FundTotalKey    = collections.NewPrefix(3) // size of the security fund at genesis (0 = chain has no fund)
	FundReleasedKey = collections.NewPrefix(4)
)

// BankKeeper is the subset of x/bank used here.
type BankKeeper interface {
	GetBalance(ctx context.Context, addr sdk.AccAddress, denom string) sdk.Coin
	GetSupply(ctx context.Context, denom string) sdk.Coin
	MintCoins(ctx context.Context, moduleName string, amt sdk.Coins) error
	BurnCoins(ctx context.Context, moduleName string, amt sdk.Coins) error
	SendCoinsFromModuleToModule(ctx context.Context, senderModule, recipientModule string, amt sdk.Coins) error
}

// AccountKeeper is the subset of x/auth used here.
type AccountKeeper interface {
	GetModuleAddress(name string) sdk.AccAddress
}

// StakingKeeper gives the native coin denomination (the staking token is COIN).
type StakingKeeper interface {
	BondDenom(ctx context.Context) (string, error)
}

// Keeper stores the running totals of the money schedule.
type Keeper struct {
	bank    BankKeeper
	ak      AccountKeeper
	staking StakingKeeper
	policy  pm.Policy

	Schema      collections.Schema
	StartTime   collections.Item[int64] // unix nanoseconds, consensus time
	TotalIssued collections.Item[sdkmath.Int]
	TotalBurned collections.Item[sdkmath.Int]
	// Security fund. FundTotal is set once at genesis; a chain started before
	// the fund existed has no value here and releases nothing.
	FundTotal    collections.Item[sdkmath.Int]
	FundReleased collections.Item[sdkmath.Int]
	fundPolicy   pm.Policy
}

// NewKeeper creates the keeper. The monetary module account must be
// registered with Minter and Burner permissions.
func NewKeeper(storeService corestore.KVStoreService, ak AccountKeeper, bk BankKeeper, sk StakingKeeper) Keeper {
	if addr := ak.GetModuleAddress(ModuleName); addr == nil {
		panic(fmt.Sprintf("the x/%s module account has not been set", ModuleName))
	}
	policy := pm.DefaultPolicy()
	if err := policy.Validate(); err != nil {
		panic(err)
	}
	sb := collections.NewSchemaBuilder(storeService)
	k := Keeper{
		bank:         bk,
		ak:           ak,
		staking:      sk,
		policy:       policy,
		StartTime:    collections.NewItem(sb, StartTimeKey, "start_time", collections.Int64Value),
		TotalIssued:  collections.NewItem(sb, TotalIssuedKey, "total_issued", sdk.IntValue),
		TotalBurned:  collections.NewItem(sb, TotalBurnedKey, "total_burned", sdk.IntValue),
		FundTotal:    collections.NewItem(sb, FundTotalKey, "security_fund_total", sdk.IntValue),
		FundReleased: collections.NewItem(sb, FundReleasedKey, "security_fund_released", sdk.IntValue),
		fundPolicy:   pm.SecurityFundPolicy(),
	}
	if err := k.fundPolicy.Validate(); err != nil {
		panic(err)
	}
	schema, err := sb.Build()
	if err != nil {
		panic(err)
	}
	k.Schema = schema
	return k
}

// Policy returns the money policy compiled into this binary.
func (k Keeper) Policy() pm.Policy { return k.policy }

// BeginBlocker runs the money rules for one block. It must run BEFORE the
// distribution module, which hands the fee collector's balance to stakers.
func (k Keeper) BeginBlocker(ctx context.Context) error {
	sdkCtx := sdk.UnwrapSDKContext(ctx)

	denom, err := k.staking.BondDenom(ctx)
	if err != nil {
		return err
	}
	startNanos, err := k.StartTime.Get(ctx)
	if err != nil {
		return err
	}
	issued, err := k.TotalIssued.Get(ctx)
	if err != nil {
		return err
	}
	burned, err := k.TotalBurned.Get(ctx)
	if err != nil {
		return err
	}

	// 1. Burn the protocol share of last block's fees.
	feeAddr := k.ak.GetModuleAddress(authtypes.FeeCollectorName)
	fees := k.bank.GetBalance(ctx, feeAddr, denom)
	burnBig, _, err := pm.SplitFees(fees.Amount.BigInt(), pm.FeeBurnBasisPoints)
	if err != nil {
		return err
	}
	burnNow := sdkmath.NewIntFromBigInt(burnBig)
	if burnNow.IsPositive() {
		c := sdk.NewCoins(sdk.NewCoin(denom, burnNow))
		if err := k.bank.SendCoinsFromModuleToModule(ctx, authtypes.FeeCollectorName, ModuleName, c); err != nil {
			return err
		}
		if err := k.bank.BurnCoins(ctx, ModuleName, c); err != nil {
			return err
		}
		burned = burned.Add(burnNow)
		if err := k.TotalBurned.Set(ctx, burned); err != nil {
			return err
		}
	}

	// 2. Top issuance up to the schedule. Goes to the fee collector, from where
	// x/distribution pays validators and delegators (minus the community tax).
	start := time.Unix(0, startNanos).UTC()
	issueBig, err := k.policy.IssueForBlock(start, sdkCtx.BlockTime(), issued.BigInt())
	if err != nil {
		// The stored counter contradicts the constitution: stop rather than
		// continue with corrupted money state.
		return err
	}
	issueNow := sdkmath.NewIntFromBigInt(issueBig)
	if issueNow.IsPositive() {
		c := sdk.NewCoins(sdk.NewCoin(denom, issueNow))
		if err := k.bank.MintCoins(ctx, ModuleName, c); err != nil {
			return err
		}
		if err := k.bank.SendCoinsFromModuleToModule(ctx, ModuleName, authtypes.FeeCollectorName, c); err != nil {
			return err
		}
		issued = issued.Add(issueNow)
		if err := k.TotalIssued.Set(ctx, issued); err != nil {
			return err
		}
	}

	// 3. Release the security fund to stakers, by the same clock as issuance.
	// The coins already exist (they are part of the genesis supply), so this
	// moves money and never creates it.
	fundTotal, fundReleased, fundNow, err := k.releaseFund(ctx, denom, start)
	if err != nil {
		return err
	}

	// 4. Supply invariant. Reported loudly; does not halt the chain while the
	// network is in test (see docs/CONSTITUTION.md, "strict mode").
	supply := k.bank.GetSupply(ctx, denom).Amount
	if err := k.policy.CheckSupply(supply.BigInt(), issued.BigInt()); err != nil {
		sdkCtx.Logger().Error("CONSTITUTION VIOLATION", "module", ModuleName, "err", err.Error())
		sdkCtx.EventManager().EmitEvent(sdk.NewEvent(EventTypeViolation,
			sdk.NewAttribute("rule", "supply_above_schedule"),
			sdk.NewAttribute("detail", err.Error()),
		))
	}

	sdkCtx.EventManager().EmitEvent(sdk.NewEvent(EventTypeBlock,
		sdk.NewAttribute("denom", denom),
		sdk.NewAttribute("issued_now", issueNow.String()),
		sdk.NewAttribute("burned_now", burnNow.String()),
		sdk.NewAttribute("total_issued", issued.String()),
		sdk.NewAttribute("total_burned", burned.String()),
		sdk.NewAttribute("supply", supply.String()),
		sdk.NewAttribute("start_time", start.Format(time.RFC3339Nano)),
		sdk.NewAttribute("fund_released_now", fundNow.String()),
		sdk.NewAttribute("fund_total_released", fundReleased.String()),
		sdk.NewAttribute("fund_remaining", fundTotal.Sub(fundReleased).String()),
	))
	return nil
}

// releaseFund sends this block's share of the security fund from the module
// account to the fee collector, where x/distribution pays it to stakers.
// The module account holds exactly the unreleased fund at this point: step 1
// burned everything it received and step 2 sent out everything it minted.
func (k Keeper) releaseFund(ctx context.Context, denom string, start time.Time) (total, released, now sdkmath.Int, err error) {
	sdkCtx := sdk.UnwrapSDKContext(ctx)
	zero := sdkmath.ZeroInt()
	total, err = k.FundTotal.Get(ctx)
	if errors.Is(err, collections.ErrNotFound) {
		return zero, zero, zero, nil // chain started without a fund
	}
	if err != nil {
		return zero, zero, zero, err
	}
	released, err = k.FundReleased.Get(ctx)
	if err != nil {
		return zero, zero, zero, err
	}
	if total.IsZero() {
		return total, released, zero, nil
	}
	nowBig, err := k.fundPolicy.IssueForBlock(start, sdkCtx.BlockTime(), released.BigInt())
	if err != nil {
		return zero, zero, zero, err
	}
	now = sdkmath.NewIntFromBigInt(nowBig)

	// The account must still hold everything not yet released. If it does
	// not, say so loudly and release nothing rather than pay out what is not there.
	balance := k.bank.GetBalance(ctx, k.ak.GetModuleAddress(ModuleName), denom).Amount
	if balance.LT(total.Sub(released)) {
		sdkCtx.Logger().Error("CONSTITUTION VIOLATION", "module", ModuleName, "rule", "security_fund_short",
			"balance", balance.String(), "expected", total.Sub(released).String())
		sdkCtx.EventManager().EmitEvent(sdk.NewEvent(EventTypeViolation,
			sdk.NewAttribute("rule", "security_fund_short"),
			sdk.NewAttribute("detail", fmt.Sprintf("fund account holds %s, expected %s", balance, total.Sub(released))),
		))
		return total, released, zero, nil
	}
	if !now.IsPositive() {
		return total, released, zero, nil
	}
	c := sdk.NewCoins(sdk.NewCoin(denom, now))
	if err := k.bank.SendCoinsFromModuleToModule(ctx, ModuleName, authtypes.FeeCollectorName, c); err != nil {
		return zero, zero, zero, err
	}
	released = released.Add(now)
	if err := k.FundReleased.Set(ctx, released); err != nil {
		return zero, zero, zero, err
	}
	return total, released, now, nil
}
