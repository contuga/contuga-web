#!/bin/sh

echo "Removing existing static files"
rm -rf static/

echo "Collecting static files"
python3 manage.py collectstatic --noinput

echo "Applying database migrations"
python3 manage.py migrate
python3 manage.py createcachetable

echo "Compiling translations"
python3 ./manage.py compilemessages

echo "Starting server"
gunicorn contuga.wsgi:application -w 2 --threads 4 -b :8000 --timeout 60 --access-logfile "-"
# uwsgi --http :8000 --module contuga.wsgi
