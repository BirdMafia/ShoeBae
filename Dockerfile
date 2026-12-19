# ShoeBae: small production image. Data (SQLite, uploads, secret key) lives in /data.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    SHOEBAE_DATA_DIR=/data DJANGO_SETTINGS_MODULE=config.settings
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt "gunicorn==27.0.1" "psycopg[binary]==3.3.10"

COPY manage.py ./
COPY config ./config
COPY accounts ./accounts
COPY tracker ./tracker
COPY templates ./templates
COPY docker/entrypoint.sh /entrypoint.sh

RUN SHOEBAE_DATA_DIR=/tmp/build SHOEBAE_SECRET_KEY=build-only python manage.py collectstatic --noinput \
    && rm -rf /tmp/build \
    && useradd --create-home --uid 10001 shoebae && mkdir /data && chown shoebae /data \
    && chmod +x /entrypoint.sh
USER shoebae
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/manifest.webmanifest').status==200 else 1)"
ENTRYPOINT ["/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-"]
