[app]
title = Everend Utensils
project_dir = .
input_file = main.py
exec_directory = build
icon = resources/branding/everend-utensils.ico

[python]
python_path = .venv/Scripts/python.exe
packages = PySide6,pypdf,fitz,reportlab,pdf2docx,PIL,img2pdf,openai-whisper,pydub,audioop,pyperclip,imageio_ffmpeg,yt_dlp

[qt]
modules = Core,Gui,Widgets

[nuitka]
mode = standalone
extra_args = --assume-yes-for-downloads
