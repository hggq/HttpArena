cmake_minimum_required(VERSION 3.28)
project(httparena_crocket CXX)

include(FetchContent)
FetchContent_Declare(crocket
  GIT_REPOSITORY https://github.com/sean3z/crocket.git
  GIT_TAG 00383e6450e9b06e6f6e0281e88f219bcd995b0d) # 0.5.3
FetchContent_MakeAvailable(crocket)

add_executable(server main.cpp)
target_link_libraries(server PRIVATE crocket::crocket)
