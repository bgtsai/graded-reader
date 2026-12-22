# graded-reader 模型測試 v0.2.0
# 用途：在這台 PC 上自動下載 llama.cpp 與候選模型，把 test_texts.json 的段落改寫成 A2／B1／B2，
#       記錄改寫全文、速度、顯示卡記憶體，存成 results_<時間>.json（Claude 直接讀這個檔評比）。
# 執行：雙擊 run.bat。所有檔案都放在這支腳本所在的資料夾。
# 注意：PowerShell 5.1 讀不帶 BOM 的 UTF-8 會弄壞中文，這個檔要存成 UTF-8 with BOM。

$ScriptVersion = '0.2.0'
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12   # 5.1 預設可能沒開 TLS 1.2
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

# ---------- 設定（固定版本＋寫死 SHA-256，2026-12-22 查） ----------
$Cfg = @{
  Llama = @{ Url = 'https://github.com/ggml-org/llama.cpp/releases/download/b13418/llama-b13418-bin-win-vulkan-x64.zip'
             File = 'llama-b13418-bin-win-vulkan-x64.zip'; Size = 30913214
             Sha = 'a11727d76da7202156f9f06b46a06b043d09c6071465c590301c45f25cb8ea0a'; Dir = 'llama-b13418' }
  Server = ''   # 空白＝用上面下載的 llama-server.exe；測試模式可指定別的
  Models = @(
    @{ Id = 'gemma'; Name = 'Gemma 4 12B QAT Q4_0 (Google)'; File = 'gemma-4-12b-it-qat-q4_0.gguf'; Size = 6975879296
       Url = 'https://huggingface.co/google/gemma-4-12B-it-qat-q4_0-gguf/resolve/29d097773436b69ff9feafd636ab4cf873786537/gemma-4-12b-it-qat-q4_0.gguf'
       Sha = '93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b' },
    @{ Id = 'qwen'; Name = 'Qwen3.5-9B Q4_K_M (unsloth)'; File = 'Qwen3.5-9B-Q4_K_M.gguf'; Size = 5680522464
       Url = 'https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/3885219b6810b007914f3a7950a8d1b469d598a5/Qwen3.5-9B-Q4_K_M.gguf'
       Sha = '03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8' },
    @{ Id = 'ministral'; Name = 'Ministral 3 8B Instruct Q4_K_M'; File = 'Ministral-3-8B-Instruct-2512-Q4_K_M.gguf'; Size = 5198911904
       Url = 'https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512-GGUF/resolve/0102285ad796bd99af90f58de616092e5630e970/Ministral-3-8B-Instruct-2512-Q4_K_M.gguf'
       Sha = '33e7a72cf5e6e2cfc2f2847075acc013d68bba023e35310cef86b5cf8fdca761' }
  )
  ServerArgs = @('-ngl', '99', '-c', '8192', '-np', '1', '--reasoning', 'off')
  Temperature = 0.3
  Run = @('gemma')   # 這次只跑哪些模型（Id）；空陣列＝全部
  MaxTokens = 2000
}
# 雲端測試用：環境變數 GRT_CONFIG 指到一個 JSON，覆蓋 Server／Models／ServerArgs（不下載 llama.cpp）
if ($env:GRT_CONFIG) {
  $o = Get-Content -Raw -Encoding UTF8 $env:GRT_CONFIG | ConvertFrom-Json
  $Cfg.Run = @(); $Cfg.Server = $o.Server; $Cfg.ServerArgs = @($o.ServerArgs)
  $Cfg.Models = @($o.Models | ForEach-Object { @{ Id = $_.Id; Name = $_.Name; File = $_.File; Size = [long]$_.Size; Url = $_.Url; Sha = $_.Sha } })
}

$Levels = [ordered]@{
  'A2' = 'Use only very common words (about the 2,000 most common English words). Average sentence length 8-10 words; split any sentence longer than about 18 words. Use mostly simple sentences; avoid relative clauses and passive voice.'
  'B1' = 'Use common words (about the 3,500 most common English words). Average sentence length 12-14 words; split any sentence longer than about 25 words. At most one level of subordinate clause per sentence.'
  'B2' = 'Use everyday vocabulary (about the 5,000 most common English words), like a typical modern novel. Average sentence length 15-18 words; split any sentence longer than about 35 words.'
}
$SystemTpl = "You rewrite passages of English fiction into easier English for learners at CEFR level {LV}.`n" +
  "Keep every event, character, detail, the order of events, cause and effect, and the tone. " +
  "Do not summarize. Do not add or remove story content. Keep names of people and places unchanged. " +
  "Replace old-fashioned words and phrasing with natural modern English. Keep dialogue inside quotation marks.`n" +
  "Keep every concrete detail: numbers, objects, vehicles, animals, colors, places, times and who does what. You may say a detail in simpler words, but never drop it.`n" +
  "Level rules: {RULES}`n" +
  "Output format: the source sentences are numbered like [1], [2]. For every source sentence, output one line that starts " +
  "with the same number in brackets, followed by its rewrite (one or more sentences). Output every number, in order, and nothing else."

