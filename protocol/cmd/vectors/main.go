// Command vectors prints test vectors of the issuance schedule and of the
// security fund release as JSON so that
// independent implementations (e.g. scripts/lib/schedule.py) can be checked
// against the Go code bit for bit.
package main

import (
	"encoding/json"
	"math/rand"
	"os"
	"time"

	"github.com/qedem-network/qedem/protocol/monetary"
)

type vector struct {
	ElapsedNs  int64  `json:"elapsed_ns"`
	Cumulative string `json:"cumulative"`
	Fund       string `json:"fund"` // security fund released by then
}

func main() {
	p := monetary.DefaultPolicy()
	f := monetary.SecurityFundPolicy()
	r := rand.New(rand.NewSource(2026))
	fixed := []time.Duration{
		-1, 0, 1, time.Second, time.Hour, monetary.YearLength - 1, monetary.YearLength,
		monetary.YearLength + 1, 37 * monetary.YearLength, p.IssuancePeriod() - 1,
		p.IssuancePeriod(), p.IssuancePeriod() + 1, 250 * monetary.YearLength,
		f.IssuancePeriod() - 1, f.IssuancePeriod(), f.IssuancePeriod() + 1,
	}
	var out []vector
	for _, d := range fixed {
		out = append(out, vector{int64(d), p.CumulativeIssuance(d).String(), f.CumulativeIssuance(d).String()})
	}
	for i := 0; i < 2000; i++ {
		d := time.Duration(r.Int63n(int64(110 * monetary.YearLength)))
		out = append(out, vector{int64(d), p.CumulativeIssuance(d).String(), f.CumulativeIssuance(d).String()})
	}
	enc := json.NewEncoder(os.Stdout)
	enc.SetIndent("", " ")
	if err := enc.Encode(out); err != nil {
		panic(err)
	}
}
