# Build tools only. No source or credentials in the build context.
FROM node:22-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libc6-dev python3-pil fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*
