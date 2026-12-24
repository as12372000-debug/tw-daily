# 小龍蝦：在這台 Windows 上啟動（開機時自動跑）。
# 只聽本機 127.0.0.1，外面要經 Tailscale 才連得到。
$ErrorActionPreference = "Stop"
$dir = Join-Path $env:USERPROFILE "claw"
$token = [Environment]::GetEnvironmentVariable("OPENCLAW_GATEWAY_TOKEN", "User")
$gemini = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "User")
$model = [Environment]::GetEnvironmentVariable("CLAW_MODEL", "User")
$safe = [Environment]::GetEnvironmentVariable("CLAW_SAFE", "User")
if (-not $token) { throw "缺少金鑰，請先跑 claw-setup.ps1" }
if (-not $model) { $model = "google/gemini-3.5-flash" }
if ($safe -ne "0") { $safe = "1" }

$env:OPENCLAW_GATEWAY_TOKEN = $token
$env:GEMINI_API_KEY = $gemini
$env:OPENCLAW_STATE_DIR = Join-Path $dir "state"
$env:PORT = "7860"
$env:HOST = "127.0.0.1"
New-Item -ItemType Directory -Force $env:OPENCLAW_STATE_DIR | Out-Null

# 寫設定（金鑰不寫進檔案，開機時從環境變數讀）
$cfg = [ordered]@{
  gateway = [ordered]@{
    mode = "local"; port = 18789; bind = "loopback"
    auth = [ordered]@{ mode = "token"; token = '${OPENCLAW_GATEWAY_TOKEN}' }
    http = @{ endpoints = @{ chatCompletions = @{ enabled = $true } } }
  }
  agents = @{ defaults = @{ model = @{ primary = $model } } }
}
if ($safe -eq "1") {
  # 安全模式：小龍蝦不能在這台電腦下指令、不能讀寫檔案
  $cfg.tools = [ordered]@{ profile = "coding"; deny = @("group:runtime", "group:fs") }
}
$json = $cfg | ConvertTo-Json -Depth 10
[IO.File]::WriteAllText((Join-Path $env:OPENCLAW_STATE_DIR "openclaw.json"), $json)

# 關掉舊的再開新的
Get-CimInstance Win32_Process | Where-Object {
  $_.CommandLine -and ($_.CommandLine -match "claw\\proxy\.mjs" -or $_.CommandLine -match "openclaw.*gateway")
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

$oc = Join-Path $env:APPDATA "npm\openclaw.cmd"
if (-not (Test-Path $oc)) { $oc = "openclaw.cmd" }
$logs = Join-Path $dir "logs"
New-Item -ItemType Directory -Force $logs | Out-Null
Start-Process -WindowStyle Hidden -FilePath $oc -ArgumentList "gateway", "--port", "18789" `
  -RedirectStandardOutput (Join-Path $logs "gateway.log") -RedirectStandardError (Join-Path $logs "gateway-err.log")
Start-Process -WindowStyle Hidden -FilePath "node" -ArgumentList ('"' + (Join-Path $dir "proxy.mjs") + '"') `
  -RedirectStandardOutput (Join-Path $logs "proxy.log") -RedirectStandardError (Join-Path $logs "proxy-err.log")
Write-Host "小龍蝦啟動中，一分鐘後可用。本機測試：http://127.0.0.1:7860/"
