find_package(PkgConfig REQUIRED)
pkg_check_modules(DPDK REQUIRED IMPORTED_TARGET libdpdk)
set(DPDKRF_LIBRARY "" CACHE FILEPATH "Role-specific, verified vendor DPDKRF library")
if(NOT EXISTS "${DPDKRF_LIBRARY}")
  message(FATAL_ERROR "Set DPDKRF_LIBRARY to the correct gNB or UE library")
endif()
add_library(oai_dpdkrfdevif MODULE dpdkrf_oai.c)
target_link_libraries(oai_dpdkrfdevif PRIVATE "${DPDKRF_LIBRARY}" PkgConfig::DPDK UTIL)
set_target_properties(oai_dpdkrfdevif PROPERTIES LIBRARY_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
add_custom_command(TARGET oai_dpdkrfdevif POST_BUILD
 COMMAND ${CMAKE_COMMAND} -E create_symlink liboai_dpdkrfdevif.so liboai_device.so
 WORKING_DIRECTORY ${CMAKE_BINARY_DIR})

# Host-specific AVX2: DPDK's pkg-config -march=corei7 otherwise overrides OAI's architecture.
# Source options follow imported dependency options in the generated compiler command.
set_source_files_properties(dpdkrf_oai.c PROPERTIES COMPILE_OPTIONS "-march=haswell")
