param(
    [Parameter(Mandatory = $true)][string]$Report,
    [string]$ExpectedPackage = 'com.instagram.android.feurstagram',
    [string]$ExpectedVersion = '450.0.0.50.77'
)
$ErrorActionPreference = 'Stop'
$taskReport = Get-Content -Raw -LiteralPath $Report | ConvertFrom-Json
if ($taskReport.packageName -ne $ExpectedPackage -or $taskReport.packageVersion -ne $ExpectedVersion) { throw 'Unexpected APK package or version' }
$taskApplied = @($taskReport.appliedPatches | Where-Object { $_.name -eq 'Disable Reels scrolling' })
if ($taskApplied.Count -ne 1) { throw "Expected one applied Reels input patch; found $($taskApplied.Count)" }
foreach ($taskStep in @('PATCHING','REBUILDING','SIGNING')) {
    $taskCompleted = @($taskReport.patchingSteps | Where-Object { $_.step -eq $taskStep -and $_.success })
    if ($taskCompleted.Count -ne 1) { throw "APK stage $taskStep did not finish successfully" }
}
if (@($taskReport.failedPatches).Count -ne 0) { throw 'APK contains a failed patch' }
Write-Output 'PASS: expected package/version and Reels input patch applied'
