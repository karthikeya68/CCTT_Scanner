Write-Host "=== CCTV Scan Desktop Installer Compilation ===" -ForegroundColor Green

# 1. Install pywebview & pyinstaller dependencies
Write-Host "Step 1: Installing/Updating webview and pyinstaller libraries..." -ForegroundColor Yellow
python -m pip install --upgrade pip
python -m pip install pywebview pyinstaller

# 2. Compile into single standalone executable using PyInstaller
Write-Host "Step 2: Compiling CCTV Scan into single standalone Windows executable..." -ForegroundColor Yellow
# Note: On Windows, pyinstaller uses ';' to separate path mappings in --add-data.
python -m PyInstaller --clean --noconfirm --onefile --windowed `
    --add-data "index.html;." `
    --add-data "react.production.min.js;." `
    --add-data "react-dom.production.min.js;." `
    --add-data "babel.min.js;." `
    --add-data "xlsx.full.min.js;." `
    --add-data "jspdf.umd.min.js;." `
    --add-data "tailwindcss.js;." `
    --name "appV9" desktop_app.py

# 3. Report Status
if ($LASTEXITCODE -eq 0) {
    Write-Host "=== BUILD SUCCESS ===" -ForegroundColor Green
    Write-Host "CCTV Scan has compiled successfully!" -ForegroundColor Green
    Write-Host "Your single-file portable Windows executable is ready at: dist\appV9.exe" -ForegroundColor Green
    Copy-Item "dist\appV9.exe" "appV9.exe" -Force
    Write-Host "Executable copied to root folder as appV9.exe" -ForegroundColor Green
} else {
    Write-Host "=== BUILD FAILURE ===" -ForegroundColor Red
    Write-Host "PyInstaller compilation failed. Check console error outputs." -ForegroundColor Red
}
