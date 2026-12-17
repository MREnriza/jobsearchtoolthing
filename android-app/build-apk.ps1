# Build the APK with Capacitor/Gradle and copy it next to this script
# (JobTracker-android.apk signed release when the personal keystore below
# exists, otherwise JobTracker-android-debug.apk). Sideload that file.
#
# Prerequisites:
#   - Node.js 20+ (npm)              https://nodejs.org
#   - JDK 21 (Capacitor 7 requires Java 21 to compile)
#       e.g. portable zip: https://aka.ms/download-jdk/microsoft-jdk-21-windows-x64.zip
#       (extract under %TEMP%\jdk21\<jdk-dir> or install normally)
#   - Android SDK with platforms;android-35 + build-tools;35.0.0
#       default location %LOCALAPPDATA%\Android\Sdk, or set ANDROID_HOME.
#
# How it works: finds JDK 21 (existing JAVA_HOME first, then %TEMP%\jdk21
# and standard install folders - a stray JDK 17 in JAVA_HOME is skipped,
# not fatal), sets ANDROID_HOME, vendors PDF.js, runs `npx cap sync`,
# then builds assembleRelease when the personal keystore below exists
# (credentials passed via JOBTRACKER_* env vars, never hard-coded) or
# assembleDebug otherwise. Gradle is incremental - run
# `gradlew clean assembleRelease` in android\ for a from-scratch build.
# Safe under Windows PowerShell 5.1 as well as pwsh 7.
param()

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root

function Test-Java21([string]$JavaHome) {
    if (-not $JavaHome) { return $false }
    $java = Join-Path $JavaHome "bin\java.exe"
    if (-not (Test-Path $java)) { return $false }
    # java -version writes to stderr; under $ErrorActionPreference=Stop in
    # Windows PowerShell 5.1 that becomes a terminating NativeCommandError,
    # so relax it just for this probe.
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $ver = (& $java -version 2>&1 | Select-Object -First 1) -join ""
    $ErrorActionPreference = $prevEAP
    return ($ver -match '"21\.')
}

# --- JAVA_HOME (must be 21+) ---
if (-not (Test-Java21 $env:JAVA_HOME)) {
    $candidates = @()
    $tmpJdk = Join-Path $env:TEMP "jdk21"
    if (Test-Path $tmpJdk) { $candidates += Get-ChildItem $tmpJdk -Directory | ForEach-Object { $_.FullName } }
    $candidates += @(
        "C:\Program Files\Eclipse Adoptium\jdk-21*",
        "C:\Program Files\Microsoft\jdk-21*",
        "C:\Program Files\Java\jdk-21*",
        "C:\Program Files\Amazon Corretto\jdk21*"
    ) | ForEach-Object { Get-Item $_ -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName } }
    $found = $candidates | Where-Object { Test-Java21 $_ } | Select-Object -First 1
    if ($found) {
        $env:JAVA_HOME = $found
        Write-Host "Using JAVA_HOME=$found" -ForegroundColor Cyan
    } elseif (Get-Command java -ErrorAction SilentlyContinue) {
        throw "Found a java on PATH (or JAVA_HOME) but it is not JDK 21. Capacitor 7 needs Java 21 ('invalid source release: 21' otherwise). Install Temurin/Microsoft JDK 21 (https://aka.ms/download-jdk/microsoft-jdk-21-windows-x64.zip), extract it, and re-run - or set JAVA_HOME to a JDK 21."
    } else {
        throw "No JDK 21 found. Install one (https://aka.ms/download-jdk/microsoft-jdk-21-windows-x64.zip for a portable zip, extract under %TEMP%\jdk21) and re-run, or set JAVA_HOME to a JDK 21."
    }
}

# --- ANDROID_HOME ---
if (-not $env:ANDROID_HOME -and -not $env:ANDROID_SDK_ROOT) {
    $defaultSdk = Join-Path $env:LOCALAPPDATA "Android\Sdk"
    if (Test-Path (Join-Path $defaultSdk "platforms\android-35")) {
        $env:ANDROID_HOME = $defaultSdk
    } else {
        throw "Android SDK not found. Install the command-line tools + platforms;android-35 + build-tools;35.0.0 into %LOCALAPPDATA%\Android\Sdk (or set ANDROID_HOME), accept the licenses with sdkmanager, and re-run."
    }
}
if ($env:ANDROID_HOME) { $env:ANDROID_SDK_ROOT = $env:ANDROID_HOME }
Write-Host "ANDROID_HOME=$env:ANDROID_SDK_ROOT" -ForegroundColor Cyan

# --- Node deps + vendored pdf.js ---
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw "npm not found - install Node.js 20+ from https://nodejs.org" }
if (-not (Test-Path (Join-Path $root "node_modules"))) {
    Write-Host "npm install..." -ForegroundColor Cyan
    npm install
}
node tools/vendor_pdfjs.mjs
if (-not (Test-Path (Join-Path $root "android"))) {
    npx cap add android
}

# --- Sync web assets + build ---
Write-Host "cap sync..." -ForegroundColor Cyan
npx cap sync
if (-not (Test-Path (Join-Path $root "android\gradlew.bat"))) { throw "android/gradlew.bat missing - the Capacitor android platform was not generated. Run: npx cap add android" }

# Signed release when a personal keystore exists (see README: SECURITY -
# keep %LOCALAPPDATA%\JobTracker\jobtracker-release.keystore and its password
# file backed up privately; updates only install with the same key).
# Otherwise fall back to a debuggable debug build (development only).
$keystoreDir = Join-Path $env:LOCALAPPDATA "JobTracker"
$keystoreFile = Join-Path $keystoreDir "jobtracker-release.keystore"
$keystorePwFile = Join-Path $keystoreDir "keystore-password.txt"
if ((Test-Path $keystoreFile) -and (Test-Path $keystorePwFile)) {
    $env:JOBTRACKER_KEYSTORE = $keystoreFile
    $env:JOBTRACKER_KEYSTORE_PASSWORD = (Get-Content $keystorePwFile -Raw).Trim()
    $env:JOBTRACKER_KEY_ALIAS = "jobtracker"
    $buildTask = "assembleRelease"
    $builtApkRel = "android\app\build\outputs\apk\release\app-release.apk"
    $outApkName = "JobTracker-android.apk"
    Write-Host "Signing: personal release keystore found - building signed RELEASE (non-debuggable)" -ForegroundColor Cyan
} else {
    $buildTask = "assembleDebug"
    $builtApkRel = "android\app\build\outputs\apk\debug\app-debug.apk"
    $outApkName = "JobTracker-android-debug.apk"
    Write-Host "Signing: no personal keystore found - building DEBUG (debuggable, development only)" -ForegroundColor Yellow
}

Write-Host "gradlew $buildTask (first build downloads Gradle + dependencies)..." -ForegroundColor Cyan
Push-Location (Join-Path $root "android")
& .\gradlew.bat $buildTask --console=plain
$gradleExit = $LASTEXITCODE
Pop-Location
if ($gradleExit -ne 0) { throw "Gradle build failed (exit $gradleExit)." }

$apkSrc = Join-Path $root $builtApkRel
if (-not (Test-Path $apkSrc)) { throw "APK not found at $apkSrc" }
$apkDst = Join-Path $root $outApkName
Copy-Item $apkSrc $apkDst -Force
$sizeMb = [math]::Round((Get-Item $apkDst).Length / 1MB, 1)
Write-Host ""
Write-Host "Built: $apkDst ($sizeMb MB)" -ForegroundColor Green
Write-Host "Copy it to your Android phone and open it to install (allow installs from that source when prompted)."
