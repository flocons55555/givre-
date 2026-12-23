# Lance une copie de Givre dans l'état où la laisse un téléchargement : chaque
# fichier porte la marque Internet de Windows. Échoue si la fenêtre ne s'ouvre pas.
param([Parameter(Mandatory)][string]$Folder)
$ErrorActionPreference = 'Stop'
$copy = Join-Path ([IO.Path]::GetTempPath()) "givre-launch-$PID"
Copy-Item $Folder $copy -Recurse
$app = $null
try {
    Get-ChildItem $copy -Recurse -File | Where-Object Name -ne 'Givre.exe' | ForEach-Object {
        Set-Content -LiteralPath $_.FullName -Stream Zone.Identifier -Value "[ZoneTransfer]`r`nZoneId=3"
    }
    $app = Start-Process (Join-Path $copy 'Givre.exe') -PassThru
    $title = ''
    for ($i = 0; $i -lt 60 -and -not $title -and -not $app.HasExited; $i++) {
        Start-Sleep -Milliseconds 500
        $app.Refresh()
        $title = $app.MainWindowTitle
    }
    if ($title -ne 'Givre') { throw "Givre ne s'ouvre pas (fenetre : '$title')" }
    Start-Sleep -Seconds 3
    $app.Refresh()
    if ($app.HasExited -or $app.MainWindowTitle -ne 'Givre') { throw 'Givre se ferme juste apres son ouverture' }
    'Givre s''ouvre avec des fichiers venus d''Internet.'
} finally {
    if ($app -and -not $app.HasExited) {
        [void]$app.CloseMainWindow()
        if (-not $app.WaitForExit(10000)) { $app.Kill($true); $app.WaitForExit() }
    }
    Remove-Item $copy -Recurse -Force -ErrorAction SilentlyContinue
}
