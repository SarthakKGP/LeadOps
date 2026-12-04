#!/usr/bin/env bash
set -euo pipefail

python -m pip install --no-cache-dir -r backend/requirements.txt

node_version=v26.13.0
if [[ "$(node --version 2>/dev/null)" != "$node_version" ]] || ! command -v npm >/dev/null; then
  node_dir=$(mktemp -d "$PWD/.fadehost-node.XXXXXX")
  trap 'rm -rf -- "$node_dir"' EXIT
  python - "$node_dir" "$node_version" <<'PY'
import hashlib
import platform
import sys
import tarfile
from pathlib import Path
from urllib.request import urlopen

root = Path(sys.argv[1])
version = sys.argv[2]
builds = {
    "x86_64": ("x64", "d28a96af6c38596f6d9d97c0ee531c13d238d757742387d1928de822d959e997"),
    "aarch64": ("arm64", "406fe3fbde1c054adff8b297c16fdb5af6659db327c1ac8acd46b56ef1af9a92"),
}
machine = platform.machine().lower()
if platform.system() != "Linux" or machine not in builds:
    raise SystemExit("Install Node " + version + " and npm for this build platform.")
arch, expected = builds[machine]
archive = f"node-{version}-linux-{arch}.tar.xz"
digest = hashlib.sha256()
with urlopen(f"https://nodejs.org/dist/{version}/{archive}", timeout=30) as response, (root / archive).open("wb") as output:
    while chunk := response.read(1024 * 1024):
        output.write(chunk)
        digest.update(chunk)
if digest.hexdigest() != expected:
    raise SystemExit("The Node.js download did not match its pinned SHA-256 checksum.")
with tarfile.open(root / archive, "r:xz") as package:
    package.extractall(root, filter="data")
PY
  export PATH="$(printf '%s\n' "$node_dir"/node-*/bin):$PATH"
fi

export RAYON_NUM_THREADS=1
npm ci --prefix frontend --include=dev --no-fund
(cd frontend && node node_modules/vite/bin/vite.js build)
test -s frontend/dist/index.html