$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$LogFile = Join-Path $Root "run_$Stamp.log"
function Log([string]$m) { $l = (Get-Date -Format 'HH:mm:ss') + ' ' + $m; Write-Host $l; Add-Content -Path $LogFile -Value $l -Encoding UTF8 }

function Format-GB([long]$b) { '{0:N2} GB' -f ($b / 1GB) }   # 照 Windows 算法（1 GB＝1024³）

# ---------- 續傳下載＋驗 SHA-256 ----------
function Get-Verified($url, $dest, [long]$size, $sha) {
  if (Test-Path $dest) {
    Log "已有 $(Split-Path -Leaf $dest)，驗證雜湊中…"
    if ((Get-FileHash -Algorithm SHA256 $dest).Hash -eq $sha.ToUpper()) { Log '  雜湊正確'; return }
    Log '  雜湊不符，重新下載'; Remove-Item $dest
  }
  $part = "$dest.part"
  for ($try = 1; $try -le 5; $try++) {
    $have = 0; if (Test-Path $part) { $have = (Get-Item $part).Length }
    if ($have -ge $size) { break }
    try {
      $req = [Net.HttpWebRequest]::Create($url); $req.UserAgent = 'graded-reader-model-test'
      $req.Timeout = 60000; $req.ReadWriteTimeout = 60000
      if ($have -gt 0) { $req.AddRange([long]$have) }
      $resp = $req.GetResponse()
      if ($have -gt 0 -and [int]$resp.StatusCode -ne 206) { $resp.Close(); Remove-Item $part; $have = 0; continue }   # 伺服器不接受續傳就從頭
      $in = $resp.GetResponseStream(); $out = [IO.File]::Open($part, 'Append', 'Write')
      $buf = New-Object byte[] 1048576; $done = $have; $t0 = Get-Date; $last = Get-Date
      Log ("下載 $(Split-Path -Leaf $dest)（$(Format-GB $size)）" + $(if ($have) { "，從 $(Format-GB $have) 續傳" } else { '' }))
      while (($n = $in.Read($buf, 0, $buf.Length)) -gt 0) {
        $out.Write($buf, 0, $n); $done += $n
        if (((Get-Date) - $last).TotalSeconds -ge 10) {
          $mbps = ($done - $have) / 1MB / ((Get-Date) - $t0).TotalSeconds
          Log ('  {0:N1}%  {1:N1} MB/s' -f ($done * 100.0 / $size), $mbps); $last = Get-Date
        }
      }
      $out.Close(); $in.Close(); $resp.Close()
    } catch {
      Log "  下載中斷（第 $try 次）：$($_.Exception.Message)"
      if ($out) { $out.Close() }; Start-Sleep -Seconds 5
    }
  }
  if (-not (Test-Path $part) -or (Get-Item $part).Length -ne $size) { throw "下載失敗：$url" }
  Log '  驗證雜湊中…'
  if ((Get-FileHash -Algorithm SHA256 $part).Hash -ne $sha.ToUpper()) { Remove-Item $part; throw "雜湊不符（檔案已刪，重跑會重新下載）：$dest" }
  Move-Item $part $dest; Log '  雜湊正確'
}

# ---------- 顯示卡記憶體（nvidia-smi；沒有就略過） ----------
$Smi = (Get-Command nvidia-smi -ErrorAction SilentlyContinue).Source
function Get-Vram {
  if (-not $Smi) { return $null }
  try {
    $ErrorActionPreference = 'Continue'   # 函式內的區域設定，同上
    $l = (& $Smi --query-gpu=memory.used,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1) -split ','
    return @{ used_mib = [int]$l[0].Trim(); total_mib = [int]$l[1].Trim() }
  } catch { return $null }
}

function Get-FreePort { $l = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0); $l.Start(); $p = $l.LocalEndpoint.Port; $l.Stop(); $p }

