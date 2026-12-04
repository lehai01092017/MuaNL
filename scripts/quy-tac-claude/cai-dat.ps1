# Cài quy tắc chung cho Claude Code trên máy này (chạy 1 lần trên mỗi máy):
#   - chép CLAUDE.md (bàn giao khi hạn mức 95%, ghi dự án + nén khi ngữ cảnh 80%) vào %USERPROFILE%\.claude\CLAUDE.md
#     (đã có file thì chỉ thêm phần còn thiếu, không xoá nội dung cũ)
#   - đặt env CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=80 trong %USERPROFILE%\.claude\settings.json (giữ các thiết lập khác)
$ErrorActionPreference = "Stop"
$dir = Join-Path $env:USERPROFILE ".claude"
New-Item -ItemType Directory -Force $dir | Out-Null
$src = Join-Path $PSScriptRoot "CLAUDE.md"
$dst = Join-Path $dir "CLAUDE.md"
$new = Get-Content $src -Raw -Encoding UTF8
if (Test-Path $dst) {
    $old = Get-Content $dst -Raw -Encoding UTF8
    if ($old -notmatch "Ngữ cảnh đạt 80%") {
        $body = $new -replace "^# Quy tắc chung \(mọi dự án\)\s*", ""
        if ($old -match "Bàn giao khi sắp hết hạn mức") { $body = "## 2." + ($body -split "## 2\.", 2)[1] }
        Set-Content $dst ($old.TrimEnd() + "`r`n`r`n" + $body) -Encoding UTF8
        Write-Host "Đã thêm quy tắc vào $dst"
    } else { Write-Host "$dst đã có quy tắc" }
} else {
    Copy-Item $src $dst
    Write-Host "Đã tạo $dst"
}
$sp = Join-Path $dir "settings.json"
$s = if (Test-Path $sp) { Get-Content $sp -Raw -Encoding UTF8 | ConvertFrom-Json } else { [pscustomobject]@{} }
if (-not $s.PSObject.Properties["env"]) { $s | Add-Member -NotePropertyName env -NotePropertyValue ([pscustomobject]@{}) }
if ($s.env.PSObject.Properties["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"]) { $s.env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE = "80" }
else { $s.env | Add-Member -NotePropertyName CLAUDE_AUTOCOMPACT_PCT_OVERRIDE -NotePropertyValue "80" }
$json = $s | ConvertTo-Json -Depth 20
[System.IO.File]::WriteAllText($sp, $json, (New-Object System.Text.UTF8Encoding $false))
Write-Host "Đã đặt tự nén ngữ cảnh ở 80% trong $sp. Mở lại Claude Code để áp dụng."
