cmake_minimum_required(VERSION 3.20)
project(osr_engine LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

find_package(Python COMPONENTS Interpreter Development.Module REQUIRED)
find_package(pybind11 CONFIG REQUIRED)

include(FetchContent)

# Build only static liblzma (no CLI tools, docs, NLS, or tests)
set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
set(ENABLE_NLS OFF CACHE BOOL "" FORCE)
set(BUILD_TESTING OFF CACHE BOOL "" FORCE)
set(XZ_NLS OFF CACHE BOOL "" FORCE)
set(XZ_DOC OFF CACHE BOOL "" FORCE)
set(XZ_TOOL_XZ OFF CACHE BOOL "" FORCE)
set(XZ_TOOL_XZDEC OFF CACHE BOOL "" FORCE)
set(XZ_TOOL_LZMADEC OFF CACHE BOOL "" FORCE)
set(XZ_TOOL_LZMAINFO OFF CACHE BOOL "" FORCE)
set(CREATE_XZ_SYMLINKS OFF CACHE BOOL "" FORCE)
set(CREATE_LZMA_SYMLINKS OFF CACHE BOOL "" FORCE)

FetchContent_Declare(
    xz
    URL https://github.com/tukaani-project/xz/releases/download/v5.6.3/xz-5.6.3.tar.gz
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE
    EXCLUDE_FROM_ALL
)
FetchContent_MakeAvailable(xz)

pybind11_add_module(
    _osr_engine
    MODULE
    cpp/osr_engine/src/osr_decoder.cpp
    cpp/osr_engine/src/bindings.cpp
)

target_include_directories(
    _osr_engine
    PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/cpp/osr_engine/include
    ${xz_SOURCE_DIR}/src/liblzma/api
)

target_link_libraries(_osr_engine PRIVATE liblzma)
target_compile_definitions(_osr_engine PRIVATE LZMA_API_STATIC)

if(MSVC)
    target_compile_options(_osr_engine PRIVATE /W4 /EHsc /utf-8)
else()
    target_compile_options(_osr_engine PRIVATE -Wall -Wextra)
endif()

install(TARGETS _osr_engine DESTINATION osu_pipeline)
