//go:build windows

package process

import (
	"os"
	"os/exec"
	"syscall"
)

const (
	createNewProcessGroup = 0x00000200
	createNoWindow        = 0x08000000
)

func configure(cmd *exec.Cmd, detached bool) {
	flags := uint32(createNoWindow)
	if detached {
		flags |= createNewProcessGroup
	}
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: flags}
}

func signalProcess(cmd *exec.Cmd, _ bool, _ os.Signal) error {
	if cmd == nil || cmd.Process == nil {
		return os.ErrProcessDone
	}
	return cmd.Process.Kill()
}

func killProcess(cmd *exec.Cmd, _ bool) error {
	if cmd == nil || cmd.Process == nil {
		return os.ErrProcessDone
	}
	return cmd.Process.Kill()
}

func terminationSignal() os.Signal { return os.Interrupt }
