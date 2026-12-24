# clang-cl cannot emit some OCCT sources for ARM64 (llvm/llvm-project#62081), and clang-cl 22
# frees arrays of polymorphic objects at the wrong address (llvm/llvm-project#183255). OCCT 7.6
# holds such arrays, so importing a STEP file with a security classification, which Rhino
# writes, corrupts the heap. OCCT 7.8 no longer uses them. cl and clang-cl share an ABI.
set(_occt_compiler_args "")
if (WIN32 AND CMAKE_CXX_COMPILER_ID STREQUAL Clang)
    set(_occt_compiler_args -DCMAKE_C_COMPILER:STRING=cl -DCMAKE_CXX_COMPILER:STRING=cl)
endif ()

if(WIN32)
    set(library_build_type "Shared")
else()
    set(library_build_type "Static")
endif()

# ModelingAlgorithms (fillet/offset/loft) is not built: its only consumer was the Design/CAD
# tab, which this fork deletes (dvystrcil/quality-first-slicer decision 0009). The module's
# other toolkits are built anyway, because DataExchange (the STEP path) depends on them.

if (IN_GIT_REPO)
    set(OCCT_DIRECTORY_FLAG --directory ${BINARY_DIR_REL}/dep_OCCT-prefix/src/dep_OCCT)
endif ()

orcaslicer_add_cmake_project(OCCT
    # quality-first-slicer experiment (dvystrcil/quality-first-slicer#66): OCCT 7.6.1, the
    # release PrusaSlicer 3.0 pins. OCCT 8.0.1's TKGeomBase holds eight files under a
    # "commercial software" header (dvystrcil/quality-first-slicer#62); 7.6.1 has none of them.
    # The 8.0.1 BRepMesh seam-pcurve patch is not applied: the code it fixes is not in 7.6.1.
    URL https://github.com/Open-Cascade-SAS/OCCT/archive/refs/tags/V7_6_1.zip
    URL_HASH SHA256=b7cf65430d6f099adc9df1749473235de7941120b5b5dd356067d12d0909b1d3
    #DEPENDS dep_Boost
    CMAKE_ARGS
        -DCMAKE_CXX_STANDARD=17
        -DBUILD_LIBRARY_TYPE=${library_build_type}
        # With the Unix layout, OCCT's resources and licenses go under share/ and its scripts
        # into bin/occt on Windows too. libslic3r finds the CMake package in lib/cmake/occt.
        -DINSTALL_DIR_LAYOUT=Unix
        -DINSTALL_DIR_BIN=bin/occt
        -DINSTALL_DIR_LIB=lib/occt
        -DINSTALL_DIR_INCLUDE=include/occt
        -DINSTALL_DIR_CMAKE=lib/cmake/occt
        -DUSE_TK=OFF
        -DUSE_TBB=OFF
        -DUSE_FREETYPE=OFF
        -DUSE_FFMPEG=OFF
        -DUSE_VTK=OFF
        -DBUILD_DOC_Overview=OFF
        -DBUILD_MODULE_ApplicationFramework=OFF
        #-DBUILD_MODULE_DataExchange=OFF
        -DBUILD_MODULE_Draw=OFF
        -DBUILD_MODULE_FoundationClasses=OFF
        -DBUILD_MODULE_ModelingAlgorithms=OFF
        -DBUILD_MODULE_ModelingData=OFF
        -DBUILD_MODULE_Visualization=OFF
        ${_occt_compiler_args}
)
