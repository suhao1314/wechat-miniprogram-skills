[CmdletBinding(DefaultParameterSetName='Capture')]
param(
  [Parameter(Mandatory=$true)][ValidateNotNullOrEmpty()][string]$ClientName,
  [Parameter(Mandatory=$true)][string]$ProjectPath,
  [Parameter(ParameterSetName='Capture',Mandatory=$true)]
  [Parameter(ParameterSetName='CurrentPageOnly')]
  [ValidatePattern('^/?[a-zA-Z0-9_/-]+$')][string]$Page,
  [Parameter(ParameterSetName='Capture',Mandatory=$true)]
  [Parameter(ParameterSetName='CurrentPageOnly')]
  [string]$Selector,
  [Parameter(ParameterSetName='Capture',Mandatory=$true)]
  [Parameter(ParameterSetName='CurrentPageOnly',Mandatory=$true)]
  [string]$OutputDirectory,
  [Parameter(ParameterSetName='Capture')]
  [string]$UserProjectPath,
  [string]$CliPath,
  [Parameter(ParameterSetName='Capture')]
  [switch]$OpenIfConfirmedAbsent,
  [Parameter(ParameterSetName='CurrentPageOnly')]
  [switch]$CurrentPageOnly,
  [Parameter(ParameterSetName='ReadErrorsOnly',Mandatory=$true)]
  [switch]$ReadErrorsOnly,
  [switch]$Approved
)
$ErrorActionPreference = 'Stop'
if (-not $Approved) { throw 'User approval is required before accessing DevTools.' }
if ($ReadErrorsOnly -and ($OpenIfConfirmedAbsent -or $CurrentPageOnly)) { throw 'ReadErrorsOnly cannot be combined with window-control modes.' }
if ($CurrentPageOnly -and $OpenIfConfirmedAbsent) { throw 'CurrentPageOnly cannot be combined with OpenIfConfirmedAbsent.' }
if ($UserProjectPath -and $ReadErrorsOnly) { throw 'UserProjectPath is only used when capturing an isolated AI test project.' }

