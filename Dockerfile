FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data PORT=8080 TZ=Europe/Berlin
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache --python /usr/local/bin/python3
COPY app app
# Unraid legt appdata-Ordner für nobody:users an
RUN mkdir /data && chown 99:100 /data
USER 99:100
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s --start-period=15s CMD ["/srv/.venv/bin/python", "-c", "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/api/gesund',timeout=4)"]
CMD ["/srv/.venv/bin/python", "-m", "app.main"]
