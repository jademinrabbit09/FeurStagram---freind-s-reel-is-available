# Reels bytecode regression tests

After building the patch bundle, run from the repository root:

```powershell
.\tests\run-reels-tests.ps1 -MorpheCli .\tools\morphe-desktop-1.18.1-all.jar -PatchClasses .\patches\build\libs\patches-1.0.0.mpp -JavaHome "C:\Program Files\Android\Android Studio\jbr"
```

Use the actual bundle name produced by your build. Java 21+ and the official Morphe CLI are required. The tests execute the guard instructions emitted by the production patch on a small register machine; only the Android pager API boundary is modeled. They verify enabled/disabled branches, preservation of input registers and the original video body, null pager safety, and rejection of insufficient local registers. They do not establish Android verifier acceptance, fingerprint matching on other Instagram versions, or live DM playback; those require the APK and device checks in the implementation plan.

Validate the final CLI report as well:

```powershell
.\tests\Test-ReelsPatchReport.ps1 -Report .\build\patch-report-clone-input.json
```

This rejects a signed APK when the Reels patch was not actually selected, a patch failed, or patching/rebuilding/signing did not complete.
