# windows_collector.ps1
# Run this on Windows machines that can't be reached via SSH/WinRM from Linux.
# Writes JSON output to a network share that the Linux report host can read.

param(
    # Path to write the JSON report. Default assumes a network share.
    # Replace with your own report host's share path.
    [string]$OutputPath = "\\report-host\shared\server_reports\$env:COMPUTERNAME.json"
)

$ErrorActionPreference = "Stop"

function Get-ServerStatus {
    $os = Get-CimInstance Win32_OperatingSystem
    $cpu = Get-CimInstance Win32_Processor
    $mem = Get-CimInstance Win32_ComputerSystem
    $vols = Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3"
    $events = Get-WinEvent -FilterHashtable @{
        LogName='System'
        Level=1,2,3
        StartTime=(Get-Date).AddDays(-1)
    } -MaxEvents 20 -ErrorAction SilentlyContinue
    $hotfixes = Get-HotFix | Sort-Object InstalledOn -Descending | Select-Object -First 10

    $result = [PSCustomObject]@{
        hostname = $env:COMPUTERNAME
        collected_at = (Get-Date -Format "yyyy-MM-dd HH:mm:ss")
        os_family = "windows"
        os_name = $os.Caption
        os_version = $os.Version
        cpu = $cpu.Name
        ram_total_gb = [math]::Round($mem.TotalPhysicalMemory / 1GB, 1)
        volumes = $vols | ForEach-Object {
            [PSCustomObject]@{
                name = $_.DeviceID
                label = $_.VolumeName
                size_gb = [math]::Round($_.Size / 1GB, 1)
                free_gb = [math]::Round($_.FreeSpace / 1GB, 1)
                used_percent = [math]::Round((($_.Size - $_.FreeSpace) / $_.Size) * 100, 1)
            }
        }
        hotfixes = $hotfixes | ForEach-Object {
            [PSCustomObject]@{
                hotfix_id = $_.HotFixID
                installed_on = $_.InstalledOn
                description = $_.Description
            }
        }
        alerts = $events | ForEach-Object {
            [PSCustomObject]@{
                time = $_.TimeCreated
                provider = $_.ProviderName
                id = $_.Id
                level = $_.LevelDisplayName
                message = $_.Message
            }
        }
    }
    return $result
}

try {
    $status = Get-ServerStatus
    $json = $status | ConvertTo-Json -Depth 6
    $dir = Split-Path $OutputPath -Parent
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    $json | Out-File -FilePath $OutputPath -Encoding UTF8
    Write-Output "Status written to $OutputPath"
}
catch {
    Write-Error "Collection failed: $_"
    exit 1
}
