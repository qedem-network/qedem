#!/usr/bin/env python3
"""Apply Ownership Network's wiring to an upstream Cosmos EVM `evmd` tree.

The resulting `git diff` is what is stored in chain/patches/<track>/0001-*.patch.
Keeping the edits as a script (not only as a diff) makes it easy to regenerate
the patch for a new upstream version and to review exactly what changes.

Usage: wire_evmd.py <path to cosmos/evm checkout>
"""
import re
import sys


def edit(path, pairs):
    s = open(path).read()
    for old, new in pairs:
        if isinstance(old, re.Pattern):
            s, n = old.subn(new, s, count=1)
        else:
            n = s.count(old)
            if n == 1:
                s = s.replace(old, new)
        if n != 1:
            sys.exit(f"{path}: anchor found {n} times:\n{old}")
    open(path, "w").write(s)


def main(root):
    app = f"{root}/evmd/app.go"
    edit(app, [
        # imports
        ('\t"github.com/ethereum/go-ethereum/common"\n',
         '\t"github.com/ethereum/go-ethereum/common"\n\tgethvm "github.com/ethereum/go-ethereum/core/vm"\n'),
        ('\tupgradetypes "github.com/cosmos/cosmos-sdk/x/upgrade/types"\n)\n',
         '\tupgradetypes "github.com/cosmos/cosmos-sdk/x/upgrade/types"\n\n'
         '\t// Ownership Network: constitution guard, fixed money schedule, post-quantum precompile\n'
         '\townershipmldsa "github.com/cosmos/evm/evmd/ownership/precompiles/mldsa"\n'
         '\townershipguard "github.com/cosmos/evm/evmd/ownership/x/guard"\n'
         '\t"github.com/cosmos/evm/evmd/ownership/x/monetary"\n)\n'),
        # constitution guard on every message
        ('\tbApp.SetTxEncoder(txConfig.TxEncoder())\n',
         '\tbApp.SetTxEncoder(txConfig.TxEncoder())\n\n'
         '\t// Ownership Network constitution: refuse every message that could freeze,\n'
         '\t// seize or change the money rules — whoever sends it, including a passed\n'
         '\t// governance proposal. Set before services are registered so that every\n'
         '\t// handler is wrapped. There is no key or message that can remove it.\n'
         '\tbApp.SetCircuitBreaker(ownershipguard.New())\n'),
        # constitution dials: fee floor, block gas and downtime penalty move only within bounds
        ('\t\tslashing.NewAppModule(appCodec, app.SlashingKeeper, app.AccountKeeper, app.BankKeeper, app.StakingKeeper, app.interfaceRegistry),\n',
         '\t\townershipguard.Slashing(slashing.NewAppModule(appCodec, app.SlashingKeeper, app.AccountKeeper, app.BankKeeper, app.StakingKeeper, app.interfaceRegistry), app.SlashingKeeper),\n'),
        ('\t\tconsensus.NewAppModule(appCodec, app.ConsensusParamsKeeper),\n',
         '\t\townershipguard.Consensus(consensus.NewAppModule(appCodec, app.ConsensusParamsKeeper), app.ConsensusParamsKeeper),\n'),
        ('\t\tfeemarket.NewAppModule(app.FeeMarketKeeper),\n',
         '\t\townershipguard.Feemarket(feemarket.NewAppModule(app.FeeMarketKeeper), app.FeeMarketKeeper),\n'),
        # store key + keeper field
        ('minttypes.StoreKey, distrtypes.StoreKey, slashingtypes.StoreKey,',
         'minttypes.StoreKey, distrtypes.StoreKey, slashingtypes.StoreKey,\n\t\tmonetary.StoreKey,'),
        ('\tMintKeeper            mintkeeper.Keeper\n',
         '\tMintKeeper            mintkeeper.Keeper\n\tMonetaryKeeper        monetary.Keeper\n'),
        # x/mint inert, x/monetary is the only issuer
        (re.compile(r'(\tapp\.MintKeeper = mintkeeper\.NewKeeper\(\n(?:\t\t[^\n]*\n)*?\t\tauthAddr,\n)\t\)\n'),
         r'\1\t\t// Ownership Network: x/mint never creates coins (its percentage-based\n'
         r'\t\t// inflation is replaced by the fixed schedule in x/monetary).\n'
         r'\t\tmintkeeper.WithMintFn(monetary.DisabledMintFn),\n\t)\n\n'
         r'\t// Ownership Network: the only source of new COIN — 1,000,000 COIN/year for\n'
         r'\t// 100 years, then nothing — plus the 50% fee burn.\n'
         r'\tapp.MonetaryKeeper = monetary.NewKeeper(\n'
         r'\t\truntime.NewKVStoreService(keys[monetary.StoreKey]),\n'
         r'\t\tapp.AccountKeeper,\n\t\tapp.BankKeeper,\n\t\tapp.StakingKeeper,\n\t)\n'),
        (re.compile(r'(\t\tmint\.NewAppModule\(appCodec, app\.MintKeeper, app\.AccountKeeper[^\n]*\n)'),
         r'\1\t\tmonetary.NewAppModule(app.MonetaryKeeper),\n'),
        ('\tapp.ModuleManager.SetOrderBeginBlockers(\n\t\tminttypes.ModuleName,\n',
         '\tapp.ModuleManager.SetOrderBeginBlockers(\n\t\tminttypes.ModuleName,\n'
         '\t\t// must run before distribution, which pays out the fee collector\n'
         '\t\tmonetary.ModuleName,\n'),
        ('\t\tdistrtypes.ModuleName, stakingtypes.ModuleName, slashingtypes.ModuleName, govtypes.ModuleName,\n\t\tminttypes.ModuleName,\n',
         '\t\tdistrtypes.ModuleName, stakingtypes.ModuleName, slashingtypes.ModuleName, govtypes.ModuleName,\n\t\tminttypes.ModuleName,\n'
         '\t\tmonetary.ModuleName, // after bank + staking: checks genesis supply in the bond denom\n'),
        # post-quantum precompile
        ('\t).WithStaticPrecompiles(\n\t\tprecompiletypes.DefaultStaticPrecompiles(\n',
         '\t).WithStaticPrecompiles(\n\t\twithOwnershipPrecompiles(precompiletypes.DefaultStaticPrecompiles(\n'),
        ('\t\t\tappCodec,\n\t\t),\n\t)\n',
         '\t\t\tappCodec,\n\t\t)),\n\t)\n'),
    ])
    s = open(app).read()
    s += '''
// withOwnershipPrecompiles adds Ownership Network's own precompiles:
// 0x...0900 verifies ML-DSA-65 (post-quantum) signatures, so that funds can be
// held in wallets that a quantum computer cannot unlock.
func withOwnershipPrecompiles(p map[common.Address]gethvm.PrecompiledContract) map[common.Address]gethvm.PrecompiledContract {
	mldsa := &ownershipmldsa.Precompile{}
	p[mldsa.Address()] = mldsa
	return p
}
'''
    open(app, "w").write(s)

    perms = f"{root}/evmd/config/permissions.go"
    edit(perms, [
        (re.compile(r'(\terc20types\.ModuleName:\s+\{authtypes\.Minter, authtypes\.Burner\},\n)\}'),
         r'\1\n\t// Ownership Network x/monetary: the only module that issues COIN, and the\n'
         r'\t// one that burns the protocol share of fees.\n\t"monetary": {authtypes.Minter, authtypes.Burner},\n}'),
    ])


if __name__ == "__main__":
    main(sys.argv[1])
