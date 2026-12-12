$ErrorActionPreference = "Stop"
$portInUse = $false
$client = [System.Net.Sockets.TcpClient]::new()
try {
    $client.Connect("127.0.0.1", 5000)
    $portInUse = $true
} catch {
    # No service is listening yet; start the Flask app below.
} finally {
    $client.Dispose()
}

if ($portInUse) {
    try {
        $response = Invoke-RestMethod -Uri "http://127.0.0.1:5000/api/session" -TimeoutSec 3
        if ($response -and ($response.PSObject.Properties.Name -contains "user")) {
            Write-Output "Medicine Cabinet backend already running on port 5000."
            exit 0
        }
    } catch {
        # A service answered TCP but did not identify itself as this application.
    }
    Write-Error "Port 5000 is occupied by another server, so the Medicine Cabinet backend cannot start. Close that server, then reopen this project."
    exit 1
}

$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project ".venv\Scripts\python.exe"
& $python (Join-Path $PSScriptRoot "app.py")
exit $LASTEXITCODE
