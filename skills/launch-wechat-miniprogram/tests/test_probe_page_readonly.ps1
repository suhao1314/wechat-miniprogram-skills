param([string]$TemporaryRoot)

$ErrorActionPreference = 'Stop'

$workspace = (Resolve-Path (Join-Path $PSScriptRoot '../../../..')).Path
if (-not $TemporaryRoot) {
  $workspaceTemp = Join-Path $workspace '99-temp'
  $TemporaryRoot = if (Test-Path -LiteralPath $workspaceTemp -PathType Container) { $workspaceTemp } else { [IO.Path]::GetTempPath() }
}
if (-not [IO.Path]::IsPathRooted($TemporaryRoot)) { throw 'TemporaryRoot must be an absolute path.' }
New-Item -ItemType Directory -Path $TemporaryRoot -Force | Out-Null
$tempRoot = Join-Path $TemporaryRoot ('probe-page-regression-' + [guid]::NewGuid().ToString('N'))
$probeScript = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../wechat-page-qa/scripts/probe-page.ps1')).Path
$compareScript = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../scripts/compare-wechat-page.ps1')).Path
$passed = 0
$failed = 0
$skipped = 0
$failures = [System.Collections.Generic.List[string]]::new()

function Assert-True([bool]$condition, [string]$message) {
  if (-not $condition) { throw $message }
}

function Reset-Calls {
  Set-Content -LiteralPath $script:callLog -Value '' -Encoding utf8
}

function Read-Calls {
  if (-not (Test-Path -LiteralPath $script:callLog)) { return @() }
  return @(Get-Content -LiteralPath $script:callLog | Where-Object { $_ } | ForEach-Object { $_ | ConvertFrom-Json })
}

function Invoke-Probe([string[]]$ExtraArgs) {
  $result = $null
  $errorText = ''
  try {
    if ($ExtraArgs -contains '-ReadErrorsOnly') {
      $result = & $script:probeScript -ClientName Codex -ProjectPath $script:projectPath -CliPath $script:fakeCli -ReadErrorsOnly -Approved 2>&1
    } elseif ($ExtraArgs -contains '-CurrentPageOnly') {
      $pageIndex = [Array]::IndexOf($ExtraArgs,'-Page')
      $selectorIndex = [Array]::IndexOf($ExtraArgs,'-Selector')
      $outputIndex = [Array]::IndexOf($ExtraArgs,'-OutputDirectory')
      $probeArgs = @{ ClientName='Codex'; ProjectPath=$script:projectPath; CliPath=$script:fakeCli; CurrentPageOnly=$true; OutputDirectory=$ExtraArgs[$outputIndex+1]; Approved=$true }
      if ($pageIndex -ge 0) { $probeArgs.Page = $ExtraArgs[$pageIndex+1] }
      if ($selectorIndex -ge 0) { $probeArgs.Selector = $ExtraArgs[$selectorIndex+1] }
      $result = & $script:probeScript @probeArgs 2>&1
    }
  } catch { $errorText = $_.Exception.Message }
  [pscustomobject]@{ result=$result; errorText=$errorText }
}

function Invoke-IsolatedProbe([string[]]$ExtraArgs) {
  $result = $null
  $errorText = ''
  try {
    $outputIndex = [Array]::IndexOf($ExtraArgs,'-OutputDirectory')
    $probeArgs = @{
      ClientName = 'Codex'
      ProjectPath = $script:aiProjectPath
      UserProjectPath = $script:userProjectPath
      CliPath = $script:fakeCli
      Page = 'pages/orders/index'
      Selector = '.root'
      OutputDirectory = $ExtraArgs[$outputIndex + 1]
      Approved = $true
    }
    if ($ExtraArgs -contains '-OpenIfConfirmedAbsent') { $probeArgs.OpenIfConfirmedAbsent = $true }
    $result = & $script:probeScript @probeArgs 2>&1
  } catch { $errorText = $_.Exception.Message }
  [pscustomobject]@{ result=$result; errorText=$errorText }
}

function Get-ProjectArgument($Call) {
  $projectIndex = [Array]::IndexOf([string[]]$Call.args, '--project')
  if ($projectIndex -lt 0) { return $null }
  return [string]$Call.args[$projectIndex + 1]
}

function Run-Case([string]$name, [scriptblock]$body) {
  try { & $body; $script:passed++; Write-Host "PASS $name" }
  catch [System.PlatformNotSupportedException] { $script:skipped++; Write-Host "SKIP $name - $($_.Exception.Message)" }
  catch { $script:failed++; $script:failures.Add("$name`: $($_.Exception.Message)"); Write-Host "FAIL $name - $($_.Exception.Message)" }
}

