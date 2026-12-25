package process

import (
	"io"
	"os/exec"
	"sync"
	"time"
)

type Options struct {
	Dir      string
	Env      []string
	Detached bool
	Stdin    io.Reader
	Stdout   io.Writer
	Stderr   io.Writer
}

type Process struct {
	cmd      *exec.Cmd
	detached bool
	done     chan struct{}
	waitErr  error
	waitOnce sync.Once
}

func Start(path string, args []string, options Options) (*Process, error) {
	cmd := exec.Command(path, args...)
	cmd.Dir = options.Dir
	cmd.Env = options.Env
	cmd.Stdin = options.Stdin
	cmd.Stdout = options.Stdout
	cmd.Stderr = options.Stderr
	configure(cmd, options.Detached)
	if err := cmd.Start(); err != nil {
		return nil, err
	}
	p := &Process{cmd: cmd, detached: options.Detached, done: make(chan struct{})}
	go func() {
		p.waitOnce.Do(func() {
			p.waitErr = cmd.Wait()
			close(p.done)
		})
	}()
	return p, nil
}

func (p *Process) Done() <-chan struct{} { return p.done }

func (p *Process) Terminate(timeout time.Duration) error {
	if p == nil || p.cmd == nil || p.cmd.Process == nil {
		return nil
	}
	select {
	case <-p.done:
		return nil
	default:
	}
	_ = signalProcess(p.cmd, p.detached, terminationSignal())
	if timeout <= 0 {
		timeout = 2 * time.Second
	}
	timer := time.NewTimer(timeout)
	defer timer.Stop()
	select {
	case <-p.done:
		return nil
	case <-timer.C:
		_ = killProcess(p.cmd, p.detached)
		select {
		case <-p.done:
		case <-time.After(1 * time.Second):
		}
		return nil
	}
}
