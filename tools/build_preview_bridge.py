"""Build the Go scrcpy-WebRTC preview sidecar into resources/preview-bridge/."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRIDGE_DIR = ROOT / 'preview-bridge'
OUT_DIR = ROOT / 'resources' / 'preview-bridge'


def build_bridge(goos: str = '', goarch: str = '') -> Path:
    go_bin = shutil.which('go')
    if not go_bin:
        raise SystemExit('Go toolchain not found in PATH; install Go 1.24+ to build preview-bridge')
    target_os = goos or ('windows' if sys.platform == 'win32' else 'darwin' if sys.platform == 'darwin' else 'linux')
    ext = '.exe' if target_os == 'windows' else ''
    out_path = OUT_DIR / f'qpet-preview{ext}'
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env['CGO_ENABLED'] = '0'
    if goos:
        env['GOOS'] = goos
    if goarch:
        env['GOARCH'] = goarch
    cmd = [go_bin, 'build', '-trimpath', '-ldflags=-s -w', '-o', str(out_path), './cmd/qpet-preview']
    subprocess.run(cmd, cwd=str(BRIDGE_DIR), env=env, check=True)
    print(f'Built preview bridge: {out_path}')
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description='Build qpet-preview Go sidecar')
    parser.add_argument('--goos', default='', help='Target GOOS (e.g. darwin, windows)')
    parser.add_argument('--goarch', default='', help='Target GOARCH (e.g. arm64, amd64)')
    args = parser.parse_args()
    build_bridge(args.goos, args.goarch)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
