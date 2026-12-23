# Crée dist\Givre\Givre.exe. Un dossier plutôt qu'un seul fichier : un .exe unique
# se décompresse dans C: à chaque lancement, ce qui échoue quand C: est plein.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m PyInstaller --noconfirm --clean --windowed --name Givre --icon givre/givre.ico --add-data "givre/ui;givre/ui" givre/__main__.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
