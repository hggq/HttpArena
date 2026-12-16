FROM ghcr.io/sean3z/crocket-toolchain:gcc-16.2 AS build
COPY CMakeLists.txt main.cpp /src/
WORKDIR /src
RUN cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
 && cmake --build build --target server \
 && install -m755 build/server /usr/local/bin/server

FROM ubuntu:26.04
RUN apt-get update && apt-get install -y --no-install-recommends \
      libssl3t64 zlib1g ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /opt/gcc-16.2/runtime/ /opt/gcc-16.2/lib64/
COPY --from=build /usr/local/bin/server /usr/local/bin/server
ENV CROCKET_MAX_CONNECTIONS=1048576 \
    CROCKET_MAX_IN_FLIGHT=65536
EXPOSE 8080
CMD ["server"]
