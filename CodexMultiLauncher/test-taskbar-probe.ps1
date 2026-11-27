param([string]$Root)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -Path (Join-Path $PSScriptRoot 'TaskbarIdentity.cs') -ReferencedAssemblies System.Drawing
$forms = [Collections.Generic.List[Windows.Forms.Form]]::new()
function New-ProbeWindow {
    $form = [Windows.Forms.Form]::new()
    $form.Text = 'CodexMultiLauncher taskbar test'
    $form.Size = [Drawing.Size]::new(340, 110)
    $form.ShowInTaskbar = $true
    $form.Show()
    $forms.Add($form)
}
New-ProbeWindow
$timer = [Windows.Forms.Timer]::new()
$timer.Interval = 200
$timer.Add_Tick({
    if (Test-Path -LiteralPath (Join-Path $Root 'new-window')) {
        Remove-Item -LiteralPath (Join-Path $Root 'new-window')
        New-ProbeWindow
    }
    $report = @($forms | ForEach-Object {
        @{ hwnd = $_.Handle.ToInt64(); appId = [CodexTaskbarIdentity]::ReadAppId($_.Handle); icon = [CodexTaskbarIdentity]::ReadIcon($_.Handle, $false).ToInt64() }
    })
    [IO.File]::WriteAllText((Join-Path $Root 'probe-report.json'), (ConvertTo-Json -InputObject $report -Compress))
})
$timer.Start()
try { [Windows.Forms.Application]::Run($forms[0]) }
finally { $timer.Dispose(); foreach ($form in $forms) { $form.Dispose() } }
