package service

import (
	"testing"
)

func TestAllowedNavigationKeycodes(t *testing.T) {
	for _, kc := range []int{3, 4, 187} {
		if !IsAllowedNavigationKeycode(kc) {
			t.Fatalf("expected keycode %d to be allowed", kc)
		}
	}
	for _, kc := range []int{0, 26, 82, 999} {
		if IsAllowedNavigationKeycode(kc) {
			t.Fatalf("expected keycode %d to be rejected", kc)
		}
	}
}

func TestUsableRequestHost(t *testing.T) {
	if got := usableRequestHost("127.0.0.1:8787"); got != "" {
		t.Fatalf("loopback should be ignored, got %q", got)
	}
	if got := usableRequestHost("localhost:8787"); got != "" {
		t.Fatalf("localhost should be ignored, got %q", got)
	}
	if got := usableRequestHost("192.168.50.10:8787"); got != "192.168.50.10" {
		t.Fatalf("got %q, want 192.168.50.10", got)
	}
}
