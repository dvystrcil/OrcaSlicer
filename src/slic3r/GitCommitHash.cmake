# Writes GIT_COMMIT_HASH and GIT_COMMIT_SUFFIX into a generated header.
# GIT_COMMIT_SUFFIX is "-dirty" for a build with uncommitted changes, and empty
# otherwise.
# QFS_VERSION is the release a qfs-<orca version>-<n> tag names, for example
# "2.5.0-3". Any other build is "<orca version> (development build)".
#
# A custom target runs this at the start of every build, which picks up a new
# commit without a reconfigure. The header is rewritten only when the value
# changes.
#
# Inputs: SOURCE_DIR, OUT_FILE, ORCA_VERSION.

find_package(Git QUIET)

set(HASH "")
set(SUFFIX "")

if (DEFINED ENV{git_commit_hash} AND NOT "$ENV{git_commit_hash}" STREQUAL "")
    if (GIT_FOUND AND EXISTS "${SOURCE_DIR}/.git")
        execute_process(COMMAND ${GIT_EXECUTABLE} rev-parse --short "$ENV{git_commit_hash}"
            WORKING_DIRECTORY ${SOURCE_DIR} OUTPUT_VARIABLE HASH OUTPUT_STRIP_TRAILING_WHITESPACE)
    else ()
        # No .git directory (e.g. Flatpak sandbox) - truncate directly
        string(SUBSTRING "$ENV{git_commit_hash}" 0 7 HASH)
    endif ()
elseif (GIT_FOUND AND EXISTS "${SOURCE_DIR}/.git")
    execute_process(COMMAND ${GIT_EXECUTABLE} log -1 --format=%h
        WORKING_DIRECTORY ${SOURCE_DIR} OUTPUT_VARIABLE HASH OUTPUT_STRIP_TRAILING_WHITESPACE)
    execute_process(COMMAND ${GIT_EXECUTABLE} diff --quiet HEAD
        WORKING_DIRECTORY ${SOURCE_DIR} RESULT_VARIABLE DIRTY ERROR_QUIET)
    if (DIRTY EQUAL 1)
        set(SUFFIX "-dirty")
    endif ()
endif ()

if (NOT HASH)
    set(HASH "0000000") # uninitialized
endif ()

# The release workflow runs on the tag, so GitHub names it. Elsewhere the tag has
# to be on this exact commit, with no changed files.
set(QFS_VERSION "")
if ("$ENV{GITHUB_REF}" MATCHES "^refs/tags/qfs-([0-9]+\\.[0-9]+\\.[0-9]+-[1-9][0-9]*)$")
    set(QFS_VERSION "${CMAKE_MATCH_1}")
elseif (GIT_FOUND AND EXISTS "${SOURCE_DIR}/.git")
    execute_process(COMMAND ${GIT_EXECUTABLE} diff --quiet HEAD
        WORKING_DIRECTORY ${SOURCE_DIR} RESULT_VARIABLE CHANGED ERROR_QUIET)
    execute_process(COMMAND ${GIT_EXECUTABLE} tag --points-at HEAD --list "qfs-*" --sort=version:refname
        WORKING_DIRECTORY ${SOURCE_DIR} OUTPUT_VARIABLE TAGS ERROR_QUIET)
    # The last match is the newest release.
    string(REGEX MATCHALL "qfs-[0-9]+\\.[0-9]+\\.[0-9]+-[1-9][0-9]*\n" TAGS "${TAGS}")
    if (CHANGED EQUAL 0 AND TAGS)
        list(GET TAGS -1 QFS_VERSION)
        string(REGEX REPLACE "^qfs-|\n$" "" QFS_VERSION "${QFS_VERSION}")
    endif ()
endif ()
if (NOT QFS_VERSION)
    set(QFS_VERSION "${ORCA_VERSION} (development build)")
endif ()

message(STATUS "Build commit: ${HASH}${SUFFIX}, QFS ${QFS_VERSION}")

string(CONCAT CONTENT
    "#pragma once\n"
    "#define GIT_COMMIT_HASH \"${HASH}\"\n"
    "#define GIT_COMMIT_SUFFIX \"${SUFFIX}\"\n"
    "#define QFS_VERSION \"${QFS_VERSION}\"\n")

set(OLD "")
if (EXISTS "${OUT_FILE}")
    file(READ "${OUT_FILE}" OLD)
endif ()
if (NOT OLD STREQUAL CONTENT)
    file(WRITE "${OUT_FILE}" "${CONTENT}")
endif ()
