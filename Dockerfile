FROM clamav/clamav:1.5.5-debian13-slim

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-venv qpdf tesseract-ocr-eng tesseract-ocr \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/project0
ENV PATH="/opt/project0/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src
WORKDIR /app
COPY requirements-runtime.txt ./
RUN pip install --no-cache-dir --only-binary=:all: -r requirements-runtime.txt \
    && mkdir -p /work /inputs \
    && chown 10001:10001 /work \
    && chmod -R a+rX /var/lib/clamav
COPY src ./src
COPY tests ./tests
USER 10001:10001
HEALTHCHECK NONE
ENTRYPOINT ["python", "-m", "review_pipeline"]
