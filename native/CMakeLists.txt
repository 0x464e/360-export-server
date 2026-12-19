cmake_minimum_required(VERSION 3.20)
project(stitch_sdk_bridge LANGUAGES CXX)

find_path(MEDIA_HEADERS ins_stitcher.h HINTS "${MEDIA_SDK_ROOT}" PATH_SUFFIXES include include/stitcher REQUIRED)
find_path(METADATA_HEADERS metaData.h HINTS "${METADATA_SDK_ROOT}" PATH_SUFFIXES include REQUIRED)
find_library(MEDIA_LIBRARY NAMES MediaSDK HINTS "${MEDIA_SDK_ROOT}" PATH_SUFFIXES lib lib64 REQUIRED)
find_library(METADATA_LIBRARY NAMES InsMetaDataSDK HINTS "${METADATA_SDK_ROOT}" PATH_SUFFIXES lib lib64 REQUIRED)
find_package(Threads REQUIRED)

add_executable(stitch-sdk-bridge bridge.cpp)
target_compile_features(stitch-sdk-bridge PRIVATE cxx_std_17)
target_include_directories(stitch-sdk-bridge PRIVATE "${MEDIA_HEADERS}" "${METADATA_HEADERS}")
target_link_libraries(stitch-sdk-bridge PRIVATE "${MEDIA_LIBRARY}" "${METADATA_LIBRARY}" Threads::Threads)
if(MSVC)
    # The Windows SDK 3.2.0 bundle loads its older app-local MSVC runtime.
    # Match the runtime's mutex initialization ABI with newer MSVC headers.
    target_compile_definitions(stitch-sdk-bridge PRIVATE WIN32 NOMINMAX _DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR)
    target_compile_options(stitch-sdk-bridge PRIVATE /utf-8 /W4)
else()
    get_filename_component(MEDIA_LIBRARY_DIR "${MEDIA_LIBRARY}" DIRECTORY)
    target_link_options(stitch-sdk-bridge PRIVATE "LINKER:-rpath-link,${MEDIA_LIBRARY_DIR}")
    target_compile_options(stitch-sdk-bridge PRIVATE -Wall -Wextra -Wpedantic)
endif()
