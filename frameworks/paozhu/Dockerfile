# paozhu — HttpArena entry
#
# A build stage fetches the pinned upstream framework source and compiles the
# app, then a runtime stage whose CMD is the server. paozhu is not a
# linkable library: the application *is* a paozhu project, so its build graph
# comes from the pinned src/CMakeLists.txt — a snapshot of the upstream file
# with ENABLE_BENCHMARK=ON and the foreground main_docker.cpp entry baked in.

# Base images are build-arg overridable; defaults are ubuntu:26.04 (resolute
# LTS). There is no official ubuntu:<release>-slim tag, so both stages use the
# same image — that also keeps glibc identical between build and runtime, which
# is the hard constraint for any other swap (runtime glibc must be >= build
# glibc; musl/alpine is not supported: package names and the linked libstdc++
# ABI all differ). Package notes for ubuntu: libssl runtime is libssl3t64 here
# (t64 transition; Debian calls it libssl3), and apt sources use the deb822
# /etc/apt/sources.list.d/ubuntu.sources format.
#   docker build --build-arg BUILD_BASE=debian:bookworm --build-arg RUNTIME_BASE=debian:bookworm-slim ...
#   docker build --build-arg BUILD_BASE=ubuntu:24.04 --build-arg RUNTIME_BASE=ubuntu:24.04 ...
ARG BUILD_BASE=ubuntu:26.04
ARG RUNTIME_BASE=ubuntu:26.04
FROM ${BUILD_BASE} AS build

