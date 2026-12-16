FROM rust:1-trixie AS build
RUN apt-get update && apt-get install -y --no-install-recommends cmake && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# Build on the benchmark host, or a CPU with compatible instruction sets.
ENV RUSTFLAGS="-C target-cpu=native"
COPY Cargo.toml Cargo.lock ./
COPY db ./db
RUN mkdir src && echo "fn main() {}" > src/main.rs && cargo build --release --locked \
    && cargo clean --release -p httparena-honig && rm src/main.rs
COPY src ./src
COPY askama.toml ./
COPY spec/fortunes.html ./spec/
RUN cargo build --release --locked

FROM debian:trixie-slim
COPY --from=build /app/target/release/httparena-honig /server
EXPOSE 8080 8081 8082 8443
CMD ["/server"]
