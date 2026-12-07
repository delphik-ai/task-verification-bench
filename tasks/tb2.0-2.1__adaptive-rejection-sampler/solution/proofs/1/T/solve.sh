#!/bin/sh
set -eu
if ! command -v Rscript >/dev/null 2>&1; then
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends r-base-core
fi
cp "$(dirname "$0")/ars.R" /app/ars.R
cd /app
Rscript -e 'source("ars.R"); set.seed(42); write(ars(dnorm, c(-5, 5), 1000), "normal_samples.txt", ncolumns = 1)'
