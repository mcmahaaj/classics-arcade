@echo off
setlocal
cd /d "%~dp0"
rem Use your own Python if it is 3.10 or newer. Otherwise keep a private copy in the python folder.
set "PY="
set "NEWENOUGH=import sys; sys.exit(sys.version_info < (3, 10))"
py -3 -c "%NEWENOUGH%" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "%NEWENOUGH%" >nul 2>&1 && set "PY=python"
if defined PY (
  rem You have Python, so remove the copy this launcher downloaded earlier.
  if exist "python\.from-classics-arcade" rmdir /s /q python
  goto run
)
if not exist "python\python.exe" call :getpython
if not exist "python\python.exe" (
  echo Could not set up Python. Install it from https://www.python.org and run this again.
  pause
  exit /b 1
)
set "PY=python\python.exe"

:run
rem One line, so an update that rewrites this file while the arcade runs cannot confuse it.
%PY% arcade.py & pause & exit /b

:getpython
echo Python was not found. Downloading a private copy from python.org, about 11 MB...
set "URL=https://www.python.org/ftp/python/3.13.7/python-3.13.7-embed-amd64.zip"
if exist python-new rmdir /s /q python-new
mkdir python-new
"%SystemRoot%\System32\curl.exe" -fL -o python-new\python.zip "%URL%" || goto failed
"%SystemRoot%\System32\tar.exe" -xf python-new\python.zip -C python-new || goto failed
del python-new\python.zip
rem Only accept a program signed by the Python Software Foundation.
powershell -NoProfile -Command "$s = Get-AuthenticodeSignature 'python-new\python.exe'; if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'Python Software Foundation') { exit 1 }" || goto failed
echo downloaded by Start Classics Arcade.bat> python-new\.from-classics-arcade
if exist python rmdir /s /q python
ren python-new python
exit /b 0

:failed
rmdir /s /q python-new
exit /b 1
