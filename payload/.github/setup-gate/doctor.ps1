# Starts doctor.py on Windows, installing Python 3.12 first where there is none: README.md beside it, *The doctor*.
# It runs in the Windows PowerShell 5.1 a new machine has. From the clone's root:
#   powershell -ExecutionPolicy Bypass -File .github/setup-gate/doctor.ps1 check
$ErrorActionPreference = 'Stop'

function Test-Python {
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) { return $false }
    # Under 'Stop', 5.1 turns a native program's first line on stderr into an exception.
    $ErrorActionPreference = 'Continue'
    & py -3.12 --version 2>&1 | Out-Null
    return $LASTEXITCODE -eq 0
}

if (-not (Test-Python)) {
    $line = 'winget install --id Python.Python.3.12 -e --accept-package-agreements --accept-source-agreements'
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        [Console]::Error.WriteLine('doctor: no Python 3.12, and no winget to install it with: https://www.python.org/downloads/')
        exit 2
    }
    if ($args -notcontains '--yes') {
        [Console]::Error.Write("The doctor needs Python 3.12. Run ``$line``? [y/N] ")
        if ([Console]::ReadLine() -notin 'y', 'yes') {
            [Console]::Error.WriteLine('doctor: nothing was installed')
            exit 2
        }
    }
    # Its output goes to stderr: stdout is the doctor's, JSON included.
    & winget install --id Python.Python.3.12 -e --accept-package-agreements --accept-source-agreements |
        ForEach-Object { [Console]::Error.WriteLine($_) }
    # This process keeps the PATH it started with, so what the installer added is read from where Windows keeps it.
    $env:Path = (@($env:Path) + @('Machine', 'User' | ForEach-Object {
                [Environment]::GetEnvironmentVariable('Path', $_) })) -join ';'
    if (-not (Test-Python)) {
        [Console]::Error.WriteLine('doctor: Python 3.12 is still not found; open a new terminal and run this again')
        exit 2
    }
}
& py -3.12 (Join-Path $PSScriptRoot 'doctor.py') @args
exit $LASTEXITCODE
