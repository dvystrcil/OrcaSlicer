# Copies a dependency's licence texts from its source tree into the deps install tree,
# so they survive in the deps cache, which keeps only the install tree.
# scripts/appimage_licences.py ships them in the Linux AppImage.
#
#   cmake -DSRC=<source dir> -DDST=<licence dir> [-DFILES=a|b] [-DNOTICES=c|d] -P licence_texts.cmake
#
# SRC root: every file or directory named LICENSE*, LICENCE*, COPYING*, COPYRIGHT*, NOTICE*,
#           UNLICENSE* or *LGPL* (any case) goes to DST.
# FILES:    further files, relative to SRC, copied to DST.
# NOTICES:  source files whose leading comment holds a notice, copied to DST/sources/;
#           appimage_licences.py extracts the comment.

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
    if (_low MATCHES "^(licen[cs]e|copying|copyright|notice|unlicense)" OR _low MATCHES "lgpl")
        file(COPY "${SRC}/${_entry}" DESTINATION "${DST}")
    endif ()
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
