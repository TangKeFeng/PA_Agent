param(
    [string]$TomcatHome = 'D:\tomcat\apache-tomcat-9.0.96',
    [string]$JavaHome = 'D:\mydev\java\jdk-17.0.12_windows-x64_bin\jdk-17.0.12',
    [string]$TargetBase = 'http://127.0.0.1:8899'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$src = Join-Path $root 'src\proxy\PaProxyServlet.java'
$servletJar = Join-Path $TomcatHome 'lib\servlet-api.jar'
$webapp = Join-Path $TomcatHome 'webapps\pa'
$classes = Join-Path $webapp 'WEB-INF\classes'
$javac = Join-Path $JavaHome 'bin\javac.exe'
if (!(Test-Path $javac)) { throw "javac not found: $javac" }
if (!(Test-Path $servletJar)) { throw "servlet-api.jar not found: $servletJar" }
New-Item -ItemType Directory -Force -Path $classes | Out-Null
& $javac -encoding UTF-8 -cp $servletJar -d $classes $src
if ($LASTEXITCODE -ne 0) { throw "compile failed" }

$webXml = @"
<?xml version="1.0" encoding="UTF-8"?>
<web-app xmlns="http://xmlns.jcp.org/xml/ns/javaee"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://xmlns.jcp.org/xml/ns/javaee http://xmlns.jcp.org/xml/ns/javaee/web-app_4_0.xsd"
         version="4.0">
  <display-name>PA mobile proxy</display-name>
  <context-param>
    <param-name>targetBase</param-name>
    <param-value>$TargetBase</param-value>
  </context-param>
  <servlet>
    <servlet-name>pa-proxy</servlet-name>
    <servlet-class>proxy.PaProxyServlet</servlet-class>
  </servlet>
  <servlet-mapping>
    <servlet-name>pa-proxy</servlet-name>
    <url-pattern>/*</url-pattern>
  </servlet-mapping>
</web-app>
"@
Set-Content -Path (Join-Path $webapp 'WEB-INF\web.xml') -Value $webXml -Encoding UTF8
Write-Host "Deployed PA proxy: http://127.0.0.1:8080/pa/"
