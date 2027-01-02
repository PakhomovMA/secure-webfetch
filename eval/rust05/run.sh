#!/usr/bin/env bash
# Run from the repository root. Stdout is the raw JSONL report.
set -euo pipefail

baseline=e038c2c56021008eadb30cd41173ce71044c69ab
published=713445e44f1a606c9c6afbfd8cd17231c9c4777e
runtime=sha256:aadb8f23f246f777a05a506acb74f840706a838eb92dfcc784bb2b798b8959e8
builder=rust@sha256:44819b27be4c97b0e4d7203bd2e02c4820f97700211b6a37fb4c246a2de59383
source_dir=$(cd "$(dirname "$0")" && pwd -P)
tmp_root=$(mktemp -d /tmp/max40-replay.XXXXXXXX)
prefix="dmz-${tmp_root##*/}"
cleanup_max40_replay() {
    docker container rm -f "$prefix-build" "$prefix-bench" >/dev/null 2>&1 || true
    rm -r "$tmp_root"
}
trap cleanup_max40_replay EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir "$tmp_root"/{src,cargo,target,tmp}
cp -R "$source_dir/src" "$tmp_root/src/"
cp "$source_dir"/{Cargo.toml,Cargo.lock,bench.py,candidate.py,corpus.py,extra.py} "$tmp_root/src/"
git show "$baseline:research/turn.py" > "$tmp_root/src/baseline_turn.py"
git show "$published:eval/dr09/pages.json" > "$tmp_root/src/pages.json"
digest=$(git show "$baseline:dmz/extract.py" | shasum -a 256 | cut -d ' ' -f1)
docker image inspect "$runtime" "$builder" >/dev/null

# Download dependencies separately. The build and every parser run remain offline.
CARGO_HOME="$tmp_root/cargo" CARGO_TARGET_DIR="$tmp_root/target" TMPDIR="$tmp_root/tmp" \
    cargo fetch --locked --target aarch64-unknown-linux-musl --manifest-path "$tmp_root/src/Cargo.toml"
docker run --rm --name "$prefix-build" --pull never --network none --platform linux/arm64 \
    --cpus=3 --memory=6g -v "$tmp_root/src:/src:ro" -v "$tmp_root:/work" -w /src \
    -e CARGO_HOME=/work/cargo -e CARGO_TARGET_DIR=/work/target "$builder" \
    cargo build --locked --offline --release -j 3 >&2
mkdir "$tmp_root/src/bin"
cp "$tmp_root"/target/release/{rs_trafilatura,trafilatura} "$tmp_root/src/bin/"

docker run --rm --name "$prefix-bench" --pull never --network none --platform linux/arm64 \
    --read-only --user 65532:65532 --cap-drop ALL --security-opt=no-new-privileges:true \
    --pids-limit=48 --cpus=2 --memory=448m --memory-swap=448m --ulimit nofile=256:256 \
    --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777 \
    -e BASELINE_EXTRACT_SHA="$digest" -e BASELINE_IMAGE_ID="$runtime" -e PYTHONPATH=/opt/dmz \
    --mount "type=bind,source=$tmp_root/src,target=/experiment,readonly" \
    --entrypoint /opt/dmz/.venv/bin/python "$runtime" -B /experiment/bench.py "$@"
