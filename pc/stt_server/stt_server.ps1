# pd-dog 원격 STT 서버 (Windows, 담당 B). sherpa-onnx 공식 offline websocket server + SenseVoiceSmall.
# 설치·사용법: pc/stt_server/README.md. Pi 쪽: pi/app/adapters/remote_stt.py (.env STT_BACKEND=remote).
# 시스템 설정(방화벽·전원·자동 실행)은 바꾸지 않는다. 음성은 저장하지 않는다 (서버 로그는 접속 기록만).
# 기본 위치: 이 폴더의 venv\ (서버 exe), models\ (모델), logs\ (로그). 셋 다 커밋하지 않음.
#
#   powershell -ExecutionPolicy Bypass -File stt_server.ps1 start    # 백그라운드 실행 (창 없음, 꺼지면 자동 재시작)
#   powershell -ExecutionPolicy Bypass -File stt_server.ps1 status   # 상태 + Pi .env에 넣을 주소 + 점검
#   powershell -ExecutionPolicy Bypass -File stt_server.ps1 stop
#   powershell -ExecutionPolicy Bypass -File stt_server.ps1 run      # 앞에서 실행 (Ctrl+C로 중지, 문제 확인용)
#   -Exe <서버 exe 경로> -ModelDir <모델 폴더>로 다른 위치 지정 가능 (start에 주면 감시 루프에도 전달)
param(
    [Parameter(Position = 0)][ValidateSet('start', 'stop', 'status', 'run', 'loop')][string]$Action = 'status',
    [int]$Port = 6006,
    [int]$Threads = 2,
    [string]$ModelDir = '',
    [string]$Exe = ''
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Root) { throw "스크립트 위치를 알 수 없음 (-File로 실행하세요)" }
if (-not $ModelDir) { $ModelDir = "$Root\models\sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17" }
$LogDir = "$Root\logs"
$StopFlag = "$LogDir\stop.flag"
$PidFile = "$LogDir\loop.pid"
$SrvPidFile = "$LogDir\server.pid"
New-Item -ItemType Directory -Force $LogDir | Out-Null

function Find-Exe {
    if ($Exe) { return $Exe }
    foreach ($c in @("$Root\venv\Scripts\sherpa-onnx-offline-websocket-server.exe",
                     "$Root\bin\sherpa-onnx-offline-websocket-server.exe")) {
        if (Test-Path $c) { return $c }
    }
    throw "서버 실행 파일 없음. README의 설치 단계를 먼저 하세요."
}

function Get-ServerArgs {
    foreach ($f in @('model.int8.onnx', 'tokens.txt')) {
        if (-not (Test-Path "$ModelDir\$f")) { throw "모델 파일 없음: $ModelDir\$f" }
    }
    # Pi adapters/sense_voice.py와 같은 인식 설정: language=ko, use_itn=True, num_threads=2
    return @("--port=$Port", "--tokens=$ModelDir\tokens.txt", "--sense-voice-model=$ModelDir\model.int8.onnx",
             '--sense-voice-language=ko', '--sense-voice-use-itn=true', "--num-threads=$Threads",
             "--log-file=$LogDir\server.log")
}

function Get-LoopProcess {
    if (-not (Test-Path $PidFile)) { return $null }
    $id = [int](Get-Content $PidFile)
    return Get-Process -Id $id -ErrorAction SilentlyContinue
}

