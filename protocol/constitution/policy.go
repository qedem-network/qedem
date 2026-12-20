// Package constitution lists what nobody on Ownership Network — no admin, no
// developer, no validator majority, no governance vote — is allowed to do.
//
// The chain enforces it with a message guard that sits in front of EVERY
// message the chain executes: messages in user transactions, messages run by
// a passed governance proposal, and messages run through authz.
//
// Design rule: deny by default. Any message that changes a module's
// parameters ("MsgUpdateParams") is forbidden unless it is on a short,
// reviewed allow-list. A module added in the future therefore cannot quietly
// bring in a new governance lever; it needs an explicit constitutional review.
//
// What this does NOT cover (and cannot, on any blockchain): a new software
// version that node operators choose to install can contain different rules.
// That is the social layer — the same protection Bitcoin has. See docs.
package constitution

import (
	"fmt"
	"sort"
	"strings"
)

// Article is a constitutional principle.
type Article string

const (
	ArticleOwnership Article = "Article 1 (Ownership): no one can freeze, seize or block anyone's COIN"
	ArticleMoney     Article = "Article 2 (Sound money): the issuance and fee-burn rules are fixed"
	ArticleOpenness  Article = "Article 3 (Openness): the rules for validators, fees and blocks cannot be bent to shut people out"
	ArticleProcess   Article = "Article 4 (Process): governance cannot rewrite its own rules or the rules above"
)

// forbidden lists message types that may never execute, with the reason.
var forbidden = map[string]Article{
	// --- Article 1: freezing and blocking ---
	// Turning "send enabled" off for COIN would freeze every holder at once.
	"/cosmos.bank.v1beta1.MsgSetSendEnabled": ArticleOwnership,
	"/cosmos.bank.v1beta1.MsgUpdateParams":   ArticleOwnership,
	// Cosmos EVM lets governance put addresses on a call/create block-list
	// (access_control). That is an address-level freeze inside the EVM.
	"/cosmos.evm.vm.v1.MsgUpdateParams": ArticleOwnership,
	// Governance-installed system contracts at chosen addresses.
	"/cosmos.evm.vm.v1.MsgRegisterPreinstalls": ArticleOwnership,
	// The SDK circuit-breaker module can switch off any message type
	// (e.g. all transfers). It is not in this chain; this keeps it out.
	"/cosmos.circuit.v1.MsgAuthorizeCircuitBreaker": ArticleOwnership,
	"/cosmos.circuit.v1.MsgTripCircuitBreaker":      ArticleOwnership,
	"/cosmos.circuit.v1.MsgResetCircuitBreaker":     ArticleOwnership,

	// --- Article 2: money ---
	"/cosmos.mint.v1beta1.MsgUpdateParams":         ArticleMoney,
	"/cosmos.distribution.v1beta1.MsgUpdateParams": ArticleMoney,

	// --- Article 3: openness ---
	// e.g. an unbonding period of 100 years would lock every staked coin.
	"/cosmos.staking.v1beta1.MsgUpdateParams": ArticleOpenness,
	// absurd signature costs would price everyone out.
	"/cosmos.auth.v1beta1.MsgUpdateParams": ArticleOpenness,
	// Fees, block gas and the downtime penalty are dials (dials.go): they move only in the
	// direction that protects users, by a bounded step. A 100% slash, an absurd fee floor or
	// block gas 0 stay impossible.

	// --- Article 4: process ---
	"/cosmos.gov.v1.MsgUpdateParams": ArticleProcess,
}

// allowedParamUpdates are the only MsgUpdateParams that governance may run.
// They concern external assets and IBC plumbing, not COIN ownership.
var allowedParamUpdates = map[string]string{
	"/cosmos.evm.erc20.v1.MsgUpdateParams":          "registration rules for bridged ERC-20 tokens",
	"/ibc.applications.transfer.v1.MsgUpdateParams": "IBC transfer channel settings",
	"/ibc.core.client.v1.MsgUpdateParams":           "which IBC light-client types are allowed",
	"/ibc.core.connection.v1.MsgUpdateParams":       "IBC connection timing",
	"/ibc.core.channel.v1.MsgUpdateParams":          "IBC channel upgrade timing",
}

// Violation is returned when a message breaks the constitution.
type Violation struct {
	TypeURL string
	Article Article
}

func (v *Violation) Error() string {
	return fmt.Sprintf("constitution forbids %s — %s", v.TypeURL, v.Article)
}

// Check returns nil if the message type may execute, or a *Violation.
func Check(typeURL string) error {
	// Dials (dials.go): allowed only where the handler that enforces their bounds is installed.
	if _, ok := bounded[typeURL]; ok {
		if enforced[typeURL] {
			return nil
		}
		return &Violation{TypeURL: typeURL, Article: ArticleDials}
	}
	if a, ok := forbidden[typeURL]; ok {
		return &Violation{TypeURL: typeURL, Article: a}
	}
	if strings.HasSuffix(typeURL, ".MsgUpdateParams") {
		if _, ok := allowedParamUpdates[typeURL]; !ok {
			return &Violation{TypeURL: typeURL, Article: ArticleProcess}
		}
	}
	return nil
}

// ForbiddenTypeURLs returns the explicit deny-list, sorted (for docs/tests).
func ForbiddenTypeURLs() []string {
	out := make([]string, 0, len(forbidden))
	for k := range forbidden {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// AllowedParamUpdates returns the parameter updates governance may still run.
func AllowedParamUpdates() []string {
	out := make([]string, 0, len(allowedParamUpdates))
	for k := range allowedParamUpdates {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}
