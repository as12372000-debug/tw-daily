# 小龍蝦：Windows 主機設定（第一次跑，或要更新時再跑一次）
# 用法：PowerShell 貼上
#   見 https://as12372000-debug.github.io/tw-daily/claw/setup.html 的指令
$ErrorActionPreference = "Stop"
$base = "https://as12372000-debug.github.io/tw-daily/claw"
$dir = Join-Path $env:USERPROFILE "claw"
New-Item -ItemType Directory -Force $dir | Out-Null

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
  Write-Host "還沒裝 Node.js：請先到 https://nodejs.org 裝 LTS 版，裝好後關掉這個視窗重開再跑一次。" -ForegroundColor Yellow
  return
}

Write-Host "1/4 安裝（或更新）小龍蝦…"
npm.cmd install -g openclaw@2026.9.2 --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw "安裝失敗，把上面的紅字拍給 Claude 看" }

Write-Host "2/4 下載轉接程式…"
Invoke-WebRequest "$base/space/proxy.mjs" -OutFile (Join-Path $dir "proxy.mjs") -UseBasicParsing
Invoke-WebRequest "$base/home/claw-run.ps1" -OutFile (Join-Path $dir "claw-run.ps1") -UseBasicParsing

Write-Host "3/4 金鑰"
$old = [Environment]::GetEnvironmentVariable("OPENCLAW_GATEWAY_TOKEN", "User")
if (-not $old) {
  $bytes = New-Object byte[] 24
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $tok = "claw_" + (($bytes | ForEach-Object { $_.ToString("x2") }) -join "")
  [Environment]::SetEnvironmentVariable("OPENCLAW_GATEWAY_TOKEN", $tok, "User")
  $old = $tok
}
if (-not [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "User")) {
  $g = Read-Host "貼上你的 Gemini 金鑰（AIza 開頭）"
  [Environment]::SetEnvironmentVariable("GEMINI_API_KEY", $g.Trim(), "User")
}

Write-Host "4/4 設定開機自動啟動…"
$startup = [Environment]::GetFolderPath("Startup")
$cmd = 'powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%USERPROFILE%\claw\claw-run.ps1"'
[IO.File]::WriteAllText((Join-Path $startup "claw.cmd"), "@echo off`r`n$cmd`r`n")

powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dir "claw-run.ps1")

Write-Host ""
Write-Host "完成。小龍蝦的金鑰（貼到手機網頁的「金鑰」）：" -ForegroundColor Green
Write-Host $old -ForegroundColor Cyan
Write-Host "下一步：照網頁說明用 Tailscale 開 https 網址（tailscale serve --bg 7860）。"
