param([string]$RepoRoot = "")
# Compiles and runs every pure-logic native scenario test against the DLL
# headers (no game required): expansion rules and diagnostics core.
$ErrorActionPreference = "Stop"
if (-not $RepoRoot) {
    $RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
}
$vcvars = "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
if (!(Test-Path -LiteralPath $vcvars)) {
    throw "Native tests require the installed Visual Studio 2022 C++ tools: $vcvars"
}
$include = Join-Path $RepoRoot "third_party\beyond-the-sword-sdk\CvGameCoreDLL"
$tests = @("expansion_rules_test.cpp", "diagnostics_core_test.cpp")
$scratch = Join-Path ([IO.Path]::GetTempPath()) ("dowager-native-tests-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $scratch | Out-Null
$failures = @()
try {
    foreach ($test in $tests) {
        $source = Join-Path $RepoRoot "tools\tests\$test"
        $name = [IO.Path]::GetFileNameWithoutExtension($test)
        $exe = Join-Path $scratch "$name.exe"
        $obj = Join-Path $scratch "$name.obj"
        $command = 'call "{0}" >nul && cl /nologo /EHsc /W4 /WX /I"{1}" /Fo"{2}" /Fe"{3}" "{4}" >nul && "{3}"' -f $vcvars, $include, $obj, $exe, $source
        & $env:ComSpec /d /c $command
        if ($LASTEXITCODE -ne 0) {
            $failures += "$test (exit $LASTEXITCODE)"
        }
    }
}
finally {
    Remove-Item -LiteralPath $scratch -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures.Count -gt 0) {
    throw "Native tests failed: $($failures -join ', ')"
}
Write-Host "[NATIVE] $($tests.Count) native test program(s) passed."
