package adb

import (
	"bytes"
	"context"
	"fmt"
	"os/exec"
	"strings"
	"time"
	"unicode"
)

const (
	DefaultTimeout   = 15 * time.Second
	commandWaitDelay = 2 * time.Second
)

var pngSignature = []byte{0x89, 'P', 'N', 'G', 0x0d, 0x0a, 0x1a, 0x0a}

type Client struct {
	Path    string
	Timeout time.Duration
}

type Device struct {
	Serial, State, Product, Model, Device, TransportID, Raw string
}

func New(path string) *Client {
	if strings.TrimSpace(path) == "" {
		path = "adb"
	}
	return &Client{Path: path, Timeout: DefaultTimeout}
}

func (c *Client) Devices(ctx context.Context) ([]Device, error) {
	out, err := c.run(ctx, "devices", "-l")
	if err != nil {
		return nil, err
	}
	return parseDevices(string(out)), nil
}

func (c *Client) Connect(ctx context.Context, address string) (string, error) {
	if err := validateToken("address", address); err != nil {
		return "", err
	}
	out, err := c.run(ctx, "connect", address)
	return strings.TrimSpace(string(out)), err
}

func (c *Client) Shell(ctx context.Context, serial string, args ...string) (string, error) {
	if err := validateToken("serial", serial); err != nil {
		return "", err
	}
	out, err := c.run(ctx, append([]string{"-s", serial, "shell"}, args...)...)
	return strings.TrimSpace(string(out)), err
}

func (c *Client) Input(ctx context.Context, serial string, args ...string) (string, error) {
	return c.Shell(ctx, serial, append([]string{"input"}, args...)...)
}

func (c *Client) Screenshot(ctx context.Context, serial string) ([]byte, error) {
	if err := validateToken("serial", serial); err != nil {
		return nil, err
	}
	data, err := c.run(ctx, "-s", serial, "exec-out", "screencap", "-p")
	if err != nil {
		return nil, err
	}
	if len(data) == 0 || !bytes.HasPrefix(data, pngSignature) {
		return nil, fmt.Errorf("adb screenshot returned invalid PNG (%d bytes)", len(data))
	}
	return data, nil
}

func (c *Client) Push(ctx context.Context, serial, local, remote string) error {
	if err := validateToken("serial", serial); err != nil {
		return err
	}
	if err := validatePath(local); err != nil {
		return err
	}
	if err := validateToken("remote", remote); err != nil {
		return err
	}
	_, err := c.run(ctx, "-s", serial, "push", local, remote)
	return err
}

func (c *Client) Forward(ctx context.Context, serial, local, remote string) error {
	for _, pair := range [][2]string{{"serial", serial}, {"local", local}, {"remote", remote}} {
		if err := validateToken(pair[0], pair[1]); err != nil {
			return err
		}
	}
	_, err := c.run(ctx, "-s", serial, "forward", local, remote)
	return err
}

func (c *Client) RemoveForward(ctx context.Context, serial, local string) error {
	for _, pair := range [][2]string{{"serial", serial}, {"local", local}} {
		if err := validateToken(pair[0], pair[1]); err != nil {
			return err
		}
	}
	_, err := c.run(ctx, "-s", serial, "forward", "--remove", local)
	return err
}

func (c *Client) Reverse(ctx context.Context, serial, remote, local string) error {
	for _, pair := range [][2]string{{"serial", serial}, {"remote", remote}, {"local", local}} {
		if err := validateToken(pair[0], pair[1]); err != nil {
			return err
		}
	}
	_, err := c.run(ctx, "-s", serial, "reverse", remote, local)
	return err
}

func (c *Client) RemoveReverse(ctx context.Context, serial, remote string) error {
	for _, pair := range [][2]string{{"serial", serial}, {"remote", remote}} {
		if err := validateToken(pair[0], pair[1]); err != nil {
			return err
		}
	}
	_, err := c.run(ctx, "-s", serial, "reverse", "--remove", remote)
	return err
}

func (c *Client) run(ctx context.Context, args ...string) ([]byte, error) {
	if ctx == nil {
		ctx = context.Background()
	}
	path, timeout := "adb", DefaultTimeout
	if c != nil {
		if strings.TrimSpace(c.Path) != "" {
			path = c.Path
		}
		if c.Timeout > 0 {
			timeout = c.Timeout
		}
	}
	if err := validatePath(path); err != nil {
		return nil, err
	}
	runCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	cmd := exec.CommandContext(runCtx, path, args...)
	cmd.WaitDelay = commandWaitDelay
	hideWindow(cmd)
	var stdout, stderr bytes.Buffer
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(stderr.String())
		if msg != "" {
			return nil, fmt.Errorf("adb %s failed: %s (%w)", strings.Join(args, " "), msg, err)
		}
		return nil, fmt.Errorf("adb %s failed: %w", strings.Join(args, " "), err)
	}
	return stdout.Bytes(), nil
}

func validatePath(path string) error {
	if strings.TrimSpace(path) == "" {
		return fmt.Errorf("adb path is empty")
	}
	for _, r := range path {
		if r == 0 || unicode.IsControl(r) {
			return fmt.Errorf("adb path contains control characters")
		}
	}
	return nil
}

func validateToken(field, value string) error {
	if strings.TrimSpace(value) == "" {
		return fmt.Errorf("adb %s is empty", field)
	}
	for _, r := range value {
		if r == 0 || unicode.IsControl(r) || unicode.IsSpace(r) {
			return fmt.Errorf("adb %s contains invalid characters", field)
		}
	}
	return nil
}

func parseDevices(output string) []Device {
	var devices []Device
	for _, raw := range strings.Split(output, "\n") {
		line := strings.TrimSpace(raw)
		if line == "" || strings.HasPrefix(line, "List of devices attached") || strings.HasPrefix(line, "(no serial number)") || strings.HasPrefix(line, "*") {
			continue
		}
		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}
		d := Device{Serial: fields[0], State: "unknown", Raw: line}
		if len(fields) > 1 {
			d.State = fields[1]
		}
		for _, attr := range fields[min(len(fields), 2):] {
			k, v, ok := strings.Cut(attr, ":")
			if !ok {
				continue
			}
			switch k {
			case "product":
				d.Product = v
			case "model":
				d.Model = v
			case "device":
				d.Device = v
			case "transport_id":
				d.TransportID = v
			}
		}
		devices = append(devices, d)
	}
	return devices
}
