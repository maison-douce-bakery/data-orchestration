FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

# openlineage-dbt needs openlineage-sql, which has no musl wheel on PyPI: build it here. Keep the pin equal to openlineage-dbt.
FROM rust:1-alpine@sha256:18f976945a72e7862f00f6aa3b3c96e4abb0db4316dbb098498b0eb1b936c915 AS sqlwheel
RUN apk add --no-cache python3 py3-pip build-base maturin \
    && pip wheel --no-deps -w /wheels openlineage-sql==1.55.0

FROM ghcr.io/dagucloud/dagu:2.28.1-alpine@sha256:0f326b647a533f0c7961a02e2e2081c3661972d8eff0dc170ad357cde9587b34

# The image holds only tools: DAGs come from Git Sync and the dbt project is cloned at run time.
# dbt does not support the base image's Python 3.14, so uv installs a pinned Python 3.12 for it.
# The weather pipeline gets its own venv (/opt/dlt, same Python); DAGs call /opt/dlt/bin/python directly.
# Installs run as root; the base entrypoint drops to the dagu user at start.
# openssl is upgraded to the patched Alpine build (ECR scan findings on 3.5.9-r0); drop it once the base image ships it.
RUN apk add --no-cache git libgcc && apk upgrade --no-cache libcrypto3 libssl3
COPY --from=uv /uv /usr/local/bin/uv
COPY requirements.txt requirements-load.txt /tmp/
COPY --from=sqlwheel /wheels /tmp/wheels
RUN UV_PYTHON_INSTALL_DIR=/opt/python uv venv --python 3.12.16 --no-config /opt/dbt \
    && uv pip install --python /opt/dbt/bin/python --no-cache --find-links /tmp/wheels -r /tmp/requirements.txt \
    && UV_PYTHON_INSTALL_DIR=/opt/python uv venv --python 3.12.16 --no-config /opt/dlt \
    && uv pip install --python /opt/dlt/bin/python --no-cache -r /tmp/requirements-load.txt \
    && rm -rf /tmp/wheels /tmp/requirements.txt /tmp/requirements-load.txt /usr/local/bin/uv \
    && ln -s /opt/dbt/bin/dbt /usr/local/bin/dbt

# Called by the init and exit handlers of every DAG.
COPY lineage/ /opt/lineage/

ENV PATH="/opt/dbt/bin:${PATH}" \
    DBT_TARGET_PATH=/tmp/dbt/target \
    DBT_LOG_PATH=/tmp/dbt/logs \
    DBT_SEND_ANONYMOUS_USAGE_STATS=false
