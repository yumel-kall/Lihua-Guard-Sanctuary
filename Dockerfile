FROM rust:1-bookworm AS builder
WORKDIR /app

COPY Cargo.toml Cargo.lock ./
COPY apps ./apps
COPY crates ./crates

RUN cargo build --release -p lihua-guard

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=builder /app/target/release/lihua-guard /app/lihua-guard
COPY lib/onnxruntime /app/lib/onnxruntime
COPY models /app/models

ENV ORT_DYLIB_PATH=/app/lib/onnxruntime/lib/libonnxruntime.so
ENV LD_LIBRARY_PATH=/app/lib/onnxruntime/lib
ENV RUST_LOG=info

CMD ["/app/lihua-guard"]
