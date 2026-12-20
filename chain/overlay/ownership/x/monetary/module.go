package monetary

import (
	"context"
	"encoding/json"
	"fmt"
	"math/big"

	gwruntime "github.com/grpc-ecosystem/grpc-gateway/runtime"

	"cosmossdk.io/core/appmodule"

	"github.com/cosmos/cosmos-sdk/client"
	"github.com/cosmos/cosmos-sdk/codec"
	cdctypes "github.com/cosmos/cosmos-sdk/codec/types"
	sdk "github.com/cosmos/cosmos-sdk/types"
	"github.com/cosmos/cosmos-sdk/types/module"
	mintkeeper "github.com/cosmos/cosmos-sdk/x/mint/keeper"

	pm "github.com/cosmos/evm/evmd/ownership/protocol/monetary"
)

// ConsensusVersion of the monetary module.
const ConsensusVersion = 1

var (
	_ module.AppModuleBasic = AppModule{}
	_ module.HasGenesis     = AppModule{}

	_ appmodule.AppModule       = AppModule{}
	_ appmodule.HasBeginBlocker = AppModule{}
)

// DisabledMintFn replaces the SDK's default (percentage-based, bonded-ratio
// driven) inflation in x/mint. With it, x/mint can never create coins,
// whatever its parameters say. All issuance goes through this module.
func DisabledMintFn(_ sdk.Context, _ *mintkeeper.Keeper) error { return nil }

// DefaultPolicyCap is the lifetime issuance cap of the compiled policy.
func DefaultPolicyCap() *big.Int { return pm.DefaultPolicy().TotalIssuanceCap() }

// AppModule wires the keeper into the application.
type AppModule struct {
	keeper Keeper
}

// NewAppModule creates the module.
func NewAppModule(k Keeper) AppModule { return AppModule{keeper: k} }

func (AppModule) Name() string                                                  { return ModuleName }
func (AppModule) RegisterLegacyAminoCodec(*codec.LegacyAmino)                   {}
func (AppModule) RegisterInterfaces(cdctypes.InterfaceRegistry)                 {}
func (AppModule) RegisterGRPCGatewayRoutes(client.Context, *gwruntime.ServeMux) {}
func (AppModule) IsOnePerModuleType()                                           {}
func (AppModule) IsAppModule()                                                  {}
func (AppModule) ConsensusVersion() uint64                                      { return ConsensusVersion }

// DefaultGenesis returns the default genesis JSON.
func (AppModule) DefaultGenesis(codec.JSONCodec) json.RawMessage {
	return mustJSON(DefaultGenesisState())
}

// ValidateGenesis checks the genesis JSON.
func (AppModule) ValidateGenesis(_ codec.JSONCodec, _ client.TxEncodingConfig, bz json.RawMessage) error {
	var gs GenesisState
	if err := json.Unmarshal(bz, &gs); err != nil {
		return fmt.Errorf("x/%s genesis: %w", ModuleName, err)
	}
	return gs.Validate()
}

// InitGenesis loads genesis. A constitution violation stops the chain from
// starting, by design.
func (am AppModule) InitGenesis(ctx sdk.Context, _ codec.JSONCodec, bz json.RawMessage) {
	var gs GenesisState
	if err := json.Unmarshal(bz, &gs); err != nil {
		panic(fmt.Errorf("x/%s genesis: %w", ModuleName, err))
	}
	if err := am.keeper.InitGenesis(ctx, gs); err != nil {
		panic(err)
	}
}

// ExportGenesis exports the running totals.
func (am AppModule) ExportGenesis(ctx sdk.Context, _ codec.JSONCodec) json.RawMessage {
	gs, err := am.keeper.ExportGenesis(ctx)
	if err != nil {
		panic(err)
	}
	return mustJSON(gs)
}

// BeginBlock runs the money rules.
func (am AppModule) BeginBlock(ctx context.Context) error {
	return am.keeper.BeginBlocker(ctx)
}
