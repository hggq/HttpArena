FROM debian:bookworm-slim AS build

RUN apt-get -qq update && \
    apt-get -qy install --no-install-recommends build-essential pkg-config libssl-dev zlib1g-dev libdeflate-dev git ca-certificates && \
    rm -rf /var/lib/apt/lists/*

# The muro-http library (books, emitted C in c/generated and the C host) at a
# pinned commit. The generated C is committed, so the build needs a C compiler
# and OpenSSL, not the muro compiler.
ARG MURO_HTTP_REF=68ad3e3bb1e0caa45984c421cd451f1706fd7ced
RUN git init -q /src && cd /src && \
    git remote add origin https://github.com/murolang/muro-http.git && \
    git fetch -q --depth 1 origin ${MURO_HTTP_REF} && \
    git checkout -q FETCH_HEAD

# The endpoint handlers live in src/ in this folder: src/arena.c routes every
# benchmark endpoint, src/json_arena.c answers /json/{count}, and the
# static_serve, static_http and static_cache files answer /static/<name>.
# They replace the copies under examples/ in the checkout, so
# `make c/muro-arena` builds them with the library's own rules and flags.
COPY src/arena.c /src/examples/arena/arena.c
COPY src/json_arena.c src/json_arena.h /src/examples/json/
COPY src/static_serve.c src/static_serve.h src/static_http.c src/static_http.h src/static_cache.c src/static_cache.h /src/examples/static/

WORKDIR /src
RUN make OPT="-O3" c/muro-arena && \
    (ldd c/muro-arena | grep -q libdeflate && echo LIBDEFLATE-LINKED || echo LIBDEFLATE-NOT-LINKED)

FROM debian:bookworm-slim
RUN apt-get -qq update && apt-get -qy install --no-install-recommends libssl3 zlib1g libdeflate0 && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/c/muro-arena /server
EXPOSE 8080 8081 8082 8443
CMD ["/server"]
