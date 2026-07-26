$ErrorActionPreference = "Stop"
python -m pip install -r requirements.txt
pyinstaller --noconfirm --onefile --windowed --name midi-drum-splitter main.py
