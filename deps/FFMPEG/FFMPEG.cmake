set(_conf_cmd ./configure)

# One source and one feature set for every platform, so that the licence is the same too:
# without --enable-gpl, FFmpeg is LGPL 2.1 or later.
set(_ffmpeg_url https://github.com/FFmpeg/FFmpeg/archive/refs/tags/n7.0.3.tar.gz)
set(_ffmpeg_hash SHA256=DEEDCABE339165214A3637DF4C86A507AEF0D793CF8774FF68735F4737E8DDBC)
set(_ffmpeg_features
    --disable-doc
    --enable-small
    --disable-outdevs
    --disable-filters
    --enable-filter=*null*,afade,*fifo,*format,*resample,aeval,allrgb,allyuv,atempo,pan,*bars,color,*key,crop,draw*,eq*,framerate,*_qsv,*_vaapi,*v4l2*,hw*,scale,volume,test*
    --disable-protocols
    --enable-protocol=file,fd,pipe,http,https,rtp,tcp,udp
    --disable-muxers
    --enable-muxer=rtp
    --disable-encoders
    --disable-decoders
    --enable-decoder=*aac*,h264*,mp3*,mjpeg,rv*
    --disable-demuxers
    --enable-demuxer=h264,mp3,mov,mpjpeg,rtsp,sdp
    --disable-zlib
    --disable-avdevice
)

set(_ffmpeg_depends)
set(_ffmpeg_configure_command ${_conf_cmd})
if (TARGET dep_OpenSSL)
    set(_ffmpeg_depends DEPENDS dep_OpenSSL)
    set(_ffmpeg_configure_command
        ${CMAKE_COMMAND} -E env
        "PKG_CONFIG_PATH=${DESTDIR}/lib/pkgconfig:$ENV{PKG_CONFIG_PATH}"
        ${_conf_cmd}
    )
endif()

if (MSVC AND "${DEPS_ARCH}" STREQUAL "x64")
    # FFmpeg's configure needs a POSIX shell, make and nasm: MSYS2 with
    # "pacman -S make diffutils nasm". Look in MSYS2 only, because the bash.exe on PATH is
    # often WSL's. cl comes from the developer environment that build_win.bat -x sets up.
    set(MSYS2_ROOT "C:/msys64" CACHE PATH "MSYS2 installation that builds FFmpeg")
    find_program(MSYS2_BASH bash PATHS "${MSYS2_ROOT}/usr/bin" NO_DEFAULT_PATH)
    if (NOT MSYS2_BASH)
        message(FATAL_ERROR "FFmpeg needs MSYS2, and ${MSYS2_ROOT}/usr/bin/bash.exe does not exist. "
            "Install MSYS2 with its packages make, diffutils and nasm, or set MSYS2_ROOT.")
    endif ()
    set(_ffmpeg_msvc ${MSYS2_BASH} ${CMAKE_CURRENT_LIST_DIR}/build_msvc.sh)

    ExternalProject_Add(dep_FFMPEG
        URL ${_ffmpeg_url}
        URL_HASH ${_ffmpeg_hash}
        DOWNLOAD_DIR ${DEP_DOWNLOAD_DIR}/FFMPEG
        CONFIGURE_COMMAND ${_ffmpeg_msvc} configure "${DESTDIR}"
            --enable-schannel
            --disable-mediafoundation  # encoders only, and Windows N editions lack its DLLs
            --disable-debug
            --disable-programs
            ${_ffmpeg_features}
        BUILD_IN_SOURCE ON
        BUILD_COMMAND ${_ffmpeg_msvc} build
        INSTALL_COMMAND ${_ffmpeg_msvc} install "${DESTDIR}"
    )

elseif (MSVC)
    # ARM64, which QFS does not support (quality-first-slicer decision 0001): upstream's
    # prebuilt, which is GPL 3.
    set(_source_dir "${CMAKE_BINARY_DIR}/dep_FFMPEG-prefix/src/dep_FFMPEG")

    set(PREBUILD_URL_arm64 "https://github.com/Noisyfox/FFmpeg-Builds-Orca/releases/download/autobuild-2026-09-18-16-50/ffmpeg-n7.0.3-33-g887d4b4919-winarm64-orca-shared-7.0.zip")
    set(PREBUILD_HASH_arm64 "da480cbb39680056de824c57ec4dc3bd577b479ebbc310ff1f9dc55cf014b4c1")

    ExternalProject_Add(dep_FFMPEG
        ${_ffmpeg_depends}
        URL ${PREBUILD_URL_${DEPS_ARCH}}
        URL_HASH SHA256=${PREBUILD_HASH_${DEPS_ARCH}}
        DOWNLOAD_DIR ${DEP_DOWNLOAD_DIR}/FFMPEG
        CONFIGURE_COMMAND ""
        BUILD_COMMAND ""
        INSTALL_COMMAND
            COMMAND ${CMAKE_COMMAND} -E copy_directory  "${_source_dir}/bin" "${DESTDIR}/bin"
            COMMAND ${CMAKE_COMMAND} -E copy_directory  "${_source_dir}/lib" "${DESTDIR}/lib"
            COMMAND ${CMAKE_COMMAND} -E copy_directory  "${_source_dir}/include" "${DESTDIR}/include"
    )

else ()
    set(_openssl_cmd --enable-openssl)

    if (APPLE)
        set(_minos_cmd
            "--extra-cflags=-mmacosx-version-min=${DEP_OSX_TARGET}"
            "--extra-ldflags=-mmacosx-version-min=${DEP_OSX_TARGET}"
            )
        # Static FFmpeg: nothing to bundle into the .app, no rpath handling.
        # Disable the VideoToolbox/AudioToolbox HW-accel paths: the player decodes
        # in software (swscale), and the auto-detected HW objects would drag in
        # system frameworks that the static libs would then depend on.
        set(_link_cmd --enable-static --disable-shared --disable-videotoolbox --disable-audiotoolbox)
        if (IS_CROSS_COMPILE)
            set(_cross_cmd --enable-cross-compile)
            set(_pic_cmd --enable-pic)
            if (${CMAKE_SYSTEM_PROCESSOR} MATCHES "x86_64")
                set(_arch_cmd --arch=arm64)
                set(_cc_cmd "--cc=clang -arch arm64")
            else()
                set(_arch_cmd --arch=x86_64)
                set(_cc_cmd "--cc=clang -arch x86_64")
            endif()
        endif()
    else ()
        set(_link_cmd --enable-shared)
    endif ()

    set(_build_j -j)
    if(DEFINED ENV{CMAKE_BUILD_PARALLEL_LEVEL})
        set(_build_j "-j$ENV{CMAKE_BUILD_PARALLEL_LEVEL}")
    endif()

    ExternalProject_Add(dep_FFMPEG
        ${_ffmpeg_depends}
        URL ${_ffmpeg_url}
        URL_HASH ${_ffmpeg_hash}
        DOWNLOAD_DIR ${DEP_DOWNLOAD_DIR}/FFMPEG
        CONFIGURE_COMMAND ${_ffmpeg_configure_command}
            ${_cross_cmd}
            ${_pic_cmd}
            ${_arch_cmd}
            ${_cc_cmd}
            "--prefix=${DESTDIR}"
            ${_link_cmd}
            ${_minos_cmd}
            ${_openssl_cmd}
            ${_ffmpeg_features}
        BUILD_IN_SOURCE ON
        BUILD_COMMAND make ${_build_j}
        INSTALL_COMMAND make install
    )

endif()
