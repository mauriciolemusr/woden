# Run the headed login from YOUR OWN PowerShell (the window then shows on your desktop).
# Prints the exit code and the last stderr line. Nothing else: no URL, no secret.
Set-Location (Split-Path -Parent $PSScriptRoot)
$out = New-TemporaryFile
$err = New-TemporaryFile
try {
    $run = Start-Process uv -ArgumentList 'run', 'woden-etrade', 'login', '--headed', '--debug' `
        -NoNewWindow -Wait -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
    "exit code: $($run.ExitCode)"
    $line = Get-Content $err | Where-Object { $_.Trim() } | Select-Object -Last 1
    if ($line) { "stderr: $line" }
} finally {
    Remove-Item $out, $err -ErrorAction SilentlyContinue
}
