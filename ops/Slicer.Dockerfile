# Independent acceptance tool; not part of the running service.
FROM python:3.12-slim-bookworm
RUN apt-get -o Acquire::Retries=4 update && \
    apt-get -o Acquire::Retries=4 install -y --no-install-recommends prusa-slicer \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /files
ENV HOME=/tmp LIBGL_ALWAYS_SOFTWARE=1
ENTRYPOINT ["/usr/bin/prusa-slicer"]