switch ($Action) {
    'run' {
        & (Find-Exe) @(Get-ServerArgs)
    }
    'loop' {
        # start가 창 없이 띄우는 감시 루프. 서버가 꺼지면 3초 뒤 다시 띄운다. 실행 중에는 절전 진입을 막는다.
        Add-Type -Namespace PdDog -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f);'
        [PdDog.Power]::SetThreadExecutionState([uint32]'0x80000001') | Out-Null   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        $exe = Find-Exe; $srvArgs = Get-ServerArgs
        while (-not (Test-Path $StopFlag)) {
            $t = Get-Date
            Add-Content "$LogDir\loop.log" "$(Get-Date -Format s) 서버 시작"
            $p = Start-Process -FilePath $exe -ArgumentList $srvArgs -NoNewWindow -PassThru `
                 -RedirectStandardOutput "$LogDir\server.out" -RedirectStandardError "$LogDir\server.err"
            $null = $p.Handle   # 종료 코드를 읽으려면 핸들을 먼저 잡아야 함
            Set-Content $SrvPidFile $p.Id
            $p.WaitForExit()
            Add-Content "$LogDir\loop.log" "$(Get-Date -Format s) 서버 종료 (code $($p.ExitCode), $([int]((Get-Date) - $t).TotalSeconds)초 실행)"
            if (Test-Path $StopFlag) { break }
            Start-Sleep -Seconds 3
        }
        [PdDog.Power]::SetThreadExecutionState([uint32]'0x80000000') | Out-Null   # 절전 막기 해제
    }
    'start' {
        if (Get-LoopProcess) { Write-Output "이미 실행 중"; break }
        Find-Exe | Out-Null; Get-ServerArgs | Out-Null   # 파일 확인 먼저
        Remove-Item $StopFlag -ErrorAction SilentlyContinue
        $p = Start-Process powershell.exe -WindowStyle Hidden -PassThru -ArgumentList @(
            '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$($MyInvocation.MyCommand.Path)`"", 'loop',
            '-Port', $Port, '-Threads', $Threads, '-ModelDir', "`"$ModelDir`"", '-Exe', "`"$(Find-Exe)`"")
        Set-Content $PidFile $p.Id
        Write-Output "시작함 (감시 루프 PID $($p.Id)). 상태: stt_server.ps1 status"
    }
    'stop' {
        New-Item -ItemType File -Force $StopFlag | Out-Null
        $loop = Get-LoopProcess
        if (Test-Path $SrvPidFile) {
            Get-Process -Id ([int](Get-Content $SrvPidFile)) -ErrorAction SilentlyContinue |
                Where-Object { $_.ProcessName -eq 'sherpa-onnx-offline-websocket-server' } | Stop-Process -Force
            Remove-Item $SrvPidFile -ErrorAction SilentlyContinue
        }
        if ($loop) { $loop.WaitForExit(5000) | Out-Null; if (-not $loop.HasExited) { Stop-Process -Id $loop.Id -Force } }
        Remove-Item $PidFile -ErrorAction SilentlyContinue
        Write-Output "중지함"
    }
    'status' {
        $loop = Get-LoopProcess
        $srv = Get-Process sherpa-onnx-offline-websocket-server -ErrorAction SilentlyContinue
        $listen = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
        Write-Output ("감시 루프: " + $(if ($loop) { "실행 중 (PID $($loop.Id))" } else { "없음" }))
        Write-Output ("서버: " + $(if ($srv) { ($srv | ForEach-Object { "PID $($_.Id) 메모리 $([math]::Round($_.WorkingSet64/1MB))MB" }) -join ', ' } else { "없음" }))
        Write-Output ("포트 ${Port} 대기: " + $(if ($listen) { "예 ($(($listen.LocalAddress | Sort-Object -Unique) -join ', '))" } else { "아니오" }))
        Write-Output "`n[Pi .env에 넣을 주소 후보] (Pi와 같은 네트워크의 주소를 고르세요)"
        Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } | ForEach-Object {
            $prof = (Get-NetConnectionProfile -InterfaceIndex $_.InterfaceIndex -ErrorAction SilentlyContinue).NetworkCategory
            Write-Output "  STT_SERVER_URL=ws://$($_.IPv4Address.IPAddress):$Port   ($($_.InterfaceAlias), 네트워크 종류: $prof)"
        }
        Write-Output "  이름으로 쓸 때(확인 필요): STT_SERVER_URL=ws://$($env:COMPUTERNAME.ToLower()).local:$Port"
        Write-Output "`n[점검 - 읽기만 함]"
        $rules = Get-NetFirewallPortFilter -Protocol TCP -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -eq "$Port" } |
                 Get-NetFirewallRule -ErrorAction SilentlyContinue | Where-Object { $_.Enabled -eq 'True' -and $_.Direction -eq 'Inbound' }
        $exe = try { Find-Exe } catch { $null }
        $app = $null
        if ($exe) {
            $app = Get-NetFirewallApplicationFilter -ErrorAction SilentlyContinue | Where-Object { $_.Program -eq $exe } |
                   Get-NetFirewallRule -ErrorAction SilentlyContinue | Where-Object { $_.Direction -eq 'Inbound' -and $_.Enabled -eq 'True' }
        }
        # 포트와 프로그램이 둘 다 걸린 규칙은 포트 필터 목록에서 빠질 때가 있다 (RemoteAddress 변경 뒤 확인) → 프로그램 규칙 쪽에서도 찾는다
        $both = @($app | Where-Object { @(($_ | Get-NetFirewallPortFilter).LocalPort) -contains "$Port" })
        $rules = @(@($rules) + $both | Where-Object { $_ } | Sort-Object Name -Unique)
        Write-Output ("  방화벽 포트 규칙(TCP $Port 수신): " + $(if ($rules) { ($rules | ForEach-Object {
            $ra = (@(($_ | Get-NetFirewallAddressFilter).RemoteAddress) -join ',')
            "$($_.DisplayName) [$($_.Profile), $($_.Action), 허용 대상 $ra]" }) -join '; ' } else { "없음" }))
        Write-Output ("  방화벽 프로그램 규칙(서버 exe): " + $(if ($app) { ($app | ForEach-Object { "[$($_.Profile), $($_.Action)]" }) -join ' ' } else { "없음" }))
        if (-not $rules -and -not $app) { Write-Output "  → 허용 규칙이 없어 Pi에서 접속이 막힐 수 있음 (README 방화벽 단계)" }
        Write-Output "  → 규칙의 Profile이 위 '네트워크 종류'(Public/Private)를 포함해야 적용됨"
        $ac = (powercfg /query SCHEME_CURRENT SUB_SLEEP STANDBYIDLE | Select-String 'AC' | Select-Object -Last 1).ToString().Split(':')[-1].Trim()
        Write-Output "  절전 대기 시간(전원 연결, 초 단위 16진수): $ac  (감시 루프 실행 중에는 절전 진입을 막음. 노트북 덮개 닫기는 못 막음)"
    }
}
