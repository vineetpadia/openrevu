@echo off
setlocal DisableDelayedExpansion
set "OPENREVU_SOURCE=%~dp0OpenRevu"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command ^
  "$ErrorActionPreference = 'Stop';" ^
  "$version = '@VERSION@'; $src = $env:OPENREVU_SOURCE;" ^
  "$base = [Environment]::GetFolderPath('LocalApplicationData'); $menu = [Environment]::GetFolderPath('Programs');" ^
  "if (!$base -or !$menu) { throw 'No per-user installation folders available.' };" ^
  "$dest = Join-Path $base ('Programs\OpenRevu\' + $version);" ^
  "$link = Join-Path $menu ('OpenRevu ' + $version + '.lnk');" ^
  "if (!(Test-Path -LiteralPath (Join-Path $src 'OpenRevu.exe') -PathType Leaf) -or !(Test-Path -LiteralPath (Join-Path $src '_internal') -PathType Container)) { throw 'Extract the entire archive before installing.' };" ^
  "if ((Test-Path -LiteralPath $dest) -or (Test-Path -LiteralPath $link)) { throw ('Refusing to replace ' + $dest + ' or ' + $link) };" ^
  "New-Item -ItemType Directory -Path $dest | Out-Null;" ^
  "Get-ChildItem -Force -LiteralPath $src | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $dest -Recurse };" ^
  "$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link);" ^
  "$shortcut.TargetPath = Join-Path $dest 'OpenRevu.exe'; $shortcut.WorkingDirectory = $dest; $shortcut.Save();" ^
  "Write-Host ('Installed ' + $dest + ' and Start menu shortcut ' + $link)"
if errorlevel 1 (
  echo Installation failed. Check the message above before retrying.
  pause
  exit /b 1
)
pause
