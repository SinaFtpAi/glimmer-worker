#!/usr/bin/env bash
# Gets one llama.cpp build beside the others: get-build.sh b13842
# Waits (at most 3 hours) until the release has our file, and unpacks only when the checksum of the release matches.
# Every build uses the CUDA runtime 13.5 that lies in b13368.
set -euo pipefail
b=$1; [[ $b =~ ^b[0-9]+$ ]]; f=llama-$b-bin-ubuntu-cuda-13.5-x64.tar.gz; cd "$(dirname "$0")"
for _ in $(seq 60); do
  sum=$(curl -s -m 30 "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/$b" | python3 -Ic "
import json, sys
print(next((a['digest'][7:] for a in json.load(sys.stdin).get('assets', []) if a['name'] == '$f' and a['state'] == 'uploaded' and a.get('digest')), ''))" || true)
  [ -n "$sum" ] && break; sleep 180
done
[ -n "$sum" ] || { echo "$f is not in the release"; exit 1; }
mkdir -p "dl-$b" "$b"
curl -fsSL -C - --retry 30 --retry-delay 5 --retry-all-errors -o "dl-$b/$f" "https://github.com/ggml-org/llama.cpp/releases/download/$b/$f"
echo "$sum  dl-$b/$f" | sha256sum -c && tar -xzf "dl-$b/$f" -C "$b" && echo "ready: $b"
