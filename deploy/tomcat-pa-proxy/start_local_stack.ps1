param(
    [string]$PaRoot = 'D:\mydev\tmp\PA_Agent',
    [string]$TomcatHome = 'D:\tomcat\apache-tomcat-9.0.96',
    [string]$JavaHome = 'D:\mydev\java\jdk-17.0.12_windows-x64_bin\jdk-17.0.12',
    [int]$TomcatPort = 8080,
    [int]$DashPort = 8899,
    [int]$SePort = 8777
)

$ErrorActionPreference = 'SilentlyContinue'
$logDir = 'D:\mydev\tmp'

function Test-Listening([int]$Port) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}

$proxyBuild = Join-Path $PaRoot 'deploy\tomcat-pa-proxy\build_deploy.ps1'
$webXml = Join-Path $TomcatHome 'webapps\pa\WEB-INF\web.xml'
if (!(Test-Path $webXml)) {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $proxyBuild -TomcatHome $TomcatHome -JavaHome $JavaHome
}

if (-not (Test-Listening $DashPort)) {
    $dashPy = Join-Path $PaRoot '.venv\Scripts\python.exe'
    Start-Process -FilePath $dashPy -ArgumentList '-m', 'pa_agent.util.mobile_dashboard', '--port', "$DashPort" `
        -WorkingDirectory $PaRoot -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logDir 'pa_dash.out.log') `
        -RedirectStandardError (Join-Path $logDir 'pa_dash.err.log')
}

if (-not (Test-Listening $SePort)) {
    $env:JAVA_HOME = $JavaHome
    $sePy = Join-Path $PaRoot '.venv\Scripts\python.exe'
    & $sePy -c "from pa_agent.util import se_control; print(se_control.start_self_evolving())" | Out-Null
}

$env:JAVA_HOME = $JavaHome
$env:CATALINA_HOME = $TomcatHome
if (-not (Test-Listening $TomcatPort)) {
    Start-Process -FilePath (Join-Path $TomcatHome 'bin\catalina.bat') -ArgumentList 'run' `
        -WorkingDirectory $TomcatHome -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logDir 'tomcat_pa.out.log') `
        -RedirectStandardError (Join-Path $logDir 'tomcat_pa.err.log')
}

Start-Sleep -Seconds 8
$ip = (Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.InterfaceAlias -eq 'WLAN' -and $_.IPAddress -notlike '169.254.*' } |
    Select-Object -First 1).IPAddress
if (-not $ip) {
    $ip = (Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -like '192.168.*' } |
        Select-Object -First 1).IPAddress
}
if (-not $ip) { $ip = '127.0.0.1' }

Write-Host "PA 本地测试入口: http://$ip`:$TomcatPort/pa/"
Write-Host "手机 App 服务器地址填: http://$ip`:$TomcatPort/pa"
Write-Host "Token 文件: $PaRoot\records\auto_trade\.dash_token"
Write-Host "Self-Evolving 本机地址: http://127.0.0.1:$SePort/"
Write-Host "Tomcat 日志: $logDir\tomcat_pa.out.log"
