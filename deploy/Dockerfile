FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ENVIRONMENT=production HOME=/tmp
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt
COPY app/ /srv/app/
COPY dist/ /frontend/dist/
RUN mkdir -m 700 storage && chown 65534:65534 storage
USER 65534:65534
CMD ["python","-m","uvicorn","app.studio.hosted:application","--factory","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers","--limit-concurrency","48"]
