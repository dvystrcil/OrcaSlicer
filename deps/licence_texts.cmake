# Copies a dependency's licence texts from its source tree into the deps install tree,
# so they survive in the deps cache, which keeps only the install tree.
# scripts/appimage_licences.py ships them in the Linux AppImage and the Windows zip.
#
#   cmake -DSRC=<source dir> -DDST=<licence dir> [-DFILES=a|b] [-DNOTICES=c|d] -P licence_texts.cmake
#
# SRC root: every file or directory named LICENSE*, LICENCE*, COPYING*, COPYRIGHT*, NOTICE*,
#           UNLICENSE*, PATENTS*, THIRD-PARTY*, README.ijg or *LGPL* (any case) goes to DST.
# Below it: the same names, as text files, go to DST/nested/<path>: a dependency compiles in
#           other projects (usrsctp in libdatachannel, PCRE2 in wxWidgets) under their own
#           licences. Test data is left out, and so is a file already copied. Code that this
#           build does not compile is not told apart, so some texts are for unused code.
# FILES:    further files, relative to SRC, copied to DST.
# NOTICES:  source files whose leading comment holds a notice, copied to DST/sources/;
#           appimage_licences.py extracts the comment.

cmake_policy(VERSION 3.13)

if (NOT SRC OR NOT DST)
    message(FATAL_ERROR "licence_texts.cmake: SRC and DST are required")
endif ()
if (NOT IS_DIRECTORY "${SRC}")
    message(FATAL_ERROR "licence_texts.cmake: source tree ${SRC} does not exist")
endif ()

string(REPLACE "|" ";" FILES "${FILES}")
string(REPLACE "|" ";" NOTICES "${NOTICES}")

file(REMOVE_RECURSE "${DST}")
file(MAKE_DIRECTORY "${DST}")

file(GLOB _entries RELATIVE "${SRC}" "${SRC}/*")
foreach (_entry IN LISTS _entries)
    string(TOLOWER "${_entry}" _low)
    if (_low MATCHES "^(licen[cs]e|copying|copyright|notice|unlicense|patents|third-party|readme[.]ijg)"
            OR _low MATCHES "lgpl")
        file(COPY "${SRC}/${_entry}" DESTINATION "${DST}")
    endif ()
endforeach ()

# Hashes of what DST has, to leave out copies (Boost repeats one licence in every library).
set(_seen "")
file(GLOB_RECURSE _copied "${DST}/*")
foreach (_file IN LISTS _copied)
    file(SHA256 "${_file}" _hash)
    list(APPEND _seen "${_hash}")
endforeach ()

file(GLOB_RECURSE _nested RELATIVE "${SRC}"
    "${SRC}/[Ll][Ii][Cc][Ee][Nn][CcSs][Ee]*" "${SRC}/[Cc][Oo][Pp][Yy][Ii][Nn][Gg]*"
    "${SRC}/[Cc][Oo][Pp][Yy][Rr][Ii][Gg][Hh][Tt]*" "${SRC}/[Nn][Oo][Tt][Ii][Cc][Ee]*"
    "${SRC}/[Uu][Nn][Ll][Ii][Cc][Ee][Nn][Ss][Ee]*" "${SRC}/[Pp][Aa][Tt][Ee][Nn][Tt][Ss]*"
    "${SRC}/[Tt][Hh][Ii][Rr][Dd]-[Pp][Aa][Rr][Tt][Yy]*" "${SRC}/[Rr][Ee][Aa][Dd][Mm][Ee].[Ii][Jj][Gg]")
foreach (_file IN LISTS _nested)
    string(TOLOWER "${_file}" _low)
    get_filename_component(_dir "${_file}" DIRECTORY)
    if (_dir STREQUAL ""
            OR _low MATCHES "(^|/)(tests?|testing|testdata|samples?|examples?|demos?|bench)/"
            OR _low MATCHES "[.](py|pl|pm|sh|js|css|h|hh|hpp|hxx|c|cc|cpp|cxx|cs|java|in|cmake|xml|xsl|html|adoc|qbk|rtf|png|jpg|jpeg|svg|gif|ico)$")
        continue ()
    endif ()
    file(SHA256 "${SRC}/${_file}" _hash)
    if (_hash IN_LIST _seen)
        continue ()
    endif ()
    list(APPEND _seen "${_hash}")
    file(COPY "${SRC}/${_file}" DESTINATION "${DST}/nested/${_dir}")
endforeach ()

foreach (_file IN LISTS FILES)
    if (NOT EXISTS "${SRC}/${_file}")
        message(FATAL_ERROR "licence_texts.cmake: ${SRC}/${_file} does not exist")
    endif ()
    file(COPY "${SRC}/${_file}" DESTINATION "${DST}")
endforeach ()

foreach (_file IN LISTS NOTICES)
    if (NOT EXISTS "${SRC}/${_file}")
        message(FATAL_ERROR "licence_texts.cmake: ${SRC}/${_file} does not exist")
    endif ()
    file(COPY "${SRC}/${_file}" DESTINATION "${DST}/sources")
endforeach ()
