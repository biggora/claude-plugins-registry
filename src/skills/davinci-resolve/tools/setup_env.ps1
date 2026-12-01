# Recreate the isolated Python environment used by the Resolve tools (OpenCV, numpy, Pillow, pycairo, scipy).
# Location: C:\Users\biggora\.claude\tools\resolve-env   (outside the repository; ~250 MB)
#   powershell -NoProfile -File setup_env.ps1
# Run scripts with:  C:\Users\biggora\.claude\tools\resolve-env\Scripts\python.exe -I script.py
$ErrorActionPreference = "Stop"
$uv = "$env:USERPROFILE\.local\bin\uv.exe"
$root = "$env:USERPROFILE\.claude\tools"
$env:UV_PYTHON_INSTALL_DIR = "$root\python"
& $uv python install 3.12
$base = (Get-ChildItem "$root\python" -Recurse -Filter python.exe | Where-Object { $_.FullName -match "cpython-3.12" } | Select-Object -First 1).FullName
& $uv venv "$root\resolve-env" --python $base
& $uv pip install --python "$root\resolve-env\Scripts\python.exe" opencv-python-headless numpy pillow pycairo scipy
& "$root\resolve-env\Scripts\python.exe" -I -c "import cv2, numpy, cairo, PIL, scipy; print('env ok', cv2.__version__)"
