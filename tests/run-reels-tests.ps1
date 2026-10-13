param(
    [Parameter(Mandatory = $true)][string]$MorpheCli,
    [Parameter(Mandatory = $true)][string]$PatchClasses,
    [string]$JavaHome = $env:JAVA_HOME
)
$ErrorActionPreference = 'Stop'
$taskTestRoot = Split-Path -Parent $PSCommandPath
$taskCliPath = (Resolve-Path -LiteralPath $MorpheCli).Path
$taskClassesPath = (Resolve-Path -LiteralPath $PatchClasses).Path
$taskJava = if ($JavaHome) { Join-Path $JavaHome 'bin\java.exe' } else { (Get-Command java).Source }
& $taskJava -cp "$taskClassesPath;$taskCliPath" (Join-Path $taskTestRoot 'ReelsScrollingPatchTest.java')
exit $LASTEXITCODE
