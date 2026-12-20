// Package mldsa is an EVM precompile that verifies ML-DSA-65 signatures
// (NIST FIPS 204, the post-quantum signature standard).
//
// Why: every normal EVM account (MetaMask) is protected by secp256k1 ECDSA,
// which a large quantum computer running Shor's algorithm can break. With this
// precompile, a smart-contract wallet can be owned by an ML-DSA key instead,
// so its funds stay safe even against a quantum attacker.
// See contracts/QuantumSafeWallet.sol.
//
// Address: 0x0000000000000000000000000000000000000900
//
// Input (exactly 5,293 bytes):
//
//	[0:32]       message (a 32-byte digest)
//	[32:1984]    ML-DSA-65 public key (1,952 bytes)
//	[1984:5293]  ML-DSA-65 signature  (3,309 bytes), empty context string
//
// Output: 32 bytes, 1 if the signature is valid, 0 otherwise (also for any
// malformed input). It never reverts, so callers must check the value.
package mldsa

import (
	"github.com/cloudflare/circl/sign/mldsa/mldsa65"
	"github.com/ethereum/go-ethereum/common"
	"github.com/ethereum/go-ethereum/core/vm"
)

const (
	// Address of the precompile.
	Address = "0x0000000000000000000000000000000000000900"

	MessageSize   = 32
	PublicKeySize = mldsa65.PublicKeySize // 1952
	SignatureSize = mldsa65.SignatureSize // 3309
	InputSize     = MessageSize + PublicKeySize + SignatureSize

	// VerifyGas is the flat gas price of one verification. An ML-DSA-65
	// verification costs roughly 3x an ecrecover in CPU time; this price is
	// set well above that to leave a margin against denial of service.
	// The 5.3 KB of calldata is paid for separately by the transaction.
	VerifyGas uint64 = 20_000
)

var _ vm.PrecompiledContract = (*Precompile)(nil)

// Precompile verifies ML-DSA-65 signatures.
type Precompile struct{}

// Name of the precompile.
func (Precompile) Name() string { return "mldsa65" }

// Address of the precompile.
func (Precompile) Address() common.Address { return common.HexToAddress(Address) }

// RequiredGas is flat: the input size is fixed.
func (Precompile) RequiredGas(_ []byte) uint64 { return VerifyGas }

// Run verifies the signature in the call input.
func (Precompile) Run(_ *vm.EVM, contract *vm.Contract, _ bool) ([]byte, error) {
	return Verify(contract.Input), nil
}

// Verify returns a 32-byte word: 1 for a valid signature, 0 otherwise.
func Verify(input []byte) []byte {
	out := make([]byte, 32)
	if len(input) != InputSize {
		return out
	}
	var buf [PublicKeySize]byte
	copy(buf[:], input[MessageSize:MessageSize+PublicKeySize])
	var pk mldsa65.PublicKey
	pk.Unpack(&buf)
	if mldsa65.Verify(&pk, input[:MessageSize], nil, input[MessageSize+PublicKeySize:]) {
		out[31] = 1
	}
	return out
}
