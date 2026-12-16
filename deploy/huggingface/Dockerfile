# Stambh3D on a Hugging Face Docker Space: the Rust solver, the viewer and the API in one image.
# deploy.sh copies this file to the root of the Space, next to engine/, core/, viewer/ and samples/.

# 1. The Rust analysis kernel, as a wheel for the same Python the app runs on.
FROM python:3.14-slim AS core
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates build-essential \
 && rm -rf /var/lib/apt/lists/*
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable
# use the stable toolchain as installed; core/rust-toolchain.toml would also fetch clippy and rustfmt
ENV PATH=/root/.cargo/bin:$PATH RUSTUP_TOOLCHAIN=stable
RUN pip install --no-cache-dir "maturin>=1.7,<2"
WORKDIR /src/core
COPY core/Cargo.toml core/Cargo.lock ./
COPY core/crates ./crates
RUN maturin build --release --locked -m crates/p2s-py/Cargo.toml -o /wheels

# 2. The viewer.
FROM node:22-slim AS viewer
WORKDIR /src/viewer
COPY viewer/package.json viewer/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY viewer/ ./
RUN npm run build

# 3. The app. Spaces run the container as user 1000.
FROM python:3.14-slim
RUN useradd -m -u 1000 user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    P2S_SOLVER=rust
WORKDIR /home/user/app
COPY --from=core /wheels /tmp/wheels
COPY engine ./engine
COPY samples ./samples
COPY --from=viewer /src/viewer/dist ./viewer/dist
# editable, so the engine finds samples/, viewer/dist and its job folders beside it
RUN pip install --no-cache-dir /tmp/wheels/*.whl -e ./engine \
 && rm -rf /tmp/wheels \
 && python -c "import p2s_core" \
 && mkdir -p jobs projects \
 && chown -R user:user /home/user/app
USER user
EXPOSE 7860
# Saved projects survive a restart only on persistent storage (/data); without it they live in the container.
CMD ["sh", "-c", "if [ -d /data ] && [ -w /data ]; then export P2S_PROJECTS=/data/projects; fi; exec python -m p2s serve --host 0.0.0.0 --port 7860"]
