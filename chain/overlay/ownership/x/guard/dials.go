package guard

// Dials: the three parameter sets a passed governance proposal may change, each only in the
// direction that protects users and by a bounded step (protocol/constitution/dials.go).
//
// The guard in guard.go sees only a message's type, not its content. So for these three
// modules the app installs the module wrapped below: its UpdateParams handler compares the
// proposed parameters with the current ones before the module's own handler runs. Only once a
// wrapper is installed does constitution.Check let that message type through at all.

import (
	"context"
	"slices"

	"google.golang.org/grpc"

	sdk "github.com/cosmos/cosmos-sdk/types"
	"github.com/cosmos/cosmos-sdk/types/module"
	"github.com/cosmos/cosmos-sdk/x/consensus"
	consensuskeeper "github.com/cosmos/cosmos-sdk/x/consensus/keeper"
	consensustypes "github.com/cosmos/cosmos-sdk/x/consensus/types"
	"github.com/cosmos/cosmos-sdk/x/slashing"
	slashingkeeper "github.com/cosmos/cosmos-sdk/x/slashing/keeper"
	slashingtypes "github.com/cosmos/cosmos-sdk/x/slashing/types"

	"github.com/cosmos/evm/evmd/ownership/protocol/constitution"
	"github.com/cosmos/evm/x/feemarket"
	feemarketkeeper "github.com/cosmos/evm/x/feemarket/keeper"
	feemarkettypes "github.com/cosmos/evm/x/feemarket/types"
)

const (
	feemarketParams = "/cosmos.evm.feemarket.v1.MsgUpdateParams"
	consensusParams = "/cosmos.consensus.v1.MsgUpdateParams"
	slashingParams  = "/cosmos.slashing.v1beta1.MsgUpdateParams"
)

// ---- fee market: the fee floor only goes down ----

// FeemarketModule is the fee market module with its UpdateParams held to the dial bounds.
type FeemarketModule struct {
	feemarket.AppModule
	k feemarketkeeper.Keeper
}

// Feemarket wraps the fee market module. Call it where the app builds its module manager.
func Feemarket(m feemarket.AppModule, k feemarketkeeper.Keeper) FeemarketModule {
	constitution.EnforceDial(feemarketParams)
	return FeemarketModule{AppModule: m, k: k}
}

// RegisterServices registers the upstream query service and the bounded message service.
func (m FeemarketModule) RegisterServices(cfg module.Configurator) {
	feemarkettypes.RegisterQueryServer(cfg.QueryServer(), m.k)
	feemarkettypes.RegisterMsgServer(cfg.MsgServer(), feemarketDials{MsgServer: &m.k, k: m.k})
}

type feemarketDials struct {
	feemarkettypes.MsgServer
	k feemarketkeeper.Keeper
}

func (s feemarketDials) UpdateParams(goCtx context.Context, req *feemarkettypes.MsgUpdateParams) (*feemarkettypes.MsgUpdateParamsResponse, error) {
	cur := s.k.GetParams(sdk.UnwrapSDKContext(goCtx))
	next := req.Params
	if next.NoBaseFee != cur.NoBaseFee || next.BaseFeeChangeDenominator != cur.BaseFeeChangeDenominator ||
		next.ElasticityMultiplier != cur.ElasticityMultiplier || next.EnableHeight != cur.EnableHeight ||
		next.MinGasMultiplier.IsNil() || !next.MinGasMultiplier.Equal(cur.MinGasMultiplier) || next.MinGasPrice.IsNil() {
		return nil, constitution.DialOnly("fee market", "min_gas_price")
	}
	if err := constitution.CheckFeeFloor(cur.MinGasPrice.String(), next.MinGasPrice.String()); err != nil {
		return nil, err
	}
	// The base fee is not voted on: it keeps its current value and then moves block by block
	// as it always does, never below the (new) floor.
	fixed := *req
	fixed.Params.BaseFee = cur.BaseFee
	return s.MsgServer.UpdateParams(goCtx, &fixed)
}

// ---- consensus: block space only grows ----

// ConsensusModule is the consensus-params module with its UpdateParams held to the dial bounds.
type ConsensusModule struct {
	consensus.AppModule
	k consensuskeeper.Keeper
}

// Consensus wraps the consensus-params module.
func Consensus(m consensus.AppModule, k consensuskeeper.Keeper) ConsensusModule {
	constitution.EnforceDial(consensusParams)
	return ConsensusModule{AppModule: m, k: k}
}

