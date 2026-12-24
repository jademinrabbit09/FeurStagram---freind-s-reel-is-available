# Single shared Reel implementation plan

> **For agentic workers:** Use superpowers:executing-plans in this session. The user explicitly requested planning and immediate execution.

**Goal:** Play a Reel opened from a DM, while blocking user swipes to another Reel when the existing Reels block is enabled.

**Architecture:** Add one bytecode patch scoped to the Clips viewer. Reuse Config.isReelsBlocked() and the existing extension; preserve network blocks, DM, stories, search, and the main tab pager.

**Tech Stack:** Kotlin, Morphe patcher 1.5.2, Java 21, Android SDK 36, Morphe Desktop 1.18.1, ADB.

**Spec:** ../../../../analysis/FeurStagram-analysis.md and the accepted design in this chat.

## Global constraints

- Work on codex/reels-single-view in the dedicated local clone.
- Target the connected phone's installed Instagram 450.0.0.50.77, arm64.
- Install a clone alongside stock Instagram; no uninstall or user-data clearing.
- Only the Clips pager and ClipsSwipeRefreshLayout are eligible.
- Gate both hooks on Config.isReelsBlocked().
- Preserve viewing the current Reel, comments, sharing controls, back navigation and each separate DM Reel.
- Notes visibility remains an existing runtime setting.
- Retain Piko attribution and NOTICE if adapting its code.
- Do not publish or push.

## Review focus

1. Wrong pager or inherited touch method match could break DM or stories.
2. Register allocation could overwrite an input parameter or produce invalid DEX.
3. Viewer fields may be null or obfuscated on 450.
4. Programmatic automatic page changes are not stopped by setUserInputEnabled(false).
5. Clone login and stock signature differences require user interaction; never delete stock app.

## Task 1: Baseline and regression test

- [ ] Pull only installed APK paths from user 0; record input version and checksums.
- [ ] Build unmodified sources using local Java/SDK and ephemeral GitHub authentication.
- [ ] Inspect target DEX for the exact Clips pager and refresh methods.
- [ ] Write a behavioral patch regression test; run it against the baseline and observe the missing scrolling restriction.
- [ ] Record any environment limitation in analysis/execution-progress.md.

Expected: Input APKs available; baseline builds; test fails because the new restriction is absent.

## Task 2: Implement the viewer patch

Files:
- Create patches/src/main/kotlin/com/feurstagram/patches/reels/DisableReelsScrollingPatch.kt.
- Create meaningful regression test(s) under patches/src/test or a portable integration test harness.
- Update NOTICE to preserve Piko's attribution requirement.
- Update Readme.md and CHANGELOG.md to describe the existing Reels toggle's new behavior.

Interface: Config.isReelsBlocked(): boolean. Patch named Disable Reels scrolling, enabled by default.

- [ ] Match ClipsViewPagerImpl_getViewAtIndex and its instance pager field.
- [ ] Disable user input only when the existing Reels restriction is active.
- [ ] Return false from the exact onInterceptTouchEvent(MotionEvent): boolean method only under the same restriction.
- [ ] Verify field type, null handling and available scratch registers before insertion.
- [ ] Run regression tests RED to GREEN and build the full patch bundle.

Expected: Current video path remains; both user paging and refresh restrictions are gated; unblocked branch retains original behavior.

## Task 3: Build, install and verify

- [ ] Merge pulled split APKs or use the CLI's supported split-bundle input.
- [ ] Apply the full patch bundle with Clone enabled and inspect patch-report.json.
- [ ] Verify APK signatures and package/version with Android SDK tools.
- [ ] Install alongside stock and launch; inspect only relevant crashes.
- [ ] Request user login in the clone if required.
- [ ] Test DM Reel play, swipe both directions, refresh, wait for playback end, back to DM, stories and search.
- [ ] If automatic advance is observed, inspect that real path before adding a narrowly scoped fix.
- [ ] Use one fresh code reviewer after implementation; fix important findings and rerun affected checks.
- [ ] Report completed checks and remaining device checks honestly.

Expected: Valid signed APK installs and launches. Final confirmation of DM behavior requires a logged-in test Reel; do not claim it before observing it.
