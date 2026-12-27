#!/bin/bash
# Builds FFmpeg with cl. FFMPEG.cmake runs this with MSYS2's bash, in the source directory:
#   build_msvc.sh configure PREFIX [CONFIGURE OPTIONS...]
#   build_msvc.sh build
#   build_msvc.sh install PREFIX
set -euo pipefail

cl=$(command -v cl) || { echo "error: cl is not on PATH; use a Visual Studio developer environment" >&2; exit 1; }
# MSYS2's tools before the ones in System32 (find, sort), but cl's directory before MSYS2,
# which has another link.exe.
PATH="$(/usr/bin/dirname "$cl"):/usr/bin:$PATH"

action=$1
shift

case "$action" in
configure)
    prefix=$(cygpath -u "$1")
    shift
    make --version | head -1
    nasm --version
    # -MD: the C runtime DLLs that the rest of the app uses.
    ./configure --toolchain=msvc --target-os=win64 --arch=x86_64 --prefix="$prefix" \
        --enable-shared --disable-static --extra-cflags=-MD "$@" ||
        { tail -40 ffbuild/config.log >&2; exit 1; }
    # An option that turns on GPL parts would change what the app's release has to include.
    grep -F '#define FFMPEG_LICENSE "LGPL version 2.1 or later"' config.h ||
        { echo "error: this configuration is not LGPL 2.1 or later" >&2; exit 1; }
    ;;
build)
    make -j"${CMAKE_BUILD_PARALLEL_LEVEL:-$(nproc)}"
    ;;
install)
    prefix=$(cygpath -u "$1")
    make install
    # FFmpeg puts the import libraries beside the DLLs; the slicer looks for them in lib.
    for lib in avcodec avformat avutil swresample swscale avfilter; do
        mv "$prefix/bin/$lib.lib" "$prefix/lib/$lib.lib"
    done
    ;;
*)
    echo "error: unknown action '$action'" >&2
    exit 1
    ;;
esac
