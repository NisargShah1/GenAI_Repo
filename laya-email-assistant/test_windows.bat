@echo off
call .venv\Scripts\activate.bat
pip install -r requirements-dev.txt
python -m pytest -q
pause