// RegisterServices registers the upstream query service and the bounded message service.
func (m ConsensusModule) RegisterServices(registrar grpc.ServiceRegistrar) error {
	consensustypes.RegisterMsgServer(registrar, consensusDials{MsgServer: m.k, k: m.k})
	consensustypes.RegisterQueryServer(registrar, m.k)
	return nil
}

type consensusDials struct {
	consensustypes.MsgServer
	k consensuskeeper.Keeper
}

func (s consensusDials) UpdateParams(ctx context.Context, msg *consensustypes.MsgUpdateParams) (*consensustypes.MsgUpdateParamsResponse, error) {
	cur, err := s.k.ParamsStore.Get(ctx)
	if err != nil {
		return nil, err
	}
	// Auth would hand every module's parameters to one address: it may only be repeated as it is.
	curAuthority := ""
	if cur.Authority != nil {
		curAuthority = cur.Authority.Authority
	}
	curVoteExt := int64(0)
	if cur.Abci != nil {
		curVoteExt = cur.Abci.VoteExtensionsEnableHeight
	}
	if (msg.Auth != nil && msg.Auth.Authority != curAuthority) ||
		(msg.Abci != nil && msg.Abci.VoteExtensionsEnableHeight != curVoteExt) ||
		msg.Block == nil || msg.Evidence == nil || msg.Validator == nil ||
		cur.Block == nil || cur.Evidence == nil || cur.Validator == nil ||
		msg.Block.MaxBytes != cur.Block.MaxBytes ||
		msg.Evidence.MaxAgeNumBlocks != cur.Evidence.MaxAgeNumBlocks ||
		msg.Evidence.MaxAgeDuration != cur.Evidence.MaxAgeDuration ||
		msg.Evidence.MaxBytes != cur.Evidence.MaxBytes ||
		!slices.Equal(msg.Validator.PubKeyTypes, cur.Validator.PubKeyTypes) {
		return nil, constitution.DialOnly("consensus", "block.max_gas")
	}
	if err := constitution.CheckBlockGas(cur.Block.MaxGas, msg.Block.MaxGas); err != nil {
		return nil, err
	}
	return s.MsgServer.UpdateParams(ctx, msg)
}

// ---- slashing: the downtime penalty only softens ----

// SlashingModule is the slashing module with its UpdateParams held to the dial bounds.
type SlashingModule struct {
	slashing.AppModule
	k slashingkeeper.Keeper
}

// Slashing wraps the slashing module.
func Slashing(m slashing.AppModule, k slashingkeeper.Keeper) SlashingModule {
	constitution.EnforceDial(slashingParams)
	return SlashingModule{AppModule: m, k: k}
}

// RegisterServices registers the upstream query service and the bounded message service.
func (m SlashingModule) RegisterServices(cfg module.Configurator) {
	slashingtypes.RegisterMsgServer(cfg.MsgServer(), slashingDials{MsgServer: slashingkeeper.NewMsgServerImpl(m.k), k: m.k})
	slashingtypes.RegisterQueryServer(cfg.QueryServer(), m.k)
}

type slashingDials struct {
	slashingtypes.MsgServer
	k slashingkeeper.Keeper
}

func (s slashingDials) UpdateParams(ctx context.Context, msg *slashingtypes.MsgUpdateParams) (*slashingtypes.MsgUpdateParamsResponse, error) {
	cur, err := s.k.GetParams(ctx)
	if err != nil {
		return nil, err
	}
	next := msg.Params
	if next.SignedBlocksWindow != cur.SignedBlocksWindow ||
		next.MinSignedPerWindow.IsNil() || !next.MinSignedPerWindow.Equal(cur.MinSignedPerWindow) ||
		next.SlashFractionDoubleSign.IsNil() || !next.SlashFractionDoubleSign.Equal(cur.SlashFractionDoubleSign) ||
		next.SlashFractionDowntime.IsNil() {
		return nil, constitution.DialOnly("slashing", "slash_fraction_downtime and downtime_jail_duration")
	}
	if err := constitution.CheckDowntimeSlash(cur.SlashFractionDowntime.String(), next.SlashFractionDowntime.String()); err != nil {
		return nil, err
	}
	if err := constitution.CheckJailDuration(cur.DowntimeJailDuration, next.DowntimeJailDuration); err != nil {
		return nil, err
	}
	return s.MsgServer.UpdateParams(ctx, msg)
}
