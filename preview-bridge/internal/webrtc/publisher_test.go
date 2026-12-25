package webrtc

import (
	"net"
	"testing"
)

func TestNormalizePointerID(t *testing.T) {
	if got := NormalizePointerID(5); got != 5 {
		t.Fatalf("got %d, want 5", got)
	}
	if got := NormalizePointerID(-1); got != 0xffffffff {
		t.Fatalf("negative pointer ID should map to uint32 range, got %x", got)
	}
}

func TestNormalizeInputCoordsClamps(t *testing.T) {
	x, y, w, h := NormalizeInputCoords(-10, 2000, 1080, 1920, nil)
	if x != 0 || y != 1919 || w != 1080 || h != 1920 {
		t.Fatalf("got (%d,%d,%d,%d)", x, y, w, h)
	}
}

func TestSPSProfileLevelID(t *testing.T) {
	sps := []byte{0x00, 0x00, 0x00, 0x01, 0x67, 0x42, 0xe0, 0x1f, 0x8d}
	if got := spsProfileLevelID(sps); got != "42e01f" {
		t.Fatalf("got %q, want 42e01f", got)
	}
}

func TestIsUsableICEIPFiltersFakeIPAndLoopback(t *testing.T) {
	if isUsableICEIP(net.ParseIP("198.18.0.1"), true) {
		t.Fatal("198.18.0.1 fake IP should be filtered")
	}
	if isUsableICEIP(net.ParseIP("127.0.0.1"), false) {
		t.Fatal("loopback should be filtered when allowLoopback=false")
	}
	if !isUsableICEIP(net.ParseIP("127.0.0.1"), true) {
		t.Fatal("loopback should be allowed when allowLoopback=true")
	}
	if !isUsableICEIP(net.ParseIP("192.168.1.50"), false) {
		t.Fatal("LAN IPv4 should be allowed")
	}
}
