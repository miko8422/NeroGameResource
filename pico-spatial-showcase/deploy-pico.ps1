param(
    [string]$TargetIpPort = ""
)

$ErrorActionPreference = "Stop"
if (-not $env:JAVA_HOME -and (Test-Path "W:\Tools\jdk\jdk-21.0.13.1+2")) {
    $env:JAVA_HOME = "W:\Tools\jdk\jdk-21.0.13.1+2"
}
$Adb = "W:\Tools\Android\Sdk\platform-tools\adb.exe"
$Gradle = "W:\Tools\gradle\gradle-8.11.1\bin\gradle.bat"
$Apk = Join-Path $PSScriptRoot "app\build\outputs\apk\debug\app-debug.apk"

if (-not (Test-Path $Apk)) {
    Write-Host "[pico-spatial-showcase] APK not built yet; running gradle assembleDebug..." -ForegroundColor Cyan
    Push-Location $PSScriptRoot
    try {
        & $Gradle assembleDebug
        if ($LASTEXITCODE -ne 0) { throw "Gradle assembleDebug failed." }
    } finally {
        Pop-Location
    }
}

if ($TargetIpPort) {
    Write-Host "[pico-spatial-showcase] Connecting wireless ADB to $TargetIpPort..." -ForegroundColor Cyan
    & $Adb connect $TargetIpPort | Out-Host
}

$devicesRaw = & $Adb devices
$onlineSerial = ($devicesRaw | Select-String -Pattern "^(\S+)\s+device\b" | Select-Object -First 1).Matches.Value
if ($TargetIpPort) {
    $serial = $TargetIpPort
} elseif ($onlineSerial) {
    $serial = ($onlineSerial -split "\s+")[0]
} else {
    throw "No online PICO headset detected in 'adb devices'. Connect USB or run: .\deploy-pico.ps1 -TargetIpPort <PICO_IP>:5555"
}

Write-Host "[pico-spatial-showcase] Setting up adb reverse tunnel (tcp:3000 -> PC web-showcase :3000) on $serial..." -ForegroundColor Cyan
& $Adb -s $serial reverse tcp:3000 tcp:3000 | Out-Host

Write-Host "[pico-spatial-showcase] Installing Shared-Space Volumetric APK onto $serial..." -ForegroundColor Cyan
& $Adb -s $serial install -r $Apk | Out-Host

Write-Host "[pico-spatial-showcase] Launching Nero 3D Avatar Showcase in PICO OS 6 Shared Space (alongside PC Streaming!)..." -ForegroundColor Green
& $Adb -s $serial shell am start -n com.nero.spatialshowcase/.MainActivity | Out-Host
