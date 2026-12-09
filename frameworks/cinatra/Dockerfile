FROM ubuntu:24.04 AS build
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates cmake ninja-build git g++-14 libssl-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends liburing-dev \
    && rm -rf /var/lib/apt/lists/*

ARG CINATRA_REF=bbfa86e35f075556ca0d6acfac8452c57000fa7b
WORKDIR /src/cinatra
RUN git init . \
    && git remote add origin https://github.com/qicosmos/cinatra.git \
    && git fetch --depth 1 origin ${CINATRA_REF} \
    && git checkout --detach FETCH_HEAD \
    && git submodule update --init --depth 1 iguana
RUN cmake -S benchmark/httparena -B build -G Ninja \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_CXX_COMPILER=g++-14 \
        -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=ON \
        -DHTTPARENA_X86_64_V3=ON \
        -DHTTPARENA_FILE_IO_URING=ON \
        -DHTTPARENA_LIBDEFLATE=ON \
        -DHTTPARENA_OPENSSL_SOCKET_BIO=ON \
        -DHTTPARENA_PICOTLS_TLS=ON \
        -DHTTPARENA_TLS_BUFFERING=OFF \
    && cmake --build build -j$(nproc) \
    && strip build/bin/httparena_server

FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends \
        libstdc++6 libssl3t64 zlib1g \
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends liburing2 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/cinatra/build/bin/httparena_server /server
EXPOSE 8080 8081
ENTRYPOINT ["/server"]
