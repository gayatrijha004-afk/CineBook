FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN SECRET_KEY=build-only python manage.py collectstatic --noinput
CMD sh -c "python manage.py migrate --noinput && python manage.py seed_demo && python manage.py import_tmdb && gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3"