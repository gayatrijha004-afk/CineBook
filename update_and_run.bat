@echo off
REM One-click setup for Windows: updates packages, fixes the database, loads demo data, starts the site.
cd /d "%~dp0"
if exist .venv\Scripts\activate.bat (call .venv\Scripts\activate.bat) else (call venv\Scripts\activate.bat)
pip install -r requirements.txt
python manage.py makemigrations booking
python manage.py migrate
python manage.py seed_demo
python manage.py import_tmdb --sync
echo.
echo Open http://127.0.0.1:8000/  (Ctrl+C to stop)
python manage.py runserver
