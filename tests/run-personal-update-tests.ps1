param([string]$JavaHome = $env:JAVA_HOME)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
$taskCompiler = if ($JavaHome) { Join-Path $JavaHome 'bin\javac.exe' } else { (Get-Command javac).Source }
$taskJava = if ($JavaHome) { Join-Path $JavaHome 'bin\java.exe' } else { (Get-Command java).Source }
$taskClasses = Join-Path $taskRoot 'build\personal-policy-tests'
New-Item -ItemType Directory -Path $taskClasses -Force | Out-Null
$taskSources = @(Join-Path $taskRoot 'tests\PersonalUpdatePolicyTest.java')
$taskPolicy = Join-Path $taskRoot 'extensions\extension\src\main\java\com\feurstagram\extension\personal\UpdatePolicy.java'
if (Test-Path -LiteralPath $taskPolicy) { $taskSources += $taskPolicy }
& $taskCompiler --release 17 -d $taskClasses @taskSources
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $taskJava -cp $taskClasses PersonalUpdatePolicyTest
exit $LASTEXITCODE
