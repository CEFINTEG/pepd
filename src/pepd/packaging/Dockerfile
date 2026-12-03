FROM almalinux:9.6

# package & uv
RUN dnf install -y python3 python3-pip procps-ng && \
    dnf clean all && \
    pip3 install --no-cache-dir uv

WORKDIR /build
COPY pyproject.toml ./
COPY src ./src
COPY config ./config
COPY packaging/pepd /opt/SVztn/bin/pepd

# uv => wheel => .venv
RUN uv build --wheel --out-dir /build/wheels && \
    uv venv /opt/SVztn/.venv && \
    uv pip install --python /opt/SVztn/.venv/bin/python /build/wheels/*.whl && \
    PY_VER=$(/opt/SVztn/.venv/bin/python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")') && \
    mkdir -p /opt/SVztn/.venv/lib/python${PY_VER}/config && \
    cp config/connexion.yaml /opt/SVztn/.venv/lib/python${PY_VER}/config/connexion.yaml && \
    mkdir -p /opt/SVztn/config /opt/SVztn/share /opt/SVztn/var /var/log/SVztn && \
    cp config/connexion.yaml /opt/SVztn/config/connexion.yaml && \
    cp config/pep-config.yaml /opt/SVztn/share/pep-config.yaml && \
    chmod 0755 /opt/SVztn/bin/pepd && \
    chmod 0750 /opt/SVztn/var && \
    rm -rf /build

WORKDIR /opt/SVztn
EXPOSE 18080

ENTRYPOINT ["/opt/SVztn/bin/pepd"]
CMD ["--config", "/opt/SVztn/share/pep-config.yaml"]
