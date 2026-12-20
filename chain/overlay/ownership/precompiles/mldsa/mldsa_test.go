package mldsa

import (
	"crypto/rand"
	"testing"

	"github.com/cloudflare/circl/sign/mldsa/mldsa65"
)

func input(t *testing.T) ([]byte, *mldsa65.PrivateKey) {
	t.Helper()
	pk, sk, err := mldsa65.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	msg := make([]byte, MessageSize)
	_, _ = rand.Read(msg)
	sig := make([]byte, SignatureSize)
	if err := mldsa65.SignTo(sk, msg, nil, true, sig); err != nil {
		t.Fatal(err)
	}
	in := append(append(append([]byte{}, msg...), pk.Bytes()...), sig...)
	if len(in) != InputSize {
		t.Fatalf("input size %d", len(in))
	}
	return in, sk
}

func isOne(b []byte) bool { return len(b) == 32 && b[31] == 1 && allZero(b[:31]) }
func isZero(b []byte) bool { return len(b) == 32 && allZero(b) }
func allZero(b []byte) bool {
	for _, x := range b {
		if x != 0 {
			return false
		}
	}
	return true
}

// PQ-U1: a valid ML-DSA-65 signature is accepted.
func TestValidSignature(t *testing.T) {
	in, _ := input(t)
	if !isOne(Verify(in)) {
		t.Fatal("valid signature rejected")
	}
}

// PQ-U2: any single changed byte — message, key or signature — is rejected.
func TestAnyTamperingIsRejected(t *testing.T) {
	in, _ := input(t)
	for _, pos := range []int{0, 31, 32, 500, MessageSize + PublicKeySize, InputSize - 1} {
		bad := append([]byte{}, in...)
		bad[pos] ^= 0x01
		if !isZero(Verify(bad)) {
			t.Fatalf("tampered byte %d accepted", pos)
		}
	}
}

// PQ-U3: malformed input never panics and is rejected.
func TestMalformedInput(t *testing.T) {
	for _, n := range []int{0, 1, 32, InputSize - 1, InputSize + 1} {
		if !isZero(Verify(make([]byte, n))) {
			t.Fatalf("input of %d bytes accepted", n)
		}
	}
	junk := make([]byte, InputSize)
	_, _ = rand.Read(junk)
	if !isZero(Verify(junk)) {
		t.Fatal("random bytes accepted")
	}
}

// PQ-U4: a signature from a different key does not verify.
func TestWrongKey(t *testing.T) {
	in, _ := input(t)
	other, _ := input(t)
	mixed := append(append(append([]byte{}, in[:MessageSize]...), other[MessageSize:MessageSize+PublicKeySize]...), in[MessageSize+PublicKeySize:]...)
	if !isZero(Verify(mixed)) {
		t.Fatal("signature verified under another key")
	}
}

func TestGasIsFlat(t *testing.T) {
	if (Precompile{}).RequiredGas(nil) != VerifyGas {
		t.Fatal("gas")
	}
}