function Resolve-IsolatedProjectDirectory([string]$Path,[string]$Role) {
  $resolved = (Resolve-Path -LiteralPath $Path -ErrorAction Stop).ProviderPath
  $item = Get-Item -LiteralPath $resolved -Force -ErrorAction Stop
  if (-not $item.PSIsContainer) { throw "$Role must be a project directory." }
  $cursorItem = $item
  while ($null -ne $cursorItem) {
    if (($cursorItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
      throw "$Role or one of its parent directories is a junction or symbolic link. Use a real test-project directory."
    }
    $cursorItem = $cursorItem.Parent
  }
  $root = [IO.Path]::GetPathRoot($item.FullName)
  if ($item.FullName.Equals($root, [StringComparison]::OrdinalIgnoreCase)) { return $item.FullName }
  return $item.FullName.TrimEnd([char[]]@(92, 47))
}

function Test-SameOrNestedDirectory([string]$First,[string]$Second) {
  $comparison = [StringComparison]::OrdinalIgnoreCase
  if ($First.Equals($Second, $comparison)) { return $true }
  $separators = [char[]]@(92, 47)
  $firstPrefix = $First.TrimEnd($separators) + [IO.Path]::DirectorySeparatorChar
  $secondPrefix = $Second.TrimEnd($separators) + [IO.Path]::DirectorySeparatorChar
  return $Second.StartsWith($firstPrefix, $comparison) -or $First.StartsWith($secondPrefix, $comparison)
}
function Invoke-IdeTool([string]$Tool,[string[]]$Options) {
  Write-Host ('[probe] ' + $Tool)
  $taskArgs = @('-c',$ClientName,$Tool) + $Options
  $taskRaw = (& $taskCli @taskArgs 2>&1 | Out-String)
  $taskExitCode = $LASTEXITCODE
  $taskMatch = [regex]::Match($taskRaw,'(?s)\{.*\}\s*$')
  if (-not $taskMatch.Success) { throw ($Tool + ': no structured JSON response.') }
  try { $taskResponse = $taskMatch.Value | ConvertFrom-Json -ErrorAction Stop }
  catch { throw ($Tool + ': invalid structured response (details withheld for privacy).') }
  if ($Tool -eq 'automation_runtime_info' -and ($taskResponse.ok -ne $true -or $taskResponse.result.success -eq $false -or $taskExitCode -ne 0)) {
    $taskErrorCodes = @($taskResponse.error.code, $taskResponse.result.error.code, $taskResponse.code)
    if ($taskErrorCodes -ccontains 'APPID_ERROR') { throw ($Tool + ': APPID_ERROR') }
  }
  if ($taskExitCode -ne 0) { throw ($Tool + ': CLI process failed (details withheld for privacy).') }
  if ($taskResponse.ok -ne $true) { throw ($Tool + ': tool reported failure (details withheld for privacy).') }
  if ($taskResponse.result.success -eq $false) { throw ($Tool + ': unsuccessful tool result (details withheld for privacy).') }
  return $taskResponse.result
}
# 仅接受已知的日志文本字段。其余响应保留为未知状态。
function Get-ConsoleText($Payload) {
  if ($Payload -is [string]) { return $Payload }
  if ($null -ne $Payload) {
    if ($Payload.output -is [string]) { return $Payload.output }
    if ($Payload.content -is [string]) { return $Payload.content }
  }
  return $null
}

# 原因使用固定文案，避免将请求参数、凭据和日志正文带出控制台。
function Get-ErrorSummary([string]$Text) {
  $kind = 'unknown'
  if ($Text -match '(?i)\b(TypeError|ReferenceError|SyntaxError|RangeError|URIError|EvalError|Error)\b') { $kind = $Matches[1] }
  elseif ($Text -match '(?i)\b(reject(?:ed|ion)?|unhandledrejection)\b|拒绝|拒絕') { $kind = 'rejection' }
  elseif ($Text -match '(?i)\b(timeout|timed out)\b|超时|逾時') { $kind = 'timeout' }
  elseif ($Text -match '(?i)\bassert(?:ion)?\b|断言') { $kind = 'assertion' }
  elseif ($Text -match '(?i)\b(fail(?:ed|ure)?)\b|失败|失敗|錯誤|错误') { $kind = 'failure' }
  elseif ($Text -match '(?i)\b(exception|throw(?:n)?)\b|异常|異常|例外') { $kind = 'exception' }
  $location = $null
  if ($Text -match '(?<file>(?:[A-Za-z]:)?[^\s():]+\.(?:js|ts|wxml|wxss|json))(?:\?[^\s:]*)?:(?<line>\d+)(?::(?<column>\d+))?') {
    $taskSourceLine = 0L
    if ([long]::TryParse($Matches['line'], [ref]$taskSourceLine)) {
      $taskSourceColumn = $null
      if ($Matches['column']) { $taskParsedColumn = 0L; if ([long]::TryParse($Matches['column'], [ref]$taskParsedColumn)) { $taskSourceColumn = $taskParsedColumn } }
      $location = [pscustomobject]@{ file = [IO.Path]::GetFileName($Matches['file']); line = $taskSourceLine; column = $taskSourceColumn }
    }
  } elseif ($Text -match '\bline\s+(\d+)\b') { $taskGenericLine = 0L; if ([long]::TryParse($Matches[1], [ref]$taskGenericLine)) { $location = [pscustomobject]@{ file = $null; line = $taskGenericLine; column = $null } } }
  $reason = $null
  if ($Text -match 'Cannot read propert(?:ies|y) .*(?:undefined|null)') { $reason = '读取属性时对象为空' }
  elseif ($Text -match 'is not a function') { $reason = '调用的值不是函数' }
  elseif ($Text -match 'is not defined') { $reason = '引用了未定义的变量' }
  elseif ($Text -match '\btimeout\b|timed out|超时') { $reason = '操作超时' }
  [pscustomobject]@{ category=$kind; reason=$reason; location=$location }
}
if (-not $CliPath) { $CliPath = (Get-Command wechatide -ErrorAction Stop).Source }
$taskCli = (Resolve-Path -LiteralPath $CliPath).Path
$taskProject = (Resolve-Path -LiteralPath $ProjectPath -ErrorAction Stop).Path
if ($UserProjectPath) {
  $taskProject = Resolve-IsolatedProjectDirectory $ProjectPath 'AI test project'
  $taskUserProject = Resolve-IsolatedProjectDirectory $UserProjectPath 'User project'
  if (Test-SameOrNestedDirectory $taskProject $taskUserProject) {
    throw 'AI test project and user project must be separate sibling directories. Refusing to send any DevTools command.'
  }
}
if (-not $ReadErrorsOnly) {
  if (-not [IO.Path]::IsPathRooted($OutputDirectory)) { throw 'Screenshot directory must be absolute.' }
  if ($Page) { $taskPage = $Page.TrimStart('/') }
}
$taskSkill = Join-Path (Split-Path $taskCli) 'resources/app.asar.unpacked/wechatide-skill/SKILL.md'
if (-not (Test-Path -LiteralPath $taskSkill)) { throw 'Official bundled skill not found; inspect installation instead of guessing parameters.' }
$taskSkillText = Get-Content -LiteralPath $taskSkill -Raw
$taskVersion = [regex]::Match($taskSkillText,'(?m)^version:\s*([^\r\n]+)').Groups[1].Value.Trim().Trim('"',"'")
if (-not $taskVersion) { throw 'Cannot determine current official skill version.' }
function Read-Route {
  try {
    $taskState = Invoke-IdeTool 'automation_runtime_info' @('--project',$taskProject,'--action','currentPage')
    return [string]$taskState.currentPage.path
  } catch {
    if ($_.Exception.Message -match '(?<![A-Z0-9_])APPID_ERROR(?![A-Z0-9_])') { $script:routeReadIssue = 'APPID_ERROR' }
    Write-Host '[probe] Current page not ready; do not treat this as a successful navigation.'
    return ''
  }
}
$script:routeReadIssue = $null
$taskStatus = Invoke-IdeTool 'check_wechatide_status' @('--skill-version',$taskVersion)
if ($taskStatus.success -ne $true -or $taskStatus.loginExpired -ne $false) { throw 'IDE login is not ready.' }
if ($taskStatus.versionRelation -notin @('equal','agent_ahead')) { throw 'Official skill version gate is not satisfied.' }
if ($taskStatus.cliTokenRequired -eq $true -or $taskStatus.tokenRequired -eq $true) { throw 'CLI token required; obtain through the approved official flow. Do not read local secrets.' }
# Never print taskStatus: it contains login user identity.
$taskStatus = $null
$taskRoute = Read-Route
if ($script:routeReadIssue -eq 'APPID_ERROR' -and -not $ReadErrorsOnly) {
  if ($UserProjectPath) {
    throw 'AI test project lookup returned APPID_ERROR. Confirm its AppID and configuration; screenshot stopped without reading console or opening a window.'
  }
  throw 'Current page lookup returned APPID_ERROR. Confirm the imported project AppID and configuration; screenshot stopped without reading console or opening a window.'
}
if ($ReadErrorsOnly) {
  try {
    $taskConsole = Invoke-IdeTool 'get_simulator_console' @('--project',$taskProject,'--command','grep -n .')
  } catch {
    [pscustomobject]@{ status='read-failed'; issueClass='environment-not-ready'; route=$taskRoute; matches=@(); details='Console query failed; command output withheld.' }
    return
  }
  $taskConsoleText = Get-ConsoleText $taskConsole
  $taskConsoleKnownShape = $null -ne $taskConsoleText
  $taskMatches = [System.Collections.Generic.List[object]]::new()
  $taskConsoleLines = @($taskConsoleText -split "`r?`n")
  for ($taskIndex = 0; $taskIndex -lt $taskConsoleLines.Count; $taskIndex++) {
    $candidate = $taskConsoleLines[$taskIndex]
    $taskLineNumber = $null
    $taskMessage = $candidate
    if ($candidate -match '^\s*(\d+):(.*)$') {
      $taskParsedConsoleLine = 0L
      if ([long]::TryParse($Matches[1], [ref]$taskParsedConsoleLine)) { $taskLineNumber = $taskParsedConsoleLine }
      $taskMessage = $Matches[2]
    }
    if ($taskMessage -match '^\s*at\s+') { continue }
    if ($taskMessage -notmatch '(?i)error|exception|reject|fail|timeout|timed out|assert|错误|錯誤|异常|異常|失败|失敗|拒绝|拒絕|超时|逾時|断言') { continue }
    $taskSummary = Get-ErrorSummary $taskMessage
    if ($null -eq $taskSummary.location) {
      for ($taskStackIndex = $taskIndex + 1; $taskStackIndex -lt $taskConsoleLines.Count; $taskStackIndex++) {
        $taskStackLine = $taskConsoleLines[$taskStackIndex] -replace '^\s*\d+:', ''
        if ($taskStackLine -notmatch '^\s*at\s+') { break }
        $taskStackLocation = (Get-ErrorSummary $taskStackLine).location
        if ($null -ne $taskStackLocation) { $taskSummary.location = $taskStackLocation; break }
      }
    }
    $taskMatches.Add([pscustomobject]@{ consoleLine=$taskLineNumber; summary=$taskSummary })
  }
  $taskUnknown = -not $taskConsoleKnownShape -or @($taskMatches | Where-Object { $null -eq $_.summary -or $_.summary.category -eq 'unknown' }).Count -gt 0
  $taskHasConsoleText = -not [string]::IsNullOrWhiteSpace($taskConsoleText)
  $taskResultStatus = if ($taskUnknown) { 'unknown' } elseif ($taskMatches.Count -gt 0) { 'matches' } elseif (-not $taskHasConsoleText) { 'empty' } else { 'no-matches' }
  $taskIssue = if ($taskResultStatus -eq 'unknown') { 'unclassified-console-output' } elseif ($taskResultStatus -eq 'empty') { 'console-empty' } elseif ($taskResultStatus -eq 'no-matches') { 'no-error-matches' } else { 'console-errors-observed' }
  [pscustomobject]@{ status=$taskResultStatus; issueClass=$taskIssue; route=$taskRoute; matches=$taskMatches.ToArray(); details='Only error categories and safe source locations are returned; raw console text is withheld.' }
  return
}
if (-not $taskRoute -and ($CurrentPageOnly -or -not $OpenIfConfirmedAbsent)) {
  $taskConsole = Invoke-IdeTool 'get_simulator_console' @('--project',$taskProject,'--command','grep -i error')
  Write-Host ('[probe] Console error query returned ' + ([string]$taskConsole).Length + ' characters; inspect and redact evidence separately.')
  throw 'Runtime unavailable; this does NOT prove the window is closed. No window was opened. Confirm existing window and inspect console before retrying.'
}
$taskOpenedWindowId = $null
if (-not $taskRoute -and $OpenIfConfirmedAbsent) {
  if (-not $UserProjectPath) {
    $null = Invoke-IdeTool 'open_project_window' @('--project',$taskProject,'--window-mode','fullMode')
  } else {
    $taskOpenedWindow = Invoke-IdeTool 'open_project_window' @('--project',$taskProject,'--window-mode','liteMode')
    $taskOpenedWindowId = $taskOpenedWindow.windowId
  }
  $taskRoute = ''
  $taskStartupWait = [Diagnostics.Stopwatch]::StartNew()
  while (-not $taskRoute -and $taskStartupWait.Elapsed.TotalSeconds -lt 15) {
    Start-Sleep -Milliseconds 250
    $taskRoute = Read-Route
    if ($UserProjectPath -and $script:routeReadIssue -eq 'APPID_ERROR') {
      throw 'AI test project lookup returned APPID_ERROR after opening its window. Confirm its AppID and configuration; no retry, refresh or user-window action was attempted.'
    }
  }
  if (-not $taskRoute) {
    throw 'The opened project did not report a route within the startup wait. Check its compilation before retrying.'
  }
}
if ($CurrentPageOnly) {
  if ($taskRoute -notmatch '^/?[a-zA-Z0-9_/-]+$') { throw 'Current route is unknown or invalid; screenshot was not attempted.' }
  if ($taskPage -and $taskRoute.TrimStart('/') -ne $taskPage) { throw 'Current page does not match the requested route; no navigation or recovery was attempted.' }
  if (-not $taskPage) { $taskPage = $taskRoute.TrimStart('/') }
}
if (-not $CurrentPageOnly -and $taskRoute.TrimStart('/') -ne $taskPage) {
  $null = Invoke-IdeTool 'simulator_open_page' @('--project',$taskProject,'--page',$taskPage)
  $taskRoute = Read-Route
  if ($UserProjectPath -and $script:routeReadIssue -eq 'APPID_ERROR') {
    throw 'AI test project lookup returned APPID_ERROR after opening the target page. No refresh, retry or user-window action was attempted.'
  }
  if ($taskRoute.TrimStart('/') -ne $taskPage) {
    $null = Invoke-IdeTool 'automation_evaluate' @('--project',$taskProject,'--fn-source','function(){return {routes:getCurrentPages().map(function(p){return p.route})}}')
    # One bounded recovery only. No cache clearing, quit or security changes.
    $null = Invoke-IdeTool 'simulator_refresh' @('--project',$taskProject)
    $null = Invoke-IdeTool 'automation_navigate' @('--project',$taskProject,'--action','reLaunch','--url',('/'+$taskPage))
    $taskRoute = Read-Route
    if ($UserProjectPath -and $script:routeReadIssue -eq 'APPID_ERROR') {
      throw 'AI test project lookup returned APPID_ERROR after the bounded recovery. No further navigation, refresh or user-window action was attempted.'
    }
  }
}
if ($taskRoute.TrimStart('/') -ne $taskPage) {
  $null = Invoke-IdeTool 'get_simulator_console' @('--project',$taskProject,'--command','grep -i error')
  throw 'Target route not established; screenshot is not accepted. Inspect console or ask user; do not open another window.'
}
$null = New-Item -ItemType Directory -Path $OutputDirectory -Force
$taskImagePath = Join-Path $OutputDirectory ('page-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '-' + [guid]::NewGuid().ToString('N') + '.jpg')
if (Test-Path -LiteralPath $taskImagePath) { throw 'Screenshot path already exists.' }
try {
  $taskScreenshotOptions = @('--project',$taskProject)
  if ($Selector) { $taskScreenshotOptions += @('--wait-for-selector',$Selector) }
  $taskScreenshotOptions += @('--path',$taskImagePath)
  $taskImage = Invoke-IdeTool 'simulator_screenshot' $taskScreenshotOptions
} catch {
  $taskCaptureError = $_
  try { $null = Invoke-IdeTool 'get_simulator_console' @('--project',$taskProject,'--command','grep -i error') } catch { Write-Host '[probe] Console unavailable; ask user to inspect the DevTools error view.' }
  throw $taskCaptureError
}
if (-not (Test-Path -LiteralPath $taskImagePath)) { throw 'Screenshot file was not produced.' }
$taskFinalRoute = Read-Route
if (($UserProjectPath -or $CurrentPageOnly) -and $script:routeReadIssue -eq 'APPID_ERROR') {
  Remove-Item -LiteralPath $taskImagePath -Force -ErrorAction SilentlyContinue
  if ($UserProjectPath) {
    throw 'AI test project lookup returned APPID_ERROR. Confirm its AppID and configuration; screenshot was discarded without reading console or opening a window.'
  }
  throw 'Current page lookup returned APPID_ERROR. Confirm the imported project AppID and configuration; screenshot was discarded without reading console or opening a window.'
}
if ($taskFinalRoute.TrimStart('/') -ne $taskPage) {
  Remove-Item -LiteralPath $taskImagePath -Force -ErrorAction SilentlyContinue
  throw 'Route changed during screenshot; captured image was discarded and is not accepted.'
}
$taskConsole = Invoke-IdeTool 'get_simulator_console' @('--project',$taskProject,'--command','grep -i error')
$taskConsoleErrorTextPresent = $null
$taskConsoleText = Get-ConsoleText $taskConsole
if ($null -ne $taskConsoleText) { $taskConsoleErrorTextPresent = -not [string]::IsNullOrWhiteSpace($taskConsoleText) }
$taskIsolatedProjectPath = $null
if ($UserProjectPath) { $taskIsolatedProjectPath = $taskProject }
[pscustomobject]@{ connected=$true; route=$taskFinalRoute; screenshot=$taskImagePath; captureSource='simulator_screenshot'; desktopCaptured=$false; isolatedProjectPath=$taskIsolatedProjectPath; openedTestWindowId=$taskOpenedWindowId; width=$taskImage.imageWidth; height=$taskImage.imageHeight; consoleQuerySucceeded=$true; consoleErrorTextPresent=$taskConsoleErrorTextPresent; visualReviewed=$false; interactionsTested=$false; businessVerified=$false }
