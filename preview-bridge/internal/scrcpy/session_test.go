package scrcpy

import (
	"bytes"
	"encoding/binary"
	"strings"
	"testing"
)

func TestLowLatencyH264CodecOptions(t *testing.T) {
	for _, token := range []string{
		"i-frame-interval:int=5",
		"max-bframes:int=0",
		"profile:int=65536",
		"complexity:int=0",
		"latency:int=0",
		"repeat-previous-frame-after:long=100000",
	} {
		if !strings.Contains(LowLatencyH264CodecOptions, token) {
			t.Fatalf("missing required codec option %q in %q", token, LowLatencyH264CodecOptions)
		}
	}
}

func TestReadVideoHeaderAndPacket(t *testing.T) {
	var buf bytes.Buffer
	_ = binary.Write(&buf, binary.BigEndian, CodecH264)
	_ = binary.Write(&buf, binary.BigEndian, FlagSession|uint64(1080))
	_ = binary.Write(&buf, binary.BigEndian, uint32(1920))

	hdr, err := ReadVideoHeader(&buf)
	if err != nil {
		t.Fatalf("ReadVideoHeader: %v", err)
	}
	if hdr.Codec != CodecH264 || hdr.Width != 1080 || hdr.Height != 1920 {
		t.Fatalf("unexpected header: %+v", hdr)
	}

	payload := []byte{0x00, 0x00, 0x00, 0x01, 0x65, 0x88}
	_ = binary.Write(&buf, binary.BigEndian, FlagKeyFrame|uint64(12345))
	_ = binary.Write(&buf, binary.BigEndian, uint32(len(payload)))
	buf.Write(payload)

	ph, data, sess, err := ReadVideoPacket(&buf)
	if err != nil || sess != nil {
		t.Fatalf("ReadVideoPacket err=%v sess=%v", err, sess)
	}
	if !ph.IsKeyFrame() || ph.PTS() != 12345 || !bytes.Equal(data, payload) {
		t.Fatalf("unexpected packet: hdr=%+v data=%x", ph, data)
	}
}

func TestWriteTouchAndKeycodeWireSize(t *testing.T) {
	var touchBuf bytes.Buffer
	if err := WriteTouch(&touchBuf, TouchActionDown, 7, 120, 340, 1080, 1920, 1.0, 1, 1); err != nil {
		t.Fatal(err)
	}
	if touchBuf.Len() != 32 || touchBuf.Bytes()[0] != CtrlInjectTouchEvent {
		t.Fatalf("touch packet len=%d type=%d", touchBuf.Len(), touchBuf.Bytes()[0])
	}

	var keyBuf bytes.Buffer
	if err := WriteKeycode(&keyBuf, KeyActionDown, KeycodeBack, 0, 0); err != nil {
		t.Fatal(err)
	}
	if keyBuf.Len() != 14 || keyBuf.Bytes()[0] != CtrlInjectKeycode {
		t.Fatalf("key packet len=%d type=%d", keyBuf.Len(), keyBuf.Bytes()[0])
	}
}
