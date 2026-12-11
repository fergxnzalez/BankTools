$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
function Find-Python {
    $candidates = @()
    foreach ($cmd in @('python','python3')) {
        $found = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($found) { $candidates += $found.Source }
    }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try { $candidates += (& py -3 -c 'import sys; print(sys.executable)' 2>$null) } catch {}
    }
    $candidates += Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python*\python.exe" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }
    $candidates += Get-ChildItem "$env:ProgramFiles\Python*\python.exe" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }
    foreach ($candidate in $candidates) {
        if ($candidate -match 'WindowsApps') { continue }
        try {
            & $candidate -c "import sys, tkinter, venv; assert sys.version_info >= (3,10)" 2>$null
            if ($LASTEXITCODE -eq 0) { return $candidate }
        } catch {}
    }
    return $null
}
try {
    $python = Find-Python
    if (-not $python) {
        Write-Host 'Official Python will be installed for this user. Downloading from python.org...'
        $index = (Invoke-WebRequest 'https://www.python.org/ftp/python/' -UseBasicParsing).Content
        $versions = [regex]::Matches($index, 'href="(3\.13\.\d+)/"') | ForEach-Object { $_.Groups[1].Value } | Sort-Object { [version]$_ } -Descending -Unique
        $arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64' -or $env:PROCESSOR_ARCHITEW6432 -eq 'ARM64') { 'arm64' } else { 'amd64' }
        $installer = Join-Path $env:TEMP 'BankTools_Python.exe'
        $downloaded = $false
        foreach ($version in $versions) {
            try {
                Invoke-WebRequest "https://www.python.org/ftp/python/$version/python-$version-$arch.exe" -OutFile $installer -UseBasicParsing
                $downloaded = $true
                break
            } catch { Remove-Item $installer -Force -ErrorAction SilentlyContinue }
        }
        if (-not $downloaded) { throw 'Could not download Python. Install Python from https://www.python.org/downloads/windows/ with Tcl/Tk and run this installer again.' }
        $signature = Get-AuthenticodeSignature $installer
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Python Software Foundation') { throw 'Could not verify the signature of the Python installer.' }
        $process = Start-Process $installer -ArgumentList '/passive InstallAllUsers=0 PrependPath=0 Include_test=0 Include_tcltk=1 Include_pip=1' -Wait -PassThru
        if ($process.ExitCode -notin @(0,3010)) { throw "The Python installer ended with code $($process.ExitCode)" }
        Remove-Item $installer -Force -ErrorAction SilentlyContinue
        $python = Find-Python
        if (-not $python) { throw 'Python is not available. Run the installer again or install Python with Tcl/Tk.' }
    }
    Write-Host 'Preparing the private environment and libraries...'
    if (-not (Test-Path '.venv\Scripts\python.exe')) {
        & $python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
    }
    & '.\.venv\Scripts\python.exe' -m pip install --disable-pip-version-check --prefer-binary -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the libraries. Check the Internet connection.' }
    Write-Host 'Installing PDF support (only needed for the Bank statements tab)...'
    & '.\.venv\Scripts\python.exe' -m pip install --disable-pip-version-check --prefer-binary --only-binary=cryptography -r requirements-pdf.txt
    if ($LASTEXITCODE -ne 0) { Write-Host 'WARNING: PDF support could not be installed. Average balances and Anonymize Excel work normally; the Bank statements tab will not read PDFs.' -ForegroundColor Yellow }
    Write-Host 'Installing drag and drop (optional)...'
    & '.\.venv\Scripts\python.exe' -m pip install --disable-pip-version-check --prefer-binary -r requirements-extra.txt
    if ($LASTEXITCODE -ne 0) { Write-Host 'NOTE: drag and drop could not be installed; use the Browse buttons.' -ForegroundColor Yellow }
    $desktop = [Environment]::GetFolderPath('Desktop')
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut((Join-Path $desktop 'BankTools.lnk'))
    $shortcut.TargetPath = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
    $shortcut.Arguments = '"' + (Join-Path $PSScriptRoot 'BankTools.py') + '"'
    $shortcut.WorkingDirectory = $PSScriptRoot
    $shortcut.IconLocation = Join-Path $PSScriptRoot 'assets\icon.ico'
    $shortcut.Save()
    Write-Host 'Installation finished. A BankTools shortcut has been created on the desktop.'
    Start-Process (Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe') -ArgumentList ('"' + (Join-Path $PSScriptRoot 'BankTools.py') + '"')
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
