FROM --platform=linux/amd64 python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt pyproject.toml ./
COPY src ./src
RUN pip install -r requirements.txt \
    && pip install --no-deps -e .

COPY binaries/security_demo.c ./binaries/security_demo.c
RUN gcc -O0 -g -fno-pie -no-pie -fno-inline -fno-stack-protector \
    -o binaries/security_demo binaries/security_demo.c

COPY benchmarks ./benchmarks
COPY tests ./tests
COPY conftest.py README.md ./

CMD ["python", "src/check_installation.py"]
