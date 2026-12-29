FROM python:3.12-slim-bookworm AS base
ARG PIP_INDEX_URL=https://pypi.org/simple
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=180 HOME=/tmp OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
    XDG_CACHE_HOME=/tmp MPLCONFIGDIR=/tmp/mpl
WORKDIR /srv
RUN groupadd --gid 10001 factory && useradd --no-create-home --uid 10001 --gid 10001 factory \
    && mkdir /run/factory /store && chown factory:factory /run/factory /store

FROM base AS api
COPY api.txt ./
RUN pip install --no-cache-dir --retries 5 --only-binary=:all: -r api.txt
COPY app/__init__.py app/config.py app/connections.py app/session_keys.py app/model_checks.py app/model_identity.py app/backoff.py app/diagnostics.py app/failure_store.py app/hanger.py app/llm.py app/loads.py app/main.py app/pipeline.py app/provider.py app/sse.py app/store.py app/units.py app/strength.py app/wire.py ./app/
COPY app/references.py app/sketch.py app/plans.py app/materials.py app/gateway.py app/probe.py ./app/
RUN chmod 0755 app && chmod 0644 app/*.py
USER factory
RUN python -c 'import app.main'
ENV DATA_DIR=/store KERNEL_SOCKET=/run/factory/cad.sock
EXPOSE 8100
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8100", "--no-access-log"]

FROM base AS kernel
RUN apt-get -o Acquire::Retries=4 update && apt-get -o Acquire::Retries=4 install -y --no-install-recommends \
    libseccomp2 libglu1-mesa libgl1 libxrender1 libxt6 libxi6 libxext6 libsm6 libgomp1 \
    libxinerama1 libxcursor1 libxft2 libxfixes3 libxrandr2 libfontconfig1 libx11-6 libice6 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir --retries 5 --only-binary=:all: -r requirements.txt \
    && python -c 'import gmsh,cadquery,scipy,trimesh,manifold3d,skfem,embreex'
COPY kernel.txt ./
RUN pip install --no-cache-dir --retries 5 --only-binary=:all: -r kernel.txt \
    && python -c 'import igl.copyleft.cgal'
# Keep the worker independent of web credentials, LLM clients and prompt updates.
COPY app/__init__.py app/audit.py app/geometry.py app/inspection.py app/kernel.py app/materials.py app/program.py app/sandbox.py app/stress.py app/units.py app/strength.py app/wire.py ./app/
RUN chmod 0755 app && chmod 0644 app/*.py
USER factory
RUN python -c 'import app.kernel'
ENV IGL_NUM_THREADS=1 KERNEL_SOCKET=/run/factory/cad.sock
CMD ["python", "-m", "app.kernel"]