function Invoke-Json($port, $key, $path, $body, $timeoutSec) {
  $bytes = [Text.Encoding]::UTF8.GetBytes(($body | ConvertTo-Json -Depth 10 -Compress))
  $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$port$path" -Method Post -Body $bytes `
       -ContentType 'application/json; charset=utf-8' -Headers @{ Authorization = "Bearer $key" } -TimeoutSec $timeoutSec
  # 5.1 的 .Content 可能用錯編碼解，直接從位元組用 UTF-8 解
  $ms = New-Object IO.MemoryStream; $r.RawContentStream.Position = 0; $r.RawContentStream.CopyTo($ms)
  return ([Text.Encoding]::UTF8.GetString($ms.ToArray()) | ConvertFrom-Json)
}

# ---------- 主流程 ----------
$Results = [ordered]@{ script_version = $ScriptVersion; started = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'); machine = @{}; models = @(); runs = @() }
try {
  Log "graded-reader 模型測試 v$ScriptVersion，資料夾：$Root"
  try {
    $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
    $Results.machine = [ordered]@{
      cpu = $cpu.Name; ram_gb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
      gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { "$($_.Name) / driver $($_.DriverVersion)" })
    }
  } catch { $Results.machine = @{ note = "讀不到硬體資訊：$($_.Exception.Message)" } }
  $drive = Get-PSDrive -Name ($Root.Substring(0, 1)) -ErrorAction SilentlyContinue
  $need = ($Cfg.Models | ForEach-Object { $_.Size } | Measure-Object -Sum).Sum + 200MB
  if ($drive -and $drive.Free -lt $need) {
    $have = 0; foreach ($m in $Cfg.Models) { $f = Join-Path $Root $m.File; if (Test-Path $f) { $have += (Get-Item $f).Length } }
    if ($drive.Free + $have -lt $need) { throw "磁碟空間不夠：需要約 $(Format-GB $need)，剩 $(Format-GB $drive.Free)" }
  }

  $texts = (Get-Content -Raw -Encoding UTF8 (Join-Path $Root 'test_texts.json') | ConvertFrom-Json).passages

  # llama.cpp
  if ($Cfg.Server) { $server = $Cfg.Server } else {
    $zip = Join-Path $Root $Cfg.Llama.File
    $dir = Join-Path $Root $Cfg.Llama.Dir
    $server = Join-Path $dir 'llama-server.exe'
    if (-not (Test-Path $server)) {
      Get-Verified $Cfg.Llama.Url $zip $Cfg.Llama.Size $Cfg.Llama.Sha
      $tmp = "$dir.tmp"; if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
      Expand-Archive -Path $zip -DestinationPath $tmp; Move-Item $tmp $dir
    }
  }
  # 模型全部先下載完，測試時不被下載拖慢
  foreach ($m in @($Cfg.Models | Where-Object { -not $Cfg.Run -or $Cfg.Run.Count -eq 0 -or $Cfg.Run -contains $_.Id })) { Get-Verified $m.Url (Join-Path $Root $m.File) $m.Size $m.Sha }

  # 找 Vulkan 裝置：只用一張，優先 NVIDIA（有內顯時 llama-server 預設會把模型分到兩張）
  $dev = $null
  try {
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'   # 5.1：Stop 時原生程式的 stderr 經 2>&1 會中斷
    $lines = & $server --list-devices 2>&1 | ForEach-Object { "$_" }
    $ErrorActionPreference = $eap
    $Results.machine.devices = @($lines | Where-Object { $_ -match '^\s+\S+: ' } | ForEach-Object { $_.Trim() })
    $hit = $lines | Where-Object { $_ -match '^\s+(Vulkan\d+): (.*)$' } | ForEach-Object { if ($_ -match '^\s+(Vulkan\d+): (.*)$') { @{ id = $Matches[1]; name = $Matches[2] } } }
    $nv = @($hit | Where-Object { $_.name -match 'NVIDIA|GeForce' })
    if ($nv.Count) { $dev = $nv[0].id } elseif (@($hit).Count) { $dev = @($hit)[0].id }
  } catch { Log "列出裝置失敗：$($_.Exception.Message)" }
  Log "使用裝置：$(if ($dev) { $dev } else { '（預設）' })"

  $Results.vram_before = Get-Vram   # 測試開始前（VoiceInputTW 開著的話會算在這裡）

  $runModels = @($Cfg.Models | Where-Object { -not $Cfg.Run -or $Cfg.Run.Count -eq 0 -or $Cfg.Run -contains $_.Id })
  foreach ($m in $runModels) {
    $port = Get-FreePort; $key = [guid]::NewGuid().ToString('N')
    $argList = @('-m', "`"$(Join-Path $Root $m.File)`"", '--host', '127.0.0.1', '--port', "$port", '--api-key', $key) + $Cfg.ServerArgs
    if ($dev) { $argList += @('-dev', $dev) }
    $slog = Join-Path $Root "server_$($m.Id)_$Stamp.log"
    Log "啟動 $($m.Name)"
    $t0 = Get-Date
    $spArgs = @{ FilePath = $server; ArgumentList = $argList; PassThru = $true; RedirectStandardOutput = "$slog.out"; RedirectStandardError = $slog }
    if ($env:OS -eq 'Windows_NT') { $spArgs.WindowStyle = 'Hidden' }   # Linux 的 pwsh 不支援 WindowStyle（雲端測試用）
    $p = Start-Process @spArgs
    $mrec = [ordered]@{ id = $m.Id; name = $m.Name; file = $m.File }
    try {
      $ok = $false
      while (((Get-Date) - $t0).TotalSeconds -lt 900) {
        if ($p.HasExited) { throw "llama-server 結束了（代碼 $($p.ExitCode)），看 $slog" }
        try { $h = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$port/health" -TimeoutSec 5; if ($h.StatusCode -eq 200) { $ok = $true; break } } catch { }
        Start-Sleep -Milliseconds 500
      }
      if (-not $ok) { throw '載入超過 15 分鐘' }
      $mrec.load_s = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1)
      $mrec.vram_loaded = Get-Vram
      Log "  載入 $($mrec.load_s) 秒"
      # 暖機：Vulkan 第一次要編譯管線，不算進成績。v0.1.0 只送 8 token，第一個正式請求仍慢一倍（37 對 19 秒），
      # 改成送一段跟正式請求一樣長的改寫
      $w0 = Get-Date
      $wtext = ($texts[0].sentences | Select-Object -First 8 | ForEach-Object { $_.t }) -join ' '
      $null = Invoke-Json $port $key '/v1/chat/completions' @{ messages = @(@{ role = 'user'; content = "Rewrite in simple English:`n$wtext" }); max_tokens = 300; cache_prompt = $false } 900
      $mrec.warmup_s = [math]::Round(((Get-Date) - $w0).TotalSeconds, 1)
      $peak = 0
      foreach ($ps in $texts) {
        $i = 0; $src = ($ps.sentences | ForEach-Object { $i++; "[$i] $($_.t)" }) -join "`n"
        $user = 'Rewrite these sentences:' + "`n" + $src
        if ($ps.context) { $user = "Context (for reference only, do not rewrite):`n$($ps.context)`n`n" + $user }
        foreach ($lv in $Levels.Keys) {
          $body = @{ messages = @(@{ role = 'system'; content = $SystemTpl.Replace('{LV}', $lv).Replace('{RULES}', $Levels[$lv]) },
                                  @{ role = 'user'; content = $user })
                     temperature = $Cfg.Temperature; max_tokens = $Cfg.MaxTokens; cache_prompt = $false
                     chat_template_kwargs = @{ enable_thinking = $false } }
          $rec = [ordered]@{ model = $m.Id; passage = $ps.id; level = $lv }
          try {
            $r0 = Get-Date; $r = Invoke-Json $port $key '/v1/chat/completions' $body 900
            $rec.wall_s = [math]::Round(((Get-Date) - $r0).TotalSeconds, 1)
            $rec.content = $r.choices[0].message.content
            $rec.reasoning = $r.choices[0].message.reasoning_content
            $rec.finish = $r.choices[0].finish_reason
            $rec.timings = $r.timings
            $v = Get-Vram; if ($v) { $rec.vram_used_mib = $v.used_mib; if ($v.used_mib -gt $peak) { $peak = $v.used_mib } }
            Log ('  {0} {1}：{2} 秒，產生 {3} token，{4:N1} token/秒' -f $ps.id, $lv, $rec.wall_s, $r.timings.predicted_n, $r.timings.predicted_per_second)
          } catch { $rec.error = $_.Exception.Message; Log "  $($ps.id) $lv 失敗：$($rec.error)" }
          $Results.runs += $rec
        }
      }
      if ($peak) { $mrec.vram_peak_mib = $peak }
    } catch { $mrec.error = $_.Exception.Message; Log "  $($m.Name) 失敗：$($mrec.error)" }
    finally { if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force }; Start-Sleep -Seconds 2 }
    $Results.models += $mrec
  }
  $Results.finished = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')
} catch {
  $Results.fatal = $_.Exception.Message
  Log "錯誤：$($Results.fatal)"
}
$out = Join-Path $Root "results_$Stamp.json"
[IO.File]::WriteAllText($out, ($Results | ConvertTo-Json -Depth 12), (New-Object Text.UTF8Encoding $false))
Log "結果存在：$out"
Log '完成。可以關掉這個視窗，告訴 Claude 跑完了。'
