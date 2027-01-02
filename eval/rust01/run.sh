#!/usr/bin/env bash
# Run from the repository root with the archived broker and ready local images.
set -euo pipefail
base=785adb97d6c311c99bcdcc23c134fb188eace4bd
source_dir=$(cd "$(dirname "$0")" && pwd -P)
out=${1:?Pass a new directory for the offline results}
mkdir "$out"
out=$(cd "$out" && pwd -P)
work=$(mktemp -d /tmp/rust01-build.XXXXXXXX)
trap 'rm -r "$work"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir "$work"/{repo,cargo,tmp}
git archive "$base" | tar -xf - -C "$work/repo"
cd "$work/repo"
mkdir -p eval/rust01
cp -R "$source_dir"/{Cargo.toml,Cargo.lock,src,research,launch,contract.json,*.py} eval/rust01/
export CARGO_HOME="$work/cargo" CARGO_TARGET_DIR="$work/repo/eval/rust01/target" TMPDIR="$work/tmp"
export RESEARCH_MCP_BIN="$CARGO_TARGET_DIR/release/research-mcp"
# Only this dependency-preparation step needs registry access.
cargo fetch --locked --manifest-path eval/rust01/Cargo.toml --target aarch64-apple-darwin
cargo fmt --manifest-path eval/rust01/Cargo.toml --check
cargo clippy --manifest-path eval/rust01/Cargo.toml --locked --offline -- -D warnings
cargo build --manifest-path eval/rust01/Cargo.toml --locked --offline --release -j 4
scripts/run eval/rust01/contract.py | cmp - eval/rust01/contract.json
scripts/test eval/rust01/test_offline.py
scripts/run eval/rust01/verify.py "$out/checks.json"
scripts/run eval/rust01/paired.py "$out/paired.json"
