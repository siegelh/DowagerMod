param(
    [int]$Turns = 120,
    [int]$MapSeed = 1001,
    [int]$SyncSeed = 2002,
    [int]$WatchdogSeconds = 60,
    [int]$TimeoutMinutes = 45,
    [int]$StallMinutes = 5,
    [string]$Label = "",
    [string]$RepoRoot = "",
    [string]$InstallDir = "",
    [string]$DllPath = "",
    [string]$InjectImprovement = "",
    [int]$InjectTurn = 3,
    [switch]$NoDeploy
)
# Unattended AI-autoplay integration test (see docs/AUTOPLAY_TESTING.md).
# Starts a fixed-seed QuickStart game in which the AI plays every civ for
# -Turns turns on the real game, watching for crashes, hangs, Python errors and
# sanity-check failures. Backs up and always restores CivilizationIV.ini and
# any installed files it replaces.
$ErrorActionPreference = "Stop"
if (-not $RepoRoot) { $RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path }
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
if (-not $Label) { $Label = "seed$MapSeed-$SyncSeed-t$Turns" }

function Write-Step([string]$Message) { Write-Host ("[AUTOPLAY {0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $Message) }

# --- Locate install, ini, logs -------------------------------------------------
$dowagerData = Join-Path $env:LOCALAPPDATA "DowagerMod"
if (-not $InstallDir) {
    $config = Join-Path $dowagerData "config.json"
    if (Test-Path $config) { $InstallDir = (Get-Content $config -Raw | ConvertFrom-Json).install_dir }
    if (-not $InstallDir) { $InstallDir = "C:\Program Files (x86)\Steam\steamapps\common\Sid Meier's Civilization IV Beyond the Sword" }
}
$btsDir = Join-Path $InstallDir "Beyond the Sword"
$exe = Join-Path $btsDir "Civ4BeyondSword.exe"
$assets = Join-Path $btsDir "Assets"
if (!(Test-Path $exe)) { throw "Civ4BeyondSword.exe not found under $btsDir" }
$myGames = Join-Path ([Environment]::GetFolderPath("MyDocuments")) "My Games\Beyond the Sword"
$ini = Join-Path $myGames "CivilizationIV.ini"
if (!(Test-Path $ini)) { throw "CivilizationIV.ini not found: $ini (start Civ4 once first)" }
if (Get-Process -Name Civ4BeyondSword -ErrorAction SilentlyContinue) { throw "Civ4 is already running; close it first." }

$autoplayDir = Join-Path $dowagerData "Autoplay"
$runDir = Join-Path $autoplayDir "runs\$stamp-$Label"
$backupDir = Join-Path $runDir "backup"
$pendingDir = Join-Path $dowagerData "CrashReports\Pending"
$diagDir = Join-Path $dowagerData "Diagnostics"
New-Item -ItemType Directory -Force $runDir, $backupDir, $pendingDir | Out-Null
foreach ($name in @("autoplay.cfg", "progress.txt", "status.txt", "done.txt", "errors.txt", "sanity.txt")) {
    Remove-Item (Join-Path $autoplayDir $name) -ErrorAction SilentlyContinue
}
$pendingBefore = @(Get-ChildItem $pendingDir -File -ErrorAction SilentlyContinue | ForEach-Object Name)

$restoreActions = New-Object System.Collections.ArrayList
$iniBackup = Join-Path $backupDir "CivilizationIV.ini"
Copy-Item $ini $iniBackup -Force
[void]$restoreActions.Add(@{ Kind = "ini"; From = $iniBackup; To = $ini })

$game = $null
$result = "UNKNOWN"
$reasons = New-Object System.Collections.ArrayList
try {
    # --- Deploy this repo's DLL and Python ------------------------------------------
    if (-not $NoDeploy) {
        $repoAssets = Join-Path $RepoRoot "CoreFiles\Sid Meier's Civilization IV Beyond the Sword\Beyond the Sword\Assets"
        # -DllPath tests any archived build (e.g. %LOCALAPPDATA%\DowagerMod\Symbols\<sha256>\CvGameCoreDLL.dll).
        $dllSource = if ($DllPath) { (Resolve-Path $DllPath).Path } else { Join-Path $repoAssets "CvGameCoreDLL.dll" }
        $deploy = @(@{ From = $dllSource; To = Join-Path $assets "CvGameCoreDLL.dll" })
        Get-ChildItem (Join-Path $repoAssets "Python") -Recurse -File -Filter *.py | ForEach-Object {
            $relative = $_.FullName.Substring($repoAssets.Length + 1)
            $deploy += @{ From = $_.FullName; To = Join-Path $assets $relative }
        }
        $changed = 0
        foreach ($item in $deploy) {
            $target = $item.To
            if ((Test-Path $target) -and ((Get-FileHash $target).Hash -eq (Get-FileHash $item.From).Hash)) { continue }
            $backup = Join-Path $backupDir ("installed\" + $target.Substring($assets.Length + 1))
            if (Test-Path $target) {
                New-Item -ItemType Directory -Force (Split-Path $backup) | Out-Null
                Copy-Item $target $backup -Force
                [void]$restoreActions.Add(@{ Kind = "file"; From = $backup; To = $target })
            }
            else {
                [void]$restoreActions.Add(@{ Kind = "delete"; To = $target })
            }
            New-Item -ItemType Directory -Force (Split-Path $target) | Out-Null
            Copy-Item $item.From $target -Force
            $changed++
        }
        Write-Step "deployed repo DLL + Python: $changed file(s) replaced, $($deploy.Count - $changed) already identical"
    }
    $watchdogCfg = Join-Path $assets "CvGameCoreDLL_watchdog.cfg"
    if (Test-Path $watchdogCfg) {
        Copy-Item $watchdogCfg (Join-Path $backupDir "CvGameCoreDLL_watchdog.cfg") -Force
        [void]$restoreActions.Add(@{ Kind = "file"; From = (Join-Path $backupDir "CvGameCoreDLL_watchdog.cfg"); To = $watchdogCfg })
    }
    else {
        [void]$restoreActions.Add(@{ Kind = "delete"; To = $watchdogCfg })
    }
    Set-Content $watchdogCfg "$WatchdogSeconds" -Encoding ascii

    # --- Configure the unattended game -------------------------------------------
    $text = Get-Content $ini -Raw
    $settings = [ordered]@{
        FullScreen = "0"; NoIntroMovie = "1"; QuickStart = "1"; GameType = "singlePlayer"
        Autorun = "1"; AutorunTurnLimit = "$($Turns + 5)"; MapRandSeed = "$MapSeed"; SyncRandSeed = "$SyncSeed"
    }
    foreach ($key in $settings.Keys) {
        $text = [regex]::Replace($text, "(?m)^$key\s*=.*$", "$key = $($settings[$key])")
    }
    [IO.File]::WriteAllText($ini, $text)
    $cfg = @("label=$Label", "stop_turn=$Turns", "ai_autoplay_turns=0")
    if ($InjectImprovement) { $cfg += @("inject_improvement=$InjectImprovement", "inject_turn=$InjectTurn") }
    $cfg | Set-Content (Join-Path $autoplayDir "autoplay.cfg") -Encoding ascii
    Write-Step "ini: QuickStart+Autorun for $Turns turns, MapRandSeed=$MapSeed SyncRandSeed=$SyncSeed, watchdog ${WatchdogSeconds}s"

    # --- Run and watch -----------------------------------------------------------
    $started = Get-Date
    Start-Process $exe -WorkingDirectory $btsDir | Out-Null
    $lastTurn = -1
    $lastTurnAt = Get-Date
    $progressFile = Join-Path $autoplayDir "progress.txt"
    $sawGame = $false
    $goneSince = $null
    while ($true) {
        Start-Sleep -Seconds 5
        $game = Get-Process -Name Civ4BeyondSword -ErrorAction SilentlyContinue | Select-Object -First 1
        # Steam relaunches the game once, so only a sustained absence counts.
        if ($game) { $sawGame = $true; $goneSince = $null } elseif (-not $goneSince) { $goneSince = Get-Date }
        $turn = -1
        if (Test-Path $progressFile) {
            $last = Get-Content $progressFile | Where-Object { $_ -match '^turn=(\d+)' } | Select-Object -Last 1
            if ($last -and $last -match '^turn=(\d+)') { $turn = [int]$Matches[1] }
        }
        if ($turn -ne $lastTurn) {
            if ($turn -ge 0 -and ($turn % 10 -eq 0 -or $lastTurn -lt 0)) { Write-Step "turn $turn" }
            $lastTurn = $turn; $lastTurnAt = Get-Date
        }
        $newPending = @(Get-ChildItem $pendingDir -File -ErrorAction SilentlyContinue | Where-Object { $pendingBefore -notcontains $_.Name })
        if ($newPending | Where-Object { $_.Name -match '-flight\.txt$' }) {
            Start-Sleep -Seconds 5
            [void]$reasons.Add("diagnostics report written: " + (($newPending | ForEach-Object Name) -join ", "))
            break
        }
        if (Test-Path (Join-Path $autoplayDir "done.txt")) { Write-Step "stop turn reached"; break }
        if ($sawGame -and $goneSince -and ((Get-Date) - $goneSince).TotalSeconds -gt 30) {
            [void]$reasons.Add("Civ4 exited unexpectedly at turn $lastTurn (crash?)")
            break
        }
        if (((Get-Date) - $started).TotalMinutes -gt $TimeoutMinutes) { [void]$reasons.Add("timeout after $TimeoutMinutes min at turn $lastTurn"); break }
        if ($lastTurn -ge 0 -and ((Get-Date) - $lastTurnAt).TotalMinutes -gt $StallMinutes) {
            [void]$reasons.Add("no turn progress for $StallMinutes min at turn $lastTurn"); break
        }
        if (-not $sawGame -and ((Get-Date) - $started).TotalMinutes -gt 3) { [void]$reasons.Add("Civ4 never started"); break }
    }
}
finally {
    $game = Get-Process -Name Civ4BeyondSword -ErrorAction SilentlyContinue
    foreach ($process in @($game)) { if ($process) { Stop-Process -Id $process.Id -Force; Write-Step "stopped Civ4 pid $($process.Id)" } }
    Start-Sleep -Seconds 2

    # --- Collect evidence --------------------------------------------------------
    foreach ($name in @("progress.txt", "status.txt", "done.txt", "errors.txt", "sanity.txt", "autoplay.cfg")) {
        $path = Join-Path $autoplayDir $name
        if (Test-Path $path) { Move-Item $path (Join-Path $runDir $name) -Force }
    }
    foreach ($name in @("turns.log")) {
        $path = Join-Path $diagDir $name
        if (Test-Path $path) { Copy-Item $path (Join-Path $runDir $name) -Force }
    }
    Get-ChildItem $pendingDir -File -ErrorAction SilentlyContinue | Where-Object { $pendingBefore -notcontains $_.Name } |
        ForEach-Object { Copy-Item $_.FullName (Join-Path $runDir $_.Name) -Force }
    foreach ($name in @("PythonErr.log", "PythonErr2.log", "PythonDbg.log")) {
        $path = Join-Path $myGames "Logs\$name"
        if ((Test-Path $path) -and (Get-Item $path).LastWriteTime -gt $started) { Copy-Item $path (Join-Path $runDir $name) -Force }
    }

    # --- Restore everything we changed ------------------------------------------
    for ($i = $restoreActions.Count - 1; $i -ge 0; $i--) {
        $action = $restoreActions[$i]
        if ($action.Kind -eq "delete") { Remove-Item $action.To -ErrorAction SilentlyContinue }
        else { Copy-Item $action.From $action.To -Force }
    }
    Write-Step "restored CivilizationIV.ini and $($restoreActions.Count - 1) installed file(s)"
}

# --- Verdict ---------------------------------------------------------------------
$progressLines = @()
if (Test-Path (Join-Path $runDir "progress.txt")) { $progressLines = @(Get-Content (Join-Path $runDir "progress.txt") | Where-Object { $_ -match '^turn=' }) }
$reached = -1
if ($progressLines.Count) { [void]($progressLines[-1] -match '^turn=(\d+)'); $reached = [int]$Matches[1] }
$pythonErrors = 0
foreach ($name in @("errors.txt")) { if (Test-Path (Join-Path $runDir $name)) { $pythonErrors += @(Get-Content (Join-Path $runDir $name)).Count } }
$pyErrLog = Join-Path $runDir "PythonErr.log"
if ((Test-Path $pyErrLog) -and (Select-String $pyErrLog -Pattern 'Traceback' -Quiet)) { [void]$reasons.Add("Python traceback in PythonErr.log") }
$sanity = 0
if (Test-Path (Join-Path $runDir "sanity.txt")) { $sanity = @(Get-Content (Join-Path $runDir "sanity.txt")).Count }
if ($pythonErrors -gt 0) { [void]$reasons.Add("$pythonErrors autoplay driver error(s)") }
if ($sanity -gt 0) { [void]$reasons.Add("$sanity sanity-check failure(s)") }
$checks = 0
if (Test-Path (Join-Path $runDir "turns.log")) {
    foreach ($line in Get-Content (Join-Path $runDir "turns.log")) { if ($line -match 'wallMs=\d+ checks=(\d+)') { $checks += [int]$Matches[1] } }
}
if ($checks -gt 0) { [void]$reasons.Add("$checks DLL DIAG_CHECK failure(s) (see turns.log / flight reports)") }
if ($reached -lt $Turns) { [void]$reasons.Add("reached turn $reached of $Turns") }
$result = if ($reasons.Count -eq 0) { "PASS" } else { "FAIL" }

$slowest = $null
if (Test-Path (Join-Path $runDir "turns.log")) {
    $slowest = Get-Content (Join-Path $runDir "turns.log") | Where-Object { $_ -match '^turn=\d+ wallMs=(\d+)' } |
        Sort-Object { [int]([regex]::Match($_, 'wallMs=(\d+)').Groups[1].Value) } -Descending | Select-Object -First 1
}
$summary = @(
    "result=$result",
    "label=$Label",
    "turns_expected=$Turns turns_reached=$reached",
    "turn_lines=$($progressLines.Count) driver_errors=$pythonErrors sanity_failures=$sanity dll_check_failures=$checks",
    "slowest_turn=$slowest",
    "last_progress=$(if ($progressLines.Count) { $progressLines[-1] } else { '(none)' })",
    "evidence=$runDir"
) + ($reasons | ForEach-Object { "reason=$_" })
$summary | Set-Content (Join-Path $runDir "summary.txt")
Write-Host ""
$summary | ForEach-Object { Write-Host "[AUTOPLAY] $_" }
if ($result -ne "PASS") { exit 1 }
