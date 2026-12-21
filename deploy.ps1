param(
    [Parameter(Mandatory = $true)]
    [string]$DriveLetter,

    [string]$SerialPort,

    [int]$BaudRate = 9600,

    [switch]$SkipSettings,

    [switch]$CleanLib,

    [switch]$ReplaceConfig,

    [switch]$NoMonitor
)

$ErrorActionPreference = 'Stop'

function Resolve-SerialPort {
    param(
        [string]$RequestedPort
    )

    # @(...) keeps a single port as a one-item array; a bare string would index to its first letter.
    $allPorts = @([System.IO.Ports.SerialPort]::GetPortNames() | Sort-Object)
    if (-not $allPorts -or $allPorts.Count -eq 0) {
        throw 'No serial ports detected.'
    }

    if ($RequestedPort) {
        $normalized = $RequestedPort.Trim().ToUpper()
        if ($allPorts -contains $normalized) {
            return $normalized
        }
        throw "Serial port '$normalized' not found. Available: $($allPorts -join ', ')"
    }

    if ($allPorts.Count -eq 1) {
        return $allPorts[0]
    }

    $preferredPatterns = @('CircuitPython', 'Raspberry Pi Pico', 'Pico', 'RP2040', 'USB Serial Device')
    $matched = @()

    try {
        $serialDevices = Get-CimInstance Win32_PnPEntity | Where-Object { $_.Name -match '\(COM\d+\)' }
        foreach ($device in $serialDevices) {
            foreach ($pattern in $preferredPatterns) {
                if ($device.Name -like "*$pattern*") {
                    if ($device.Name -match '\((COM\d+)\)') {
                        $candidate = $matches[1].ToUpper()
                        if (($allPorts -contains $candidate) -and -not ($matched -contains $candidate)) {
                            $matched += $candidate
                        }
                    }
                    break
                }
            }
        }
    }
    catch {
    }

    if ($matched.Count -eq 1) {
        return $matched[0]
    }

    if ($matched.Count -gt 1) {
        throw "Multiple likely serial ports found: $($matched -join ', '). Specify -SerialPort."
    }

    throw "Multiple serial ports found: $($allPorts -join ', '). Specify -SerialPort."
}

function Watch-SerialOutput {
    param(
        [string]$PortName,
        [int]$Rate = 9600
    )

    $serial = New-Object System.IO.Ports.SerialPort $PortName, $Rate, 'None', 8, 'one'
    $serial.NewLine = "`n"
    $serial.ReadTimeout = 500
    $serial.DtrEnable = $true
    $serial.RtsEnable = $true

    try {
        $serial.Open()
        Write-Host "Monitoring serial output on $PortName @ $Rate baud (Ctrl+C to stop)..." -ForegroundColor Cyan

        while ($true) {
            try {
                $line = $serial.ReadLine()
                if ($line) {
                    Write-Host "[$PortName] $($line.TrimEnd())"
                }
            }
            catch [System.TimeoutException] {
                continue
            }
        }
    }
    finally {
        if ($serial.IsOpen) {
            $serial.Close()
        }
        $serial.Dispose()
    }
}

$normalizedLetter = $DriveLetter.Trim().TrimEnd(':')
if ([string]::IsNullOrWhiteSpace($normalizedLetter) -or $normalizedLetter.Length -ne 1) {
    throw 'DriveLetter must be a single letter like E or F.'
}

$targetRoot = "${normalizedLetter}:\"
if (-not (Test-Path -LiteralPath $targetRoot)) {
    throw "Target drive not found: $targetRoot"
}

$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

$filesToCopy = @(
    @{ Source = (Join-Path $scriptRoot 'boot.py'); Target = (Join-Path $targetRoot 'boot.py') },
    @{ Source = (Join-Path $scriptRoot 'code.py'); Target = (Join-Path $targetRoot 'code.py') }
)

# keyconfig.json is the board's runtime config: commands and tap/hold bindings saved from the
# web editor live only there. Seed it on a fresh board; replace it only when asked to.
$configSource = Join-Path $scriptRoot 'keyconfig.json'
$configTarget = Join-Path $targetRoot 'keyconfig.json'
if ($ReplaceConfig -or -not (Test-Path -LiteralPath $configTarget)) {
    $filesToCopy += @{ Source = $configSource; Target = $configTarget }
}
else {
    Write-Warning "Keeping the board's keyconfig.json (it may hold edits made in the web UI). Use -ReplaceConfig to overwrite it with the repository copy."
}

$settingsPath = Join-Path $scriptRoot 'settings.toml'
if (-not $SkipSettings) {
    if (Test-Path -LiteralPath $settingsPath) {
        $filesToCopy += @{ Source = $settingsPath; Target = (Join-Path $targetRoot 'settings.toml') }
    }
    else {
        Write-Warning 'settings.toml not found locally. Skipping settings deployment.'
    }
}

$libSource = Join-Path $scriptRoot 'lib'
$libTarget = Join-Path $targetRoot 'lib'

if (-not (Test-Path -LiteralPath $libSource)) {
    throw "Required folder not found: $libSource"
}

Write-Host "Deploying to $targetRoot" -ForegroundColor Cyan

foreach ($entry in $filesToCopy) {
    if (-not (Test-Path -LiteralPath $entry.Source)) {
        throw "Required file not found: $($entry.Source)"
    }

    Copy-Item -LiteralPath $entry.Source -Destination $entry.Target -Force
    Write-Host "Copied $($entry.Source) -> $($entry.Target)"
}

if ($CleanLib -and (Test-Path -LiteralPath $libTarget)) {
    Remove-Item -LiteralPath $libTarget -Recurse -Force
    Write-Host "Removed existing $libTarget"
}

if (-not (Test-Path -LiteralPath $libTarget)) {
    New-Item -ItemType Directory -Path $libTarget | Out-Null
}

Copy-Item -Path (Join-Path ([WildcardPattern]::Escape($libSource)) '*') -Destination $libTarget -Recurse -Force
Write-Host "Copied lib/* -> $libTarget"

Write-Host 'Deployment complete.' -ForegroundColor Green

if (-not $NoMonitor) {
    Start-Sleep -Seconds 2
    $portToUse = Resolve-SerialPort -RequestedPort $SerialPort
    Watch-SerialOutput -PortName $portToUse -Rate $BaudRate
}
