cmake_minimum_required(VERSION 3.22)
project(sumuww_pq C)
set(CMAKE_C_STANDARD 99)
add_library(sumuww_pq SHARED
  sumuww_pq.c
  third_party/mldsa/mldsa_native.c
  third_party/mlkem/mlkem_native.c)
target_include_directories(sumuww_pq PRIVATE third_party/mldsa third_party/mlkem)
target_compile_definitions(sumuww_pq PRIVATE
  MLD_CONFIG_PARAMETER_SET=65 MLD_CONFIG_NAMESPACE_PREFIX=smw_mldsa65
  MLD_CONFIG_NO_RANDOMIZED_API
  MLK_CONFIG_PARAMETER_SET=768 MLK_CONFIG_NAMESPACE_PREFIX=smw_mlkem768
  MLK_CONFIG_NO_RANDOMIZED_API)
set_target_properties(sumuww_pq PROPERTIES C_VISIBILITY_PRESET hidden)
if(ANDROID)
  target_link_options(sumuww_pq PRIVATE -Wl,-z,max-page-size=16384 -Wl,-z,common-page-size=16384)
endif()
option(SUMUWW_PQ_TESTS "Build test-only executable with public KAT vectors" OFF)
if(SUMUWW_PQ_TESTS)
  add_executable(sumuww_pq_kat kat.c)
  target_link_libraries(sumuww_pq_kat PRIVATE sumuww_pq)
endif()
