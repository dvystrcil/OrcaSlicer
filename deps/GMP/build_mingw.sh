#!/bin/bash
# Builds GMP or MPFR as a DLL with MSYS2's UCRT64 GCC: neither builds with cl. GMP.cmake and
# MPFR.cmake run this with MSYS2's bash, in the source directory:
#   build_mingw.sh configure PREFIX [CONFIGURE OPTIONS...]
#   build_mingw.sh build PREFIX
#   build_mingw.sh install PREFIX NAME     (NAME is gmp or mpfr)
# With ORCA_DEPS_CHECK set, build also runs the library's own tests.
set -euo pipefail

# Microsoft's lib.exe makes the import library, so find it before PATH changes.
msvc_lib=$(command -v lib) || { echo "error: lib.exe is not on PATH; use a Visual Studio developer environment" >&2; exit 1; }
export MSYSTEM=UCRT64
export PATH=/ucrt64/bin:/usr/bin
unset CC CXX CFLAGS CXXFLAGS CPPFLAGS LDFLAGS INCLUDE LIB
# The files of an unpacked archive can have any order of times. The generated ones are complete.
no_regen=(ACLOCAL=: AUTOCONF=: AUTOHEADER=: AUTOMAKE=: MAKEINFO=:)
jobs=${CMAKE_BUILD_PARALLEL_LEVEL:-$(nproc)}

action=$1
shift

case "$action" in
configure)
    prefix=$(cygpath -u "$1")
    shift
    command -v gcc make m4
    gcc --version | head -1
    # A plain x86-64 build: without --build, GMP takes the CPU of the build machine.
    # Use MinGW-w64's own printf everywhere, as MPFR's INSTALL asks. With UCRT it is off, except
    # in the few source files that define _GNU_SOURCE, and MPFR's printf tests fail on the mix.
    ./configure --build=x86_64-w64-mingw32 --prefix="$prefix" --enable-shared --disable-static \
        CC="gcc -static-libgcc -D__USE_MINGW_ANSI_STDIO=1" CFLAGS="-O2 -fomit-frame-pointer" "$@" ||
        { tail -40 config.log >&2; exit 1; }
    # Parts of the MinGW-w64 runtime are linked into the DLL. Its texts lie here, so that
    # licence_texts.cmake ships them with the library's own.
    cp /ucrt64/share/licenses/crt/COPYING.MinGW-w64-runtime.txt COPYING.MinGW-w64-runtime.txt
    cp /ucrt64/share/licenses/winpthreads/COPYING COPYING.MinGW-w64-winpthreads.txt
    ;;
build)
    # MSYS2's GCC comes with a GMP and an MPFR of its own. MPFR's tests have to load ours.
    PATH=$(cygpath -u "$1")/bin:$PATH
    make -j"$jobs" "${no_regen[@]}"
    if [ -n "${ORCA_DEPS_CHECK:-}" ]; then
        make -j"$jobs" "${no_regen[@]}" check ||
            { find . -name test-suite.log -exec cat {} + >&2; exit 1; }
        echo "LIBRARY-CHECK-COMPLETE"
    fi
    ;;
install)
    prefix=$(cygpath -u "$1")
    name=$2
    make "${no_regen[@]}" install
    dlls=("$prefix/bin/lib$name"-*.dll)
    if [ ${#dlls[@]} -ne 1 ] || [ ! -f "${dlls[0]}" ]; then
        echo "error: expected one lib$name DLL in $prefix/bin, found: ${dlls[*]}" >&2
        exit 1
    fi
    dll=${dlls[0]}
    # Only Windows' own DLLs and GMP: a GCC runtime DLL would be missing from the app.
    imports=$(objdump -p "$dll" | sed -n 's/^\s*DLL Name: //p')
    echo "$(basename "$dll") imports: ${imports//$'\n'/ }"
    if grep -vixE 'kernel32\.dll|api-ms-win-crt-.*\.dll|libgmp-10\.dll' <<<"$imports"; then
        echo "error: $dll needs a DLL that the app does not ship" >&2
        exit 1
    fi
    # The import library for cl and clang-cl, under the name that CGAL looks for.
    { echo "LIBRARY $(basename "$dll")"
      echo EXPORTS
      objdump -p "$dll" | awk '/^\[Ordinal\/Name Pointer\] Table/ {on = 1; next}
                               on && !/^[[:space:]]*\[/ {if (seen) exit; next}
                               on {seen = 1; print "    " $NF}'
    } > "$name.def"
    exports=$(($(wc -l < "$name.def") - 2))
    echo "$name.def: $exports exports"
    [ "$exports" -gt 100 ] || { echo "error: too few exports read from $dll" >&2; exit 1; }
    "$msvc_lib" -nologo -machine:x64 "-def:$name.def" "-out:$name.lib"
    cp "$name.lib" "$prefix/lib/$name.lib"
    ;;
*)
    echo "error: unknown action '$action'" >&2
    exit 1
    ;;
esac
