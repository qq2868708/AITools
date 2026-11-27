param(
    [Parameter(Mandatory = $true)][string]$ProfileRoot,
    [Parameter(Mandatory = $true)][int]$ProcessId,
    [Parameter(Mandatory = $true)][int]$OwnerProcessId
)
$ErrorActionPreference = 'Stop'
$statusPath = Join-Path $ProfileRoot "taskbar-status-$ProcessId.json"
$lastStatus = ''
$taskbar = $null
function Write-TaskbarStatus([string]$Status, [int]$Count, [string]$Message, [string]$IconKey) {
    $value = @{ status = $Status; windowCount = $Count; message = $Message; iconKey = $IconKey; pid = $ProcessId } | ConvertTo-Json -Compress
    if ($value -ne $script:lastStatus) {
        $temporary = "$statusPath.tmp"
        [IO.File]::WriteAllText($temporary, $value, [Text.UTF8Encoding]::new($false))
        Move-Item -LiteralPath $temporary -Destination $statusPath -Force
        $script:lastStatus = $value
    }
}
try {
    Add-Type -Path (Join-Path $PSScriptRoot 'TaskbarIdentity.cs') -ReferencedAssemblies System.Drawing
    $target = [Diagnostics.Process]::GetProcessById($ProcessId)
    $owner = [Diagnostics.Process]::GetProcessById($OwnerProcessId)
    # Open real process handles; a recycled PID must never attach another app.
    $null = $target.Handle; $null = $owner.Handle
    $taskbar = [CodexTaskbarIdentity]::new()
    while (-not $target.HasExited -and -not $owner.HasExited) {
        try {
            $spec = Get-Content -LiteralPath (Join-Path $ProfileRoot 'taskbar.json') -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($spec.iconKey -notmatch '^[a-z0-9-]+$') { throw 'Invalid icon preset' }
            $path = Join-Path $ProfileRoot ("taskbar-v2-{0}.ico" -f $spec.iconKey)
            $count = $taskbar.Apply($ProcessId, $spec.appId, $path, $spec.name, $spec.relaunchCommand)
            Write-TaskbarStatus $(if ($count) { 'applied' } else { 'waiting' }) $count '' $spec.iconKey
        } catch {
            Write-TaskbarStatus 'error' 0 $_.Exception.Message ''
        }
        Start-Sleep -Milliseconds 1000
    }
} catch {
    Write-TaskbarStatus 'error' 0 $_.Exception.Message ''
    exit 1
} finally {
    if ($taskbar) { $taskbar.Dispose() }
}