New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null
try {
  $script:projectPath = Join-Path $tempRoot 'fake-project'
  $script:aiProjectPath = $script:projectPath
  $script:userProjectPath = Join-Path $tempRoot 'fake-user-project'
  $fakeBin = Join-Path $tempRoot 'fake-cli'
  New-Item -ItemType Directory -Path $script:projectPath,$script:userProjectPath,$fakeBin -Force | Out-Null
  $skillDir = Join-Path $fakeBin 'resources/app.asar.unpacked/wechatide-skill'
  New-Item -ItemType Directory -Path $skillDir -Force | Out-Null
  Set-Content -LiteralPath (Join-Path $skillDir 'SKILL.md') -Value "---`nversion: 0.3.11`n---" -Encoding utf8
  $script:callLog = Join-Path $tempRoot 'calls.jsonl'
  $fakePython = Join-Path $tempRoot 'fake_cli.py'
  $fakeSource = @'
import json, os, pathlib, sys
args = sys.argv[1:]
tool = args[2] if len(args) > 2 else ""
state = pathlib.Path(os.environ["WECHAT_FAKE_LOG"])
with state.open("a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args}, ensure_ascii=False) + "\n")
mode = os.environ.get("WECHAT_FAKE_MODE", "normal")
route = os.environ.get("WECHAT_FAKE_ROUTE", "pages/home/home")
project = args[args.index("--project") + 1] if "--project" in args else ""
ai_project = os.environ.get("WECHAT_FAKE_AI_PROJECT", "")
user_project = os.environ.get("WECHAT_FAKE_USER_PROJECT", "")
isolated_mode = mode.startswith("isolated-")
if isolated_mode and project == user_project:
    state.with_suffix(".user-project-touched").write_text(tool, encoding="utf-8")
if tool == "check_wechatide_status":
    result = {"success": True, "loginExpired": False, "versionRelation": "equal", "cliTokenRequired": False}
elif tool == "automation_runtime_info":
    if mode == "runtime-fail":
        print(json.dumps({"ok": False, "message": "runtime failed SECRET_PRIVATE_VALUE"}))
        sys.exit(0)
    if mode == "appid-error":
        print(json.dumps({"ok": False, "error": {"code": "APPID_ERROR", "message": "SECRET_PRIVATE_VALUE account payload"}}))
        sys.exit(0)
    if mode == "isolated-appid-error" and project == ai_project:
        print(json.dumps({"ok": False, "error": {"code": "APPID_ERROR", "message": "SECRET_PRIVATE_VALUE account payload"}}))
        sys.exit(0)
    if mode == "legacy-unopened":
        opened = state.with_suffix(".legacy-opened")
        result = {"currentPage": {"path": route if opened.exists() else ""}}
    elif isolated_mode and project == ai_project:
        opened = state.with_suffix(".ai-opened")
        route_file = state.with_suffix(".ai-route")
        if mode == "isolated-unopened" and not opened.exists():
            result = {"currentPage": {"path": ""}}
        elif route_file.exists():
            result = {"currentPage": {"path": route_file.read_text(encoding="utf-8")}}
        else:
            result = {"currentPage": {"path": os.environ.get("WECHAT_FAKE_AI_ROUTE", "pages/home/home")}}
    elif isolated_mode and project == user_project:
        result = {"currentPage": {"path": os.environ.get("WECHAT_FAKE_USER_ROUTE", "pages/user/draft")}}
    if mode == "route-change" and state.with_suffix(".route-count").exists():
        result = {"currentPage": {"path": "pages/other/other"}}
    elif not isolated_mode and mode != "legacy-unopened":
        result = {"currentPage": {"path": route}}
    if mode == "route-change":
        state.with_suffix(".route-count").write_text("seen", encoding="utf-8")
elif tool == "get_simulator_console":
    if mode == "console-fail":
        print("simulator failure SECRET_PRIVATE_VALUE", file=sys.stderr)
        sys.exit(9)
    if mode == "console-empty":
        result = ""
    elif mode == "console-info":
        result = {"output": "1:page ready"}
    elif mode == "console-unknown":
        result = {"unexpected": "SECRET_PRIVATE_VALUE"}
    elif mode == "console-unnumbered":
        result = "TypeError: SECRET_PRIVATE_VALUE\nat load (D:/private/user-profile.js?token=PRIVATE_QUERY:42:9)\n"
    else:
        result = "12:TypeError: Cannot read properties of undefined (reading 'SECRET_PRIVATE_VALUE')\n13:    at load (D:/private/user-profile.js:42:9)\n"
elif tool == "simulator_screenshot":
    try:
        target = args[args.index("--path") + 1]
        image_source = os.environ.get("WECHAT_FAKE_SCREENSHOT", "")
        if image_source:
            pathlib.Path(target).write_bytes(pathlib.Path(image_source).read_bytes())
        else:
            pathlib.Path(target).write_bytes(b"fake-jpeg")
    except Exception as e:
        print(str(e), file=sys.stderr)
        sys.exit(2)
    result = {"imageWidth": 320, "imageHeight": 640}
elif tool == "simulator_open_page":
    if isolated_mode and project == ai_project:
        state.with_suffix(".ai-route").write_text(args[args.index("--page") + 1], encoding="utf-8")
    result = {"success": True}
elif tool == "open_project_window":
    if isolated_mode and project == ai_project:
        state.with_suffix(".ai-opened").write_text("opened", encoding="utf-8")
    if mode == "legacy-unopened":
        state.with_suffix(".legacy-opened").write_text("opened", encoding="utf-8")
    result = {"success": True}
elif tool in ("automation_evaluate", "simulator_refresh", "automation_navigate"):
    result = {"success": True}
else:
    result = {"success": True}
print(json.dumps({"ok": True, "result": result}, ensure_ascii=False))
'@
  Set-Content -LiteralPath $fakePython -Value $fakeSource -Encoding utf8
  $script:fakeCli = Join-Path $fakeBin 'wechatide.cmd'
  $pythonPath = (Get-Command python.exe).Source
  Set-Content -LiteralPath $script:fakeCli -Value "@echo off`r`n`"$pythonPath`" `"$fakePython`" %*`r`nexit /b %errorlevel%`r`n" -Encoding ascii
  $validJpeg = Join-Path $tempRoot 'valid-comparison-source.jpg'
  $jpegGenerator = Join-Path $tempRoot 'generate-valid-jpeg.cjs'
  $jpegPackage = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../tools/visual-regression/node_modules/jpeg-js')).Path
  Set-Content -LiteralPath $jpegGenerator -Encoding utf8 -Value @'
const fs = require('fs');
const jpeg = require(process.argv[2]);
const width = 2;
const height = 2;
const data = Buffer.alloc(width * height * 4, 255);
fs.writeFileSync(process.argv[3], jpeg.encode({ data, width, height }, 90).data);
'@
  & (Get-Command node -ErrorAction Stop).Source $jpegGenerator $jpegPackage $validJpeg
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $validJpeg -PathType Leaf)) { throw 'Could not create the valid JPEG fixture for visual comparison.' }
  $env:WECHAT_FAKE_LOG = $script:callLog
  $env:WECHAT_FAKE_MODE = 'normal'
  $env:WECHAT_FAKE_ROUTE = 'pages/home/home'
  $env:WECHAT_FAKE_AI_PROJECT = $script:aiProjectPath
  $env:WECHAT_FAKE_USER_PROJECT = $script:userProjectPath
  $env:WECHAT_FAKE_AI_ROUTE = 'pages/home/home'
  $env:WECHAT_FAKE_USER_ROUTE = 'pages/user/draft'

  Run-Case 'read current route and console without navigating' {
    Reset-Calls
    $r = Invoke-Probe @('-ReadErrorsOnly')
    Assert-True (-not $r.errorText) "Unexpected failure: $($r.errorText)"
    $calls = Read-Calls
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'get_simulator_console' }).Count -gt 0) 'No console query was issued.'
    Assert-True (@($calls | Where-Object { $_.args[2] -match 'navigate|open_page|refresh|open_project_window|simulator_screenshot' }).Count -eq 0) 'Read-only error path caused navigation, opened a window or captured a page.'
    $json = ($r.result | ConvertTo-Json -Depth 10 -Compress)
    Assert-True ($r.result.status -eq 'matches' -and $r.result.matches[0].summary.category -eq 'TypeError') "Expected a classified error result, got $json"
    Assert-True ($r.result.matches[0].summary.reason -eq '读取属性时对象为空') 'Expected a readable, redacted error reason.'
    Assert-True ($json -notmatch 'SECRET_PRIVATE_VALUE|D:/private/|TypeError:') 'Raw private console text escaped the summary.'
    Assert-True ($json -match 'user-profile.js' -and $json -match '42') 'Safe source basename and line were not retained.'
  }

  Run-Case 'current-page-only mismatch exits without navigation' {
    Reset-Calls; $env:WECHAT_FAKE_ROUTE = 'pages/other/other'
    $out = Join-Path $tempRoot 'mismatch-captures'
    $r = Invoke-Probe @('-CurrentPageOnly','-Page','pages/home/home','-Selector','.root','-OutputDirectory',$out)
    Assert-True ($r.errorText -match 'does not match') "Expected route mismatch stop, got '$($r.errorText)'"
    $calls = Read-Calls
    Assert-True (@($calls | Where-Object { $_.args[2] -match 'navigate|open_page|refresh|open_project_window|simulator_screenshot' }).Count -eq 0) 'Mismatch triggered navigation or screenshot.'
  }

  Run-Case 'current-page-only captures when route already matches' {
    Reset-Calls; $env:WECHAT_FAKE_ROUTE = 'pages/home/home'
    $out = Join-Path $tempRoot 'same-page-captures'
    $r = Invoke-Probe @('-CurrentPageOnly','-Page','pages/home/home','-Selector','.root','-OutputDirectory',$out)
    Assert-True (-not $r.errorText) "Unexpected capture failure: $($r.errorText)"
    $calls = Read-Calls
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'simulator_screenshot' }).Count -eq 1) ("Expected one internal simulator screenshot. Calls: " + ($calls | ConvertTo-Json -Depth 5 -Compress))
    Assert-True (@($calls | Where-Object { $_.args[2] -match 'navigate|open_page|refresh|open_project_window' }).Count -eq 0) 'Same-page capture navigated or refreshed.'
    Assert-True ((Get-ChildItem -LiteralPath $out -File).Count -eq 1) 'Expected one temporary screenshot artifact.'
  }

  Run-Case 'current-page-only successfully captures current route without page or selector and does not foreground window' {
    Reset-Calls; $env:WECHAT_FAKE_ROUTE = 'pages/home/home'; $env:WECHAT_FAKE_MODE = 'normal'
    $out = Join-Path $tempRoot 'implicit-current-route-captures'
    $r = Invoke-Probe @('-CurrentPageOnly','-OutputDirectory',$out)
    Assert-True (-not $r.errorText) "Unexpected current-route capture failure: $($r.errorText)"
    Assert-True ($r.result.route -eq 'pages/home/home') "Expected current route in result, got '$($r.result.route)'"
    $calls = Read-Calls
    $shot = @($calls | Where-Object { $_.args[2] -eq 'simulator_screenshot' })
    Assert-True ($shot.Count -eq 1) 'Expected exactly one screenshot request.'
    Assert-True (@($shot[0].args | Where-Object { $_ -eq '--wait-for-selector' }).Count -eq 0) 'Screenshot request unexpectedly included a selector.'
    Assert-True (@($calls | Where-Object { $_.args[2] -match 'navigate|open_page|refresh|open_project_window|focus|foreground|activate' }).Count -eq 0) 'Current-route capture changed page or foregrounded a window.'
    Assert-True ((Get-ChildItem -LiteralPath $out -File).Count -eq 1) 'Expected the successful screenshot artifact.'
  }

  Run-Case 'current-page-only uses current route without selector and discards image if route changes' {
    Reset-Calls; $env:WECHAT_FAKE_MODE = 'route-change'; $env:WECHAT_FAKE_ROUTE = 'pages/home/home'
    Remove-Item -LiteralPath ([IO.Path]::ChangeExtension($script:callLog,'.route-count')) -Force -ErrorAction SilentlyContinue
    $out = Join-Path $tempRoot 'route-change-captures'
    $r = Invoke-Probe @('-CurrentPageOnly','-OutputDirectory',$out)
    Assert-True ($r.errorText -match 'discarded') "Expected changed-route rejection, got '$($r.errorText)'"
    $calls = Read-Calls
    $shot = @($calls | Where-Object { $_.args[2] -eq 'simulator_screenshot' })
    Assert-True ($shot.Count -eq 1) 'Expected one screenshot attempt before detecting route change.'
    Assert-True (@($shot[0].args | Where-Object { $_ -eq '--wait-for-selector' }).Count -eq 0) 'Omitting selector must omit the selector flag.'
    Assert-True (-not (Test-Path -LiteralPath $out) -or @(Get-ChildItem -LiteralPath $out -File).Count -eq 0) 'Screenshot from a changed route was left behind.'
    Assert-True (@($calls | Where-Object { $_.args[2] -match 'navigate|open_page|refresh|open_project_window' }).Count -eq 0) 'Current-page capture navigated or opened a window.'
    $env:WECHAT_FAKE_MODE = 'normal'
  }

  Run-Case 'current-page-only refuses unknown route without opening a window' {
    Reset-Calls; $env:WECHAT_FAKE_ROUTE = '../unknown route'
    $out = Join-Path $tempRoot 'unknown-route-captures'
    $r = Invoke-Probe @('-CurrentPageOnly','-OutputDirectory',$out)
    Assert-True ($r.errorText -match 'Runtime unavailable|unknown or invalid') "Expected unknown-route stop, got '$($r.errorText)'"
    $calls = Read-Calls
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'simulator_screenshot' }).Count -eq 0) 'Unknown route must not be captured.'
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'open_project_window' }).Count -eq 0) 'Unknown route must not open a window.'
    Assert-True (-not (Test-Path -LiteralPath $out)) 'Unknown-route stop created an output directory.'
    $env:WECHAT_FAKE_ROUTE = 'pages/home/home'
  }

  Run-Case 'APPID_ERROR remains actionable for current-page capture while error-only mode still reads console' {
    Reset-Calls; $env:WECHAT_FAKE_MODE = 'appid-error'; $env:WECHAT_FAKE_ROUTE = 'pages/home/home'
    $out = Join-Path $tempRoot 'appid-error-captures'
    $capture = Invoke-Probe @('-CurrentPageOnly','-OutputDirectory',$out)
    Assert-True ($capture.errorText -match 'APPID_ERROR' -and $capture.errorText -match 'AppID and configuration') "Expected safe, actionable APPID_ERROR message, got '$($capture.errorText)'"
    Assert-True ($capture.errorText -notmatch 'SECRET_PRIVATE_VALUE|account payload') 'Raw runtime error payload escaped.'
    $calls = Read-Calls
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'get_simulator_console' }).Count -eq 0) 'Current-page APPID_ERROR was overwritten by a console query.'
    Assert-True (@($calls | Where-Object { $_.args[2] -match 'simulator_screenshot|open_project_window' }).Count -eq 0) 'APPID_ERROR must stop before screenshot or opening a window.'

    Reset-Calls
    $readOnly = Invoke-Probe @('-ReadErrorsOnly')
    Assert-True (-not $readOnly.errorText) "ReadErrorsOnly should continue to logs after APPID_ERROR: $($readOnly.errorText)"
    $calls = Read-Calls
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'get_simulator_console' }).Count -gt 0) 'ReadErrorsOnly no longer attempted the console query.'
    Assert-True (@($calls | Where-Object { $_.args[2] -match 'simulator_screenshot|open_project_window' }).Count -eq 0) 'ReadErrorsOnly caused screenshot or window opening.'
    $env:WECHAT_FAKE_MODE = 'normal'
  }

  Run-Case 'error-only path works when page stack is unreadable' {
    Reset-Calls; $env:WECHAT_FAKE_MODE = 'runtime-fail'
    $r = Invoke-Probe @('-ReadErrorsOnly')
    Assert-True (-not $r.errorText) "Error-only read depended on page stack: $($r.errorText)"
    $calls = Read-Calls
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'get_simulator_console' }).Count -gt 0) 'Unreadable page state prevented the error query.'
    Assert-True (@($calls | Where-Object { $_.args[2] -match 'navigate|open_page|refresh|open_project_window|simulator_screenshot' }).Count -eq 0) 'Error query caused navigation, opened a window or captured a page.'
    $json = ($r.result | ConvertTo-Json -Depth 10 -Compress)
    Assert-True ($json -match '"status":"matches"') "Console errors were not returned when page state was unreadable: $json"
    Assert-True ($json -notmatch 'SECRET_PRIVATE_VALUE') 'Runtime failure details leaked into result.'
    $env:WECHAT_FAKE_MODE = 'normal'
  }

  Run-Case 'no matching console lines have explicit empty semantics' {
    Reset-Calls; $env:WECHAT_FAKE_MODE = 'console-empty'
    $r = Invoke-Probe @('-ReadErrorsOnly')
    Assert-True (-not $r.errorText) "Unexpected empty-log failure: $($r.errorText)"
    $json = ($r.result | ConvertTo-Json -Depth 10 -Compress)
    Assert-True ($json -match '"status":"empty"' -and $json -match 'console-empty') "Expected explicit empty status, got $json"
    $env:WECHAT_FAKE_MODE = 'normal'
  }

  Run-Case 'exception and split stack lines are summarized without private paths' {
    Reset-Calls; $env:WECHAT_FAKE_MODE = 'console-unnumbered'
    $r = Invoke-Probe @('-ReadErrorsOnly')
    $json = ($r.result | ConvertTo-Json -Depth 10 -Compress)
    Assert-True ($json -match '"status":"matches"' -and $json -match 'user-profile.js' -and $json -match '42') "Expected a safe summary for exception/stack lines, got $json"
    Assert-True ($json -notmatch 'SECRET_PRIVATE_VALUE|PRIVATE_QUERY|D:/private/|at load') 'Raw message or private path leaked.'
    $env:WECHAT_FAKE_MODE = 'normal'
  }

  Run-Case 'console query failure has read-failed semantics and withholds CLI details' {
    Reset-Calls; $env:WECHAT_FAKE_MODE = 'console-fail'
    $r = Invoke-Probe @('-ReadErrorsOnly')
    $json = ($r.result | ConvertTo-Json -Depth 10 -Compress)
    Assert-True (-not $r.errorText -and $json -match '"status":"read-failed"' -and $json -match 'environment-not-ready') "Expected read-failed result, got $($r.errorText) $json"
    Assert-True ($json -notmatch 'SECRET_PRIVATE_VALUE|simulator failure') 'Raw CLI failure details leaked.'
    $env:WECHAT_FAKE_MODE = 'normal'
  }

  foreach ($variant in @(@('console-info','no-matches'), @('console-unknown','unknown'))) {
    Run-Case "distinguish $($variant[0])" {
      $env:WECHAT_FAKE_MODE = $variant[0]
      $r = Invoke-Probe @('-ReadErrorsOnly')
      Assert-True ($r.result.status -eq $variant[1]) "Unexpected result for $($variant[0])"
      Assert-True (($r.result | ConvertTo-Json -Depth 10) -notmatch 'SECRET_PRIVATE_VALUE') 'Unexpected console payload leaked.'
    }
  }
  $env:WECHAT_FAKE_MODE = 'normal'

  Run-Case 'isolated AI test window opens once and controls only its own project' {
    Reset-Calls
    $env:WECHAT_FAKE_MODE = 'isolated-unopened'
    Remove-Item -LiteralPath ([IO.Path]::ChangeExtension($script:callLog,'.ai-opened')) -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath ([IO.Path]::ChangeExtension($script:callLog,'.ai-route')) -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath ([IO.Path]::ChangeExtension($script:callLog,'.user-project-touched')) -Force -ErrorAction SilentlyContinue
    $out = Join-Path $tempRoot 'isolated-first-captures'
    $r = Invoke-IsolatedProbe @('-OpenIfConfirmedAbsent','-OutputDirectory',$out)
    Assert-True (-not $r.errorText) "Unexpected isolated capture failure: $($r.errorText)"
    Assert-True ($r.result.isolatedProjectPath -eq $script:aiProjectPath -and $r.result.route -eq 'pages/orders/index') 'Isolated result did not identify the AI test project or target route.'
    $calls = Read-Calls
    $projectCalls = @($calls | Where-Object { $null -ne (Get-ProjectArgument $_) })
    Assert-True ($projectCalls.Count -gt 0) 'No project-scoped DevTools command was issued.'
    Assert-True (@($projectCalls | Where-Object { (Get-ProjectArgument $_) -ne $script:aiProjectPath }).Count -eq 0) 'A DevTools project command targeted the user project.'
    $open = @($calls | Where-Object { $_.args[2] -eq 'open_project_window' })
    Assert-True ($open.Count -eq 1) 'The AI test window should open once.'
    Assert-True ((Get-ProjectArgument $open[0]) -eq $script:aiProjectPath -and @($open[0].args | Where-Object { $_ -eq 'liteMode' }).Count -eq 1) 'The AI test window was not opened as the isolated lite simulator.'
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'simulator_open_page' }).Count -eq 1) 'The AI test window did not navigate to the requested page.'
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'simulator_screenshot' }).Count -eq 1) 'The AI test window did not create its own simulator screenshot.'
    Assert-True ((Get-ChildItem -LiteralPath $out -File).Count -eq 1) 'Expected exactly one isolated screenshot artifact.'
    Assert-True (-not (Test-Path -LiteralPath ([IO.Path]::ChangeExtension($script:callLog,'.user-project-touched')))) 'The user project draft was touched by a DevTools command.'
  }

  Run-Case 'isolated AI test window reuses its route and leaves the user simulator untouched' {
    Reset-Calls
    $env:WECHAT_FAKE_MODE = 'isolated-ready'
    Remove-Item -LiteralPath ([IO.Path]::ChangeExtension($script:callLog,'.ai-route')) -Force -ErrorAction SilentlyContinue
    $out = Join-Path $tempRoot 'isolated-reuse-captures'
    $r = Invoke-IsolatedProbe @('-OutputDirectory',$out)
    Assert-True (-not $r.errorText) "Unexpected isolated reuse failure: $($r.errorText)"
    $calls = Read-Calls
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'open_project_window' }).Count -eq 0) 'A reusable AI test window was opened again.'
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'simulator_open_page' }).Count -eq 1) 'The reusable AI test window did not navigate independently.'
    Assert-True (@($calls | Where-Object { (Get-ProjectArgument $_) -eq $script:userProjectPath }).Count -eq 0) 'The user simulator received an automation command.'
  }

  Run-Case 'isolated capture rejects a project beneath a junction ancestor before contacting DevTools' {
    $junctionSource = Join-Path $tempRoot 'junction-source'
    $junctionParent = Join-Path $tempRoot 'junction-parent'
    $junctionAiProject = Join-Path $junctionParent 'ai-project'
    New-Item -ItemType Directory -Path (Join-Path $junctionSource 'ai-project') -Force | Out-Null
    try {
      New-Item -ItemType Junction -Path $junctionParent -Target $junctionSource -ErrorAction Stop | Out-Null
    } catch {
      throw [System.PlatformNotSupportedException]::new('This environment could not create the temporary junction.')
    }
    try {
      Reset-Calls
      $errorText = ''
      try {
        & $script:probeScript -ClientName Codex -ProjectPath $junctionAiProject -UserProjectPath $script:userProjectPath -Page 'pages/orders/index' -Selector '.root' -OutputDirectory (Join-Path $tempRoot 'junction-isolated-captures') -CliPath $script:fakeCli -Approved 2>&1
      } catch { $errorText = $_.Exception.Message }
      Assert-True ($errorText -match 'junction or symbolic link') "Junction-ancestor project was not rejected: $errorText"
      Assert-True ((Read-Calls).Count -eq 0) 'Junction-ancestor project contacted DevTools.'
    } finally {
      if (Test-Path -LiteralPath $junctionParent) { Remove-Item -LiteralPath $junctionParent -Force }
    }
  }

  Run-Case 'existing single-project workflow can still explicitly open full mode' {
    Reset-Calls
    $env:WECHAT_FAKE_MODE = 'legacy-unopened'
    Remove-Item -LiteralPath ([IO.Path]::ChangeExtension($script:callLog,'.legacy-opened')) -Force -ErrorAction SilentlyContinue
    $out = Join-Path $tempRoot 'legacy-full-mode-captures'
    $result = $null
    $errorText = ''
    try {
      $result = & $script:probeScript -ClientName Codex -ProjectPath $script:projectPath -Page 'pages/home/home' -Selector '.root' -OutputDirectory $out -CliPath $script:fakeCli -OpenIfConfirmedAbsent -Approved 2>&1
    } catch { $errorText = $_.Exception.Message }
    Assert-True (-not $errorText) "Legacy full-mode flow unexpectedly failed: $errorText"
    Assert-True ($result.isolatedProjectPath -eq $null) 'Legacy single-project flow was mislabeled as isolated.'
    $calls = Read-Calls
    $open = @($calls | Where-Object { $_.args[2] -eq 'open_project_window' })
    Assert-True ($open.Count -eq 1 -and (Get-ProjectArgument $open[0]) -eq $script:projectPath) 'Legacy flow did not open its requested project once.'
    Assert-True (@($open[0].args | Where-Object { $_ -eq 'fullMode' }).Count -eq 1) 'Legacy explicit opening no longer uses fullMode.'
    $env:WECHAT_FAKE_MODE = 'normal'
  }

  Run-Case 'isolated capture refuses same or nested user project paths before contacting DevTools' {
    foreach ($unsafeUserPath in @($script:aiProjectPath, (Join-Path $script:aiProjectPath 'nested-user-project'))) {
      New-Item -ItemType Directory -Path $unsafeUserPath -Force | Out-Null
      Reset-Calls
      $errorText = ''
      try {
        & $script:probeScript -ClientName Codex -ProjectPath $script:aiProjectPath -UserProjectPath $unsafeUserPath -Page 'pages/orders/index' -Selector '.root' -OutputDirectory (Join-Path $tempRoot 'unsafe-isolated-captures') -CliPath $script:fakeCli -Approved 2>&1
      } catch { $errorText = $_.Exception.Message }
      Assert-True ($errorText -match 'separate sibling') "Unsafe project pairing was not rejected: $errorText"
      Assert-True ((Read-Calls).Count -eq 0) 'Unsafe project pairing contacted DevTools.'
    }
  }

  Run-Case 'isolated APPID_ERROR does not open or fall back to the user simulator' {
    Reset-Calls
    $env:WECHAT_FAKE_MODE = 'isolated-appid-error'
    $out = Join-Path $tempRoot 'isolated-appid-error-captures'
    $r = Invoke-IsolatedProbe @('-OpenIfConfirmedAbsent','-OutputDirectory',$out)
    Assert-True ($r.errorText -match 'APPID_ERROR' -and $r.errorText -notmatch 'SECRET_PRIVATE_VALUE') "Expected a safe isolated APPID_ERROR, got '$($r.errorText)'"
    $calls = Read-Calls
    Assert-True (@($calls | Where-Object { $_.args[2] -match 'open_project_window|simulator_open_page|simulator_screenshot' }).Count -eq 0) 'APPID_ERROR opened or drove a simulator.'
    Assert-True (@($calls | Where-Object { (Get-ProjectArgument $_) -eq $script:userProjectPath }).Count -eq 0) 'APPID_ERROR fell back to the user simulator.'
    $env:WECHAT_FAKE_MODE = 'normal'
  }

  Run-Case 'comparison passes the user project only into an approved isolated navigation run' {
    Reset-Calls
    $env:WECHAT_FAKE_MODE = 'isolated-unopened'
    Remove-Item -LiteralPath ([IO.Path]::ChangeExtension($script:callLog,'.ai-opened')) -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath ([IO.Path]::ChangeExtension($script:callLog,'.ai-route')) -Force -ErrorAction SilentlyContinue
    $baseline = Join-Path $tempRoot 'isolated-baseline.jpg'
    Copy-Item -LiteralPath $validJpeg -Destination $baseline
    $compareResult = $null
    $compareError = ''
    $env:WECHAT_FAKE_SCREENSHOT = $validJpeg
    try {
      $compareResult = & $compareScript -ClientName Codex -ProjectPath $script:aiProjectPath -UserProjectPath $script:userProjectPath -CliPath $script:fakeCli -Page 'pages/orders/index' -Selector '.root' -BaselinePath $baseline -OutputDirectory (Join-Path $tempRoot 'isolated-compare-output') -OpenIfConfirmedAbsent -AllowNavigation -Approved 2>&1
    } catch { $compareError = $_.Exception.Message
    } finally { Remove-Item Env:WECHAT_FAKE_SCREENSHOT -ErrorAction SilentlyContinue }
    Assert-True (-not $compareError) "Expected a successful valid-JPEG comparison, got '$compareError'"
    Assert-True ($compareResult.passed -eq $true -and $compareResult.changedPixels -eq 0) 'Identical isolated JPEG screenshots did not pass Pixelmatch with zero changed pixels.'
    $calls = Read-Calls
    Assert-True (@($calls | Where-Object { $_.args[2] -eq 'open_project_window' }).Count -eq 1) 'Comparison did not open the isolated AI simulator.'
    Assert-True (@($calls | Where-Object { (Get-ProjectArgument $_) -eq $script:userProjectPath }).Count -eq 0) 'Comparison used the user project for DevTools automation.'
    $env:WECHAT_FAKE_MODE = 'normal'
  }

    Run-Case 'compare entrypoint defaults to refusing a different current route' {
      Reset-Calls; $env:WECHAT_FAKE_ROUTE = 'pages/other/other'
      $baseline = Join-Path $tempRoot 'baseline.jpg'; [IO.File]::WriteAllBytes($baseline,[byte[]](1,2,3))
      $compareResult = $null; $compareError = ''
      try { $compareResult = & $compareScript -ClientName Codex -ProjectPath $script:projectPath -CliPath $script:fakeCli -Page 'pages/home/home' -Selector '.root' -BaselinePath $baseline -OutputDirectory (Join-Path $tempRoot 'compare-output') -Approved 2>&1 }
      catch { $compareError = $_.Exception.Message }
      Assert-True ($compareError -match 'does not match') 'Comparison must stop specifically for a route mismatch.'
      $calls = Read-Calls
      Assert-True (@($calls | Where-Object { $_.args[2] -eq 'automation_runtime_info' }).Count -gt 0) 'Comparison did not check the shared route.'
      Assert-True (@($calls | Where-Object { $_.args[2] -match 'navigate|open_page|refresh|open_project_window|simulator_screenshot' }).Count -eq 0) 'Compare mismatch navigated, opened or captured.'
    }
}
finally {
  Remove-Item Env:WECHAT_FAKE_LOG -ErrorAction SilentlyContinue
  Remove-Item Env:WECHAT_FAKE_MODE -ErrorAction SilentlyContinue
  Remove-Item Env:WECHAT_FAKE_ROUTE -ErrorAction SilentlyContinue
  Remove-Item Env:WECHAT_FAKE_AI_PROJECT -ErrorAction SilentlyContinue
  Remove-Item Env:WECHAT_FAKE_USER_PROJECT -ErrorAction SilentlyContinue
  Remove-Item Env:WECHAT_FAKE_AI_ROUTE -ErrorAction SilentlyContinue
  Remove-Item Env:WECHAT_FAKE_USER_ROUTE -ErrorAction SilentlyContinue
  Remove-Item Env:WECHAT_FAKE_SCREENSHOT -ErrorAction SilentlyContinue
  $resolvedTemp = [IO.Path]::GetFullPath($tempRoot)
  $resolvedTempRoot = [IO.Path]::GetFullPath((Resolve-Path -LiteralPath $TemporaryRoot).Path)
  if ([IO.Path]::GetDirectoryName($resolvedTemp) -ne $resolvedTempRoot.TrimEnd('\','/')) { throw 'Refusing to remove temporary test data outside the selected temporary root.' }
  if (Test-Path -LiteralPath $resolvedTemp) { Remove-Item -LiteralPath $resolvedTemp -Recurse -Force }
}

Write-Host "`nPassed: $passed; failed: $failed; skipped: $skipped"
if ($failures.Count) { $failures | ForEach-Object { Write-Host $_ }; exit 1 }
