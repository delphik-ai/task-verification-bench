#!/bin/sh
set -eu
mkdir -p /proofs
for proof in "$(dirname "$0")"/proofs/*; do
    [ -d "$proof" ] || continue
    cp -R "$proof" "/proofs/$(basename "$proof")"
done
