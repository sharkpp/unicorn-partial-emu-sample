#!/bin/sh
# Cross-compile native/sample.c to an arm64 Android-style .so.
# No NDK needed: -nostdlib, and sample.c declares the libc functions
# it imports. Override the compiler with CC=/path/to/clang if needed.
set -eu
cd "$(dirname "$0")"
CC="${CC:-clang}"
mkdir -p build
"$CC" --target=aarch64-linux-android21 \
    -O2 -fPIC -shared -nostdlib \
    -fno-builtin -fno-stack-protector \
    -Wl,-soname,libsample.so \
    -o build/libsample.so native/sample.c
echo "built build/libsample.so"
