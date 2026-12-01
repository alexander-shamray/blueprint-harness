# Windows PowerShell wrapper around the installed `codebase-index` CLI.
# Mirrors scripts/cbx: whitelist, index gate, then PATH CLI, then `-m` under the
# first Python 3.12 or newer that imports the package. The gate is
# gate-index.py under the first Python 3.12 or newer found; a refusal is its
# exit and no such Python is exit 4, as cbx has it.
# Python fallbacks pass -P / PYTHONSAFEPATH so a checkout codebase_index.py
# is not imported.
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Subcommand,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$ErrorActionPreference = "Stop"
$allowed = @(
    "search", "explain", "architecture", "symbol", "refs", "impact", "diff-impact",
    "path", "describe", "verify", "stats", "doctor", "update", "index"
)

if ($allowed -notcontains $Subcommand) {
    [Console]::Error.WriteLine("cbx: refusing subcommand '$Subcommand'. Allowed: $($allowed -join ', ')")
    exit 2
}

# pick-python.sh's rule, which PowerShell cannot source: the first of `py -3.12`,
# `py -3`, `python3` and `python` that starts, is 3.12 or newer and, when a
# module is named, imports it, as its program and leading arguments; $null when
# none is. `-I` keeps the version probe off the checkout and the user site, and
# a module probe takes `-P`, since a `--user` package lives in the user site.
function Find-Python([string]$Module) {
    foreach ($candidate in @("py -3.12", "py -3", "python3", "python")) {
        $words = @($candidate -split " ")
        $found = Get-Command $words[0] -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $found) { continue }
        $lead = @($words | Select-Object -Skip 1)
        if ($Module) {
            & $found.Source @lead -P -c "import sys, $Module; sys.exit(sys.version_info < (3, 12))" 2>$null | Out-Null
        } else {
            & $found.Source @lead -I -c "import sys; sys.exit(sys.version_info < (3, 12))" 2>$null | Out-Null
        }
        if ($LASTEXITCODE -eq 0) { return [pscustomobject]@{ Source = $found.Source; Lead = $lead } }
    }
    return $null
}

# A script runs in its caller's process, so the variables are put back in the
# `finally`, and the one exit after it is the only way out: an exit inside the
# `try` would leave them set for every later `python` the caller starts.
# NoDefaultCurrentDirectoryInExePath keeps what the CLI starts, git first, from
# running a planted executable in the checkout ahead of PATH.
$savedSafePath = $env:PYTHONSAFEPATH
$savedAutoUpdate = $env:CBX_NO_SKILL_AUTO_UPDATE
$savedNoCwdSearch = $env:NoDefaultCurrentDirectoryInExePath
$saved = $ErrorActionPreference
$code = $null
try {
    $env:CBX_NO_SKILL_AUTO_UPDATE = "1"
    $env:PYTHONSAFEPATH = "1"
    $env:NoDefaultCurrentDirectoryInExePath = "1"
    $ErrorActionPreference = "Continue"
    $gatePython = Find-Python
    $ErrorActionPreference = $saved
    if ($null -eq $gatePython) {
        [Console]::Error.WriteLine("gate-index: no Python 3.12 or newer, so the index cannot be judged; refusing to open it")
        $code = 4
    } else {
        $lead = $gatePython.Lead
        & $gatePython.Source @lead -I (Join-Path $PSScriptRoot "gate-index.py")
        if ($LASTEXITCODE -ne 0) { $code = $LASTEXITCODE }
    }
    $bin = Get-Command codebase-index -ErrorAction SilentlyContinue
    if ($null -eq $code -and $bin) {
        & $bin.Source $Subcommand @Rest
        $code = $LASTEXITCODE
    }
    $ErrorActionPreference = "Continue"
    if ($null -eq $code) {
        $cliPython = Find-Python "codebase_index"
        if ($cliPython) {
            $ErrorActionPreference = $saved
            $lead = $cliPython.Lead
            & $cliPython.Source @lead -P -m codebase_index $Subcommand @Rest
            $code = $LASTEXITCODE
        }
    }
} finally {
    $env:PYTHONSAFEPATH = $savedSafePath
    $env:CBX_NO_SKILL_AUTO_UPDATE = $savedAutoUpdate
    $env:NoDefaultCurrentDirectoryInExePath = $savedNoCwdSearch
    $ErrorActionPreference = $saved
}
if ($null -eq $code) {
    [Console]::Error.WriteLine("cbx: codebase-index CLI not on PATH and no Python 3.12 or newer can import codebase_index")
    $code = 127
}
exit $code
