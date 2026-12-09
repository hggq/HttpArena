#!/bin/sh
# Run with PHP 8.6 and Composer 2: sh build-runtime.sh /path/to/thesis
set -eu
entry=$(cd "$(dirname "$0")" && pwd)
revision=3ce5af0b50c3b51a42c71a6df9bf88aeec5bf861
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/thesis"
git -C "$1" archive -o "$work/packages.tar" "$revision" -- 'packages/*/composer.json' 'packages/*/src/*' 'packages/*/LICENSE' packages/time/polyfill
tar -xf "$work/packages.tar" -C "$work/thesis"
git -C "$work/thesis" apply "$entry/chunk-line-ending.patch" "$entry/fixed-16k.patch"
cp "$entry/composer.json" "$entry/composer.lock" "$work/"
cd "$work"
composer install --no-dev --no-interaction --no-plugins --no-scripts --classmap-authoritative
tar -czf "$work/runtime.tar.gz" vendor
cp "$work/runtime.tar.gz" "$entry/runtime.tar.gz"
