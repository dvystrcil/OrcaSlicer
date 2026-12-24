# https://cmake.org/cmake/help/latest/variable/MSVC_VERSION.html
if (MSVC_VERSION EQUAL 1800)
# 1800      = VS 12.0 (v120 toolset)
    set(DEP_VS_VER "12")
    set(DEP_BOOST_TOOLSET "msvc-12.0")
elseif (MSVC_VERSION EQUAL 1900)
# 1900      = VS 14.0 (v140 toolset)    
    set(DEP_VS_VER "14")
    set(DEP_BOOST_TOOLSET "msvc-14.0")
elseif (MSVC_VERSION LESS 1920)
# 1910-1919 = VS 15.0 (v141 toolset)
    set(DEP_VS_VER "15")
    set(DEP_BOOST_TOOLSET "msvc-14.1")
elseif (MSVC_VERSION LESS 1930)
# 1920-1929 = VS 16.0 (v142 toolset)
    set(DEP_VS_VER "16")
    set(DEP_BOOST_TOOLSET "msvc-14.2")
elseif (MSVC_VERSION LESS 1950)
# 1930-1949 = VS 17.0 (v143 toolset)
    set(DEP_VS_VER "17")
    set(DEP_BOOST_TOOLSET "msvc-14.3")
elseif (MSVC_VERSION LESS 1960)
# 1950-1959 = VS 18.0 (v145 toolset)
    set(DEP_VS_VER "18")
    set(DEP_BOOST_TOOLSET "msvc-14.5")
else ()
    message(FATAL_ERROR "Unsupported MSVC version")
endif ()

if (CMAKE_CXX_COMPILER_ID STREQUAL Clang)
    set(DEP_BOOST_TOOLSET "clang-win")
endif ()

set(DEP_MSVC_GEN "Visual Studio ${DEP_VS_VER}")
if ("${DEPS_ARCH}" STREQUAL "x86")
    set(DEP_PLATFORM "Win32")
elseif ("${DEPS_ARCH}" STREQUAL "x64")
    set(DEP_PLATFORM "x64")
elseif ("${DEPS_ARCH}" STREQUAL "arm64")
    set(DEP_PLATFORM "ARM64")
else ()
    message(FATAL_ERROR "Unsupported OS architecture: ${DEPS_ARCH}")
endif ()

# Draco's tools and NLopt's testopt compile sources that are also in their
# static library. MSBuild passes the library before the objects and lld-link
# resolves as it goes, so the library's copy wins and the object then reads as
# a duplicate. Nothing uses those executables, so let lld keep the first one.
set(DEP_LLD_FORCE_MULTIPLE "")
if (CMAKE_GENERATOR MATCHES "Visual Studio" AND CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
    set(DEP_LLD_FORCE_MULTIPLE "-DCMAKE_EXE_LINKER_FLAGS:STRING=${CMAKE_EXE_LINKER_FLAGS} /FORCE:MULTIPLE")
endif ()

# GMP, MPFR and FFmpeg have configure scripts, which need a POSIX shell. Look in MSYS2 only,
# because the bash.exe on PATH is often WSL's. cl and lib come from the developer environment
# that build_win.bat -x sets up.
if ("${DEPS_ARCH}" STREQUAL "x64")
    set(MSYS2_ROOT "C:/msys64" CACHE PATH "MSYS2 installation that builds GMP, MPFR and FFmpeg")
    find_program(MSYS2_BASH bash PATHS "${MSYS2_ROOT}/usr/bin" NO_DEFAULT_PATH)
    if (NOT MSYS2_BASH)
        message(FATAL_ERROR "${MSYS2_ROOT}/usr/bin/bash.exe does not exist. Install MSYS2 and, in it, "
            "pacman -S make diffutils nasm m4 mingw-w64-ucrt-x86_64-gcc, or set MSYS2_ROOT.")
    endif ()
endif ()

if (${DEP_DEBUG})
    set(DEP_BOOST_DEBUG "debug")
else ()
    set(DEP_BOOST_DEBUG "")
endif ()

macro(add_debug_dep _dep)
if (${DEP_DEBUG})
    ExternalProject_Get_Property(${_dep} BINARY_DIR)
    ExternalProject_Add_Step(${_dep} build_debug
        DEPENDEES build
        DEPENDERS install
        COMMAND msbuild /m /P:Configuration=Debug INSTALL.vcxproj
        WORKING_DIRECTORY "${BINARY_DIR}"
    )
endif ()
endmacro()

if ("${DEPS_ARCH}" STREQUAL "x86")
    set(DEP_WXWIDGETS_TARGET "")
    set(DEP_WXWIDGETS_LIBDIR "vc_lib")
elseif ("${DEPS_ARCH}" STREQUAL "x64")
    set(DEP_WXWIDGETS_TARGET "TARGET_CPU=X64")
    set(DEP_WXWIDGETS_LIBDIR "vc_x64_lib")
elseif ("${DEPS_ARCH}" STREQUAL "arm64")
    set(DEP_WXWIDGETS_TARGET "TARGET_CPU=ARM64")
    set(DEP_WXWIDGETS_LIBDIR "vc_arm64_lib")
else ()
    message(FATAL_ERROR "Unsupported OS architecture: ${DEPS_ARCH}")
endif ()

find_package(Git REQUIRED)
