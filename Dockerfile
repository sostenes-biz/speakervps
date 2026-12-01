FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/models

# Pick up Debian security fixes newer than the base image
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir -r requirements.txt -c constraints.txt \
 && pip uninstall -y setuptools wheel pip \
 && rm -rf /usr/local/lib/python3.12/ensurepip/_bundled \
 && useradd --system --uid 10001 --home /srv app \
 && mkdir -p /models /data && chown app /models /data

COPY app ./app
# Proxies whose X-Forwarded-For is trusted (uvicorn reads FORWARDED_ALLOW_IPS); set by install.sh
ENV FORWARDED_ALLOW_IPS=127.0.0.1
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=300s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--no-server-header", "--proxy-headers", \
     "--limit-concurrency", "64", "--timeout-keep-alive", "5"]
