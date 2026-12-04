# Wiresploit Node dev container.
#
# Builds and tests the Node on any x86-64 laptop, cross-compiles the Pi 5
# binaries, and builds the docs. The Debian release must match the Pi's
# Raspberry Pi OS release, so the arm64 libraries it links against are the ones
# on the Pi: libzip.so.5 on Trixie (Debian 13), libzip.so.4 on Bookworm. Check
# the Pi with `grep VERSION_CODENAME /etc/os-release`. For a Bookworm Pi, build
# with --build-arg DEBIAN_RELEASE=bookworm.
#
# The image is always linux/amd64. On an ARM64 machine (Apple Silicon, an
# arm64 Linux laptop) Docker runs it under emulation: slower, same results.
# A native arm64 image would need a second package set (no cross compiler),
# so one well-tested image was chosen over two.
#
# Build (from the repo root, which is the build context). Pass your own uid
# and gid, so the "dev" user in the image is you:
#   docker build -f node/docker/Dockerfile -t wiresploit-node-dev \
#       --build-arg USER_UID="$(id -u)" --build-arg USER_GID="$(id -g)" .
#
# Use from a terminal (repo mounted at /work; no --user needed, files you
# create stay yours):
#   docker run --rm -it -v "$PWD:/work" wiresploit-node-dev node/scripts/test.sh all
#
# To deploy to a Pi from the container, also pass your ssh agent socket, so
# your keys stay on your machine and never enter the image or the repo:
#   docker run --rm -it -v "$PWD:/work" \
#       -v "$SSH_AUTH_SOCK:/ssh-agent" -e SSH_AUTH_SOCK=/ssh-agent \
#       wiresploit-node-dev node/scripts/deploy_to_pi.sh
# (Docker Desktop on macOS: use /run/host-services/ssh-auth.sock as the source.)
#
# VS Code: "Reopen in Container" uses .devcontainer/node/devcontainer.json and
# matches the uid by itself (updateRemoteUserUID).
ARG DEBIAN_RELEASE=trixie
FROM --platform=linux/amd64 debian:${DEBIAN_RELEASE}

# Pinned upstream sources, so every build is the same.
# pico-sdk 2.2.0: only tools/pioasm is used (a build-time tool, runs natively).
ARG PICO_SDK_COMMIT=a1438dff1d38bd9c65dbd693f0e5db4b9ae91779
ARG PIOASM_VERSION_STRING=2.2.0
# raspberrypi/utils: only piolib is used (cross-built for the Pi, static).
ARG RPI_UTILS_COMMIT=cf42db188fda72ecf2bd46b9acd5c114b6cc6fb9
# The non-root user. Terminal users build with their own uid/gid (see the top);
# VS Code rewrites the uid to match (updateRemoteUserUID).
ARG USER_NAME=dev
ARG USER_UID=1000
ARG USER_GID=1000

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    WIRESPLOIT_DEV_CONTAINER=1

# Keep this package list in sync with node/scripts/setup_host.sh.
RUN dpkg --add-architecture arm64 \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        crossbuild-essential-arm64 \
        cmake \
        pkg-config \
        libzip-dev \
        libzip-dev:arm64 \
        python3 \
        python3-venv \
        sigrok-cli \
        doxygen \
        shellcheck \
        whiptail \
        git \
        rsync \
        openssh-client \
        file \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# The toolchain file is shared with node/scripts/build_pi.sh.
COPY node/capture/cmake/aarch64-linux-gnu.cmake /opt/cmake/aarch64-linux-gnu.cmake

# pioasm, built natively from a sparse, shallow pico-sdk checkout.
RUN git init -q /tmp/pico-sdk \
    && cd /tmp/pico-sdk \
    && git remote add origin https://github.com/raspberrypi/pico-sdk \
    && git sparse-checkout set tools/pioasm \
    && git fetch -q --depth 1 --filter=blob:none origin "${PICO_SDK_COMMIT}" \
    && git checkout -q FETCH_HEAD \
    && cmake -S tools/pioasm -B build -DCMAKE_BUILD_TYPE=Release \
        -DPIOASM_VERSION_STRING="${PIOASM_VERSION_STRING}" \
    && cmake --build build -j"$(nproc)" \
    && install -m 0755 build/pioasm /usr/local/bin/pioasm \
    && cd / && rm -rf /tmp/pico-sdk

# piolib, cross-built for aarch64 as a static library into /opt/arm64-prefix,
# so the Pi only needs libzip (libzip5 on Trixie) at runtime. Only the library target is built:
# some piolib examples need pinctrl's gpiolib.h, which this checkout leaves out.
RUN git init -q /tmp/rpi-utils \
    && cd /tmp/rpi-utils \
    && git remote add origin https://github.com/raspberrypi/utils \
    && git sparse-checkout set piolib \
    && git fetch -q --depth 1 --filter=blob:none origin "${RPI_UTILS_COMMIT}" \
    && git checkout -q FETCH_HEAD \
    && cmake -S piolib -B build -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_TOOLCHAIN_FILE=/opt/cmake/aarch64-linux-gnu.cmake \
        -DCMAKE_INSTALL_PREFIX=/opt/arm64-prefix \
        -DBUILD_SHARED_LIBS=OFF \
    && cmake --build build --target pio -j"$(nproc)" \
    && cmake --install build --component piolib \
    && file /opt/arm64-prefix/lib/libpio.a | grep -q 'ar archive' \
    && cd / && rm -rf /tmp/rpi-utils \
    && printf 'pico-sdk %s (pioasm %s)\nraspberrypi/utils %s (piolib)\n' \
        "${PICO_SDK_COMMIT}" "${PIOASM_VERSION_STRING}" "${RPI_UTILS_COMMIT}" \
        > /opt/toolchain-versions.txt

# Python tools: docs, tests, formatting, and the web_ui's Flask.
COPY requirements-docs.txt /opt/requirements/requirements-docs.txt
COPY node/docker/requirements-dev.txt /opt/requirements/requirements-dev.txt
COPY node/capture/tools/web_ui/requirements.txt /opt/requirements/requirements-web-ui.txt
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir \
        -r /opt/requirements/requirements-docs.txt \
        -r /opt/requirements/requirements-dev.txt \
        -r /opt/requirements/requirements-web-ui.txt
ENV PATH=/opt/venv/bin:$PATH \
    PI5LA_ARM64_PREFIX=/opt/arm64-prefix

# The gid may already exist in Debian (macOS's staff group is 20, Debian's
# "dialout"): then "dev" simply joins that group. --non-unique lets "dev" share
# a uid that a Debian system account already has.
RUN if ! getent group "${USER_GID}" >/dev/null; then \
        groupadd --gid "${USER_GID}" "${USER_NAME}"; \
    fi \
    && useradd --create-home --non-unique --uid "${USER_UID}" --gid "${USER_GID}" \
        --shell /bin/bash "${USER_NAME}" \
    && git config --system --add safe.directory /work

WORKDIR /work
USER ${USER_NAME}
CMD ["bash"]
