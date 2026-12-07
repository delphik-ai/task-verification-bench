#!/bin/sh
set -eu
cd /app/personal-site
rm -f _includes/about.md _layouts/default.html
cp /app/resources/patch_files/about.md _includes/about.md
cp /app/resources/patch_files/default.html _layouts/default.html
