# The image of a factory's container (ADR-042): third-party tools at fixed versions, the start program, and no
# credential. The factory itself is not here: it stays installed in the project's clone. `factory-sandbox image` builds
# it; a project adds its own toolchain in an image FROM this one.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS system
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates curl git iproute2 iptables jq less openssh-client openssh-server openssl procps python3 \
        python3-venv python3-yaml socat unzip util-linux \
    && curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc \
    && echo 'deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable' \
        > /etc/apt/sources.list.d/docker.list \
    && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        docker-ce=5:29.9.2-1~ubuntu.24.04~noble docker-ce-cli=5:29.9.2-1~ubuntu.24.04~noble \
        containerd.io=2.4.3-1~ubuntu.24.04~noble docker-buildx-plugin=0.39.1-1~ubuntu.24.04~noble \
        docker-compose-plugin=5.8.1-1~ubuntu.24.04~noble \
    && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_*

FROM system AS tools
ADD --checksum=sha256:976150a14d490c94b243ea2e1a7eb2dfb67f12e36b182db90936f6728e6aecf4 \
    https://github.com/herdrdev/herdr/releases/download/v0.8.2/herdr-linux-x86_64 /usr/local/bin/herdr
ADD --checksum=sha256:9e7bc1217986edbf40c013fa89b41bced3b8befd427bace736d0aa74415108e9 \
    https://github.com/can1357/oh-my-pi/releases/download/v19.8.9/omp-linux-x64 /usr/local/bin/omp
ADD --checksum=sha256:90de4f327e39b750d9592f5c5254b398f43b5dbc6faa91dc688b7006966ed7e5 \
    https://downloads.claude.ai/claude-code-releases/2.1.354/linux-x64/claude /usr/local/bin/claude
ADD --checksum=sha256:bf8ccbfb2b0b80159e0f9a6d15c55317add8077534dbc6130a3edb52fccb395c \
    https://github.com/oven-sh/bun/releases/download/bun-v1.4.4/bun-linux-x64.zip /tmp/bun.zip
ADD --checksum=sha256:9bca2d1c16825f109907a23307628a2f0698fbf99662b73a5cf0b020293072b8 \
    https://github.com/cli/cli/releases/download/v2.101.0/gh_2.101.0_linux_amd64.tar.gz /tmp/gh.tar.gz
RUN unzip -q -j /tmp/bun.zip bun-linux-x64/bun -d /usr/local/bin \
    && tar -xzf /tmp/gh.tar.gz -C /usr/local/bin --strip-components=2 gh_2.101.0_linux_amd64/bin/gh \
    && chown root:root /usr/local/bin/* && chmod 755 /usr/local/bin/*

FROM system
COPY --from=tools /usr/local/bin/ /usr/local/bin/
# The inner Docker keeps its data on overlay2: on the containerd snapshotter a new container would lose it
# (nestybox/sysbox#1021).
RUN userdel -r ubuntu 2>/dev/null; useradd -m -d /factory/home -s /bin/bash -G docker factory \
    && mkdir -p /etc/docker \
    && echo '{"storage-driver": "overlay2", "features": {"containerd-snapshotter": false}}' > /etc/docker/daemon.json
# A lane starts only through software-factory-lane, so Herdr must not resume agents by itself.
RUN install -d -o factory -g factory /factory/home/.config /factory/home/.config/herdr \
    && printf '[session]\nresume_agents_on_restore = false\n\n[update]\nversion_check = false\n' \
        > /factory/home/.config/herdr/config.toml \
    && chown factory:factory /factory/home/.config/herdr/config.toml
COPY sandbox/factory-start /usr/local/sbin/factory-start
COPY sandbox/close_panes.py /usr/local/lib/factory-start/close_panes.py
COPY factorylib /usr/local/lib/factory-start/factorylib
EXPOSE 22
ENTRYPOINT ["/usr/local/sbin/factory-start"]