# Optional apt mirror for networks where the default mirrors are slow; empty
# keeps the distro default, e.g. --build-arg APT_MIRROR=mirrors.aliyun.com
# (Ubuntu mirrors expose the pool as <mirror>/ubuntu, Debian as <mirror>/debian).
ARG APT_MIRROR=""
RUN if [ -n "$APT_MIRROR" ]; then \
        find /etc/apt \( -name '*.sources' -o -name 'sources.list' \) -type f | \
            xargs -r sed -i -e "s|deb.debian.org/debian|${APT_MIRROR}/debian|g" \
                            -e "s|http://archive.ubuntu.com/ubuntu|${APT_MIRROR}/ubuntu|g" \
                            -e "s|https://archive.ubuntu.com/ubuntu|${APT_MIRROR}/ubuntu|g" \
                            -e "s|http://security.ubuntu.com/ubuntu|${APT_MIRROR}/ubuntu|g" \
                            -e "s|https://security.ubuntu.com/ubuntu|${APT_MIRROR}/ubuntu|g"; \
    fi

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        cmake \
        curl \
        ca-certificates \
        unzip \
        libssl-dev \
        zlib1g-dev \
        libbrotli-dev \
    && rm -rf /var/lib/apt/lists/*

# Pinned so mini_project.sh, the controller generator and the CMake entry point
# stay in sync with the scaffold this entry was written against.
ARG PAOZHU_REF=33f48f2ecd0a9501b70573c9c80135d4cc264868
WORKDIR /paozhu
# Prefer a source archive shipped in the build context (offline / slow-GitHub
# environments); otherwise fetch the pinned revision from codeload. The direct
# codeload URL avoids github.com's /archive/ 302, which some networks block.
COPY . /ctx/
RUN if [ -f /ctx/vendor/paozhu-src.tar.gz ]; then \
        tar --strip-components=1 -xzf /ctx/vendor/paozhu-src.tar.gz; \
    else \
        curl -LSs "https://codeload.github.com/hggq/paozhu/tar.gz/${PAOZHU_REF}" | \
            tar --strip-components=1 -xz; \
    fi

# Upstream's clean-project initializer empties the ORM/view/demo layers and
# leaves only the framework core; paozhu_pre (run by CMake at build time)
# regenerates the router table from controller/src/*.cpp. The pinned copy in
# src/ carries one fix (still needed at 71305087): its Step 2 aborts under
# `set -e` when `grep -c` finds no RBAC markers in the stripped entry points.
COPY src/mini_project.sh /paozhu/mini_project.sh
RUN bash mini_project.sh && \
    rm -f controller/src/*.cpp && \
    unzip -q -o asio.zip

COPY src/controller/ /paozhu/controller/
# The /fortunes body is a paozhu view template: `paozhu_cli view` below compiles
# it into viewsrc/ and registers key "techempower/fortunes". The template sits one
# level under view/ on purpose — templatefiletoframe_hcpp() derives the namespace
# from the path segments after viewsrc/ and drops the leading character of the
# first one, so a top-level view/fortunes.html would define
# http::view::iewsrc::view::fortunes while regviewmethod.hpp registers
# http::view::fortunes (and viewsrc.h declares it inside an anonymous namespace).
COPY src/view/ /paozhu/view/
# Pre-generated viewsrc artifacts — paozhu_cli view is intentionally skipped
# during CI build because src/view/ carries legacy .html templates that would
# regenerate view_param-style signatures incompatible with db.cpp's new
# void(std::string&, std::vector<fortune_row>&) call sites.
# 预生成的 viewsrc 产物——跳过 paozhu_cli view 自动生成，
# 因为 src/view/ 里的旧 .html 模板会生成 view_param 风格签名，
# 与 db.cpp 里新的 void(std::string&, std::vector<fortune_row>&) 调用不匹配。
COPY src/viewsrc/ /paozhu/viewsrc/
# The /json and /async-db bodies are paozhu JSON reflection types; the build
# below runs paozhu_cli json to generate their json_encode / json_decode.
COPY src/libs/types/arena_json.h /paozhu/libs/types/arena_json.h
COPY src/libs/types/arena_json_view.h /paozhu/libs/types/arena_json_view.h
COPY src/conf/ /paozhu/conf/

# WebSocket /ws echo comes from the pinned PAOZHU_REF source: it ships
# websockets/arena_ws_echo.hpp and the is_binary flag in vendor/httpserver.
# src/mini_project.sh registers key "ws" and keeps that handler while emptying
# the demo directories, so no framework files are copied over the source tree.

# A macOS-created build context can carry AppleDouble ._* sidecars. CMake globs
# every .cpp under controller/src, so ._arena.cpp would be compiled as C++.
RUN find /paozhu/controller /paozhu/conf /paozhu/view -type f -name '._*' -delete && \
    find /paozhu/controller /paozhu/conf /paozhu/view -type f -name '.DS_Store' -delete

# src/CMakeLists.txt already defaults ENABLE_BENCHMARK to ON and compiles
# startup/main_docker.cpp in every config, so no build-time patching is needed.
COPY src/CMakeLists.txt /paozhu/CMakeLists.txt
# The foreground entry itself is pinned too: it resolves argv[1] to the single
# conf file and installs the SIGTERM handler.
COPY src/startup/main_docker.cpp /paozhu/startup/main_docker.cpp
# Benchmark-specific HTTP/2 send-ring parameters (32 slots / 24 backpressure / 24 feed).
# Override the upstream header so these macros are actually compiled in. Requires the
# matching 32-slot http2_ring_queue.h/.cpp in the source tree: upstream 49e4b815 hardcodes
# a 16-slot ring, and this header alone cannot change its capacity.
COPY cost_define.h /paozhu/common/cost_define.h
# paozhu_cli json is paozhu's JSON reflection generator: it scans libs/ for
# annotated structs, writes <header>_jsonreflect.cpp beside each one and
# regenerates common/json_reflect_headers.h. paozhu_cli view compiles view/
# templates into viewsrc/view/*.cpp and rewrites the two registration headers
# under viewsrc/include/. Non-interactive: `view` parses every changed template
# (the interactive picker is `paozhu_cli` with no subcommand). The server build
# after them picks the new sources up through CMake's CONFIGURE_DEPENDS globs.
RUN cmake -B build -S . \
      -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=ON \
      -DCMAKE_CXX_FLAGS="-O3 -march=native" && \
    cmake --build build --target paozhu_cli -j"$(nproc)" && \
    ./bin/paozhu_cli json && \
    test -f libs/types/arena_json_jsonreflect.cpp && \
    # paozhu_cli view skipped — pre-generated src/viewsrc/ is copied in above.
    # src/view/ carries legacy .html templates that would regenerate
    # view_param-style signatures incompatible with the new db.cpp calls.
    cmake --build build -j"$(nproc)"

FROM ${RUNTIME_BASE}

# ARGs are stage-scoped: re-declare so the mirror rewrite below sees the value.
ARG APT_MIRROR=""
# Mirror the same rewrite in the runtime stage, otherwise apt here still hits
# archive.ubuntu.com even when the build stage used APT_MIRROR.
RUN if [ -n "$APT_MIRROR" ]; then \
        find /etc/apt \( -name '*.sources' -o -name 'sources.list' \) -type f | \
            xargs -r sed -i -e "s|deb.debian.org/debian|${APT_MIRROR}/debian|g" \
                            -e "s|http://archive.ubuntu.com/ubuntu|${APT_MIRROR}/ubuntu|g" \
                            -e "s|https://archive.ubuntu.com/ubuntu|${APT_MIRROR}/ubuntu|g" \
                            -e "s|http://security.ubuntu.com/ubuntu|${APT_MIRROR}/ubuntu|g" \
                            -e "s|https://security.ubuntu.com/ubuntu|${APT_MIRROR}/ubuntu|g"; \
    fi

RUN apt-get update && apt-get install -y --no-install-recommends \
        libssl3t64 \
        zlib1g \
        libbrotli1 \
        libstdc++6 \
        ca-certificates \
        curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=build /paozhu/bin/paozhu /server
# httpserver::run() prefers <cwd>/conf/server.conf. The single instance loads
# this file and owns all four configured listeners.
COPY --from=build /paozhu/conf/server.conf    /app/conf/server.conf
COPY --from=build /paozhu/conf/dh4096.pem     /app/conf/dh4096.pem
COPY src/conf/openssl.cnf /app/conf/openssl.cnf
# Rendered by entrypoint.sh into /app/conf/orm.conf when the harness injects
# DATABASE_URL. Kept as .tpl so startup_orm_init() never sees the placeholders.
COPY src/conf/orm.conf /app/conf/orm.conf.tpl
COPY src/entrypoint.sh /entrypoint.sh

RUN mkdir -p /app/www/default /app/module/view /app/module/controller \
             /app/models /app/orm /app/view /app/temp /app/log /app/cache \
             /app/plugins /app/libs && \
    printf 'Hello World! Paozhu\n' > /app/www/default/index.html && \
    chmod +x /entrypoint.sh

# Keeps the harness' RSA-2048 certificate while refusing TLS < 1.2 and the
# weak cipher families the TLS quality probe asks about.
ENV OPENSSL_CONF=/app/conf/openssl.cnf
EXPOSE 8080 8081 8082 8443
ENTRYPOINT ["/entrypoint.sh"]
