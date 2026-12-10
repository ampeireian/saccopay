FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# OS libs: psycopg needs libpq, reportlab needs freetype
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev libfreetype6 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt /app/
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . /app/

# Collect static at build time so WhiteNoise has the manifest ready.
# A placeholder key lets collectstatic run without real secrets.
RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput || true

EXPOSE 8000

CMD ["gunicorn", "config.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "2", "--threads", "4", "--timeout", "60", \
     "--access-logfile", "-", "--error-logfile", "-"]
