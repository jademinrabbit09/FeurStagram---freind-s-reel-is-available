# Personal maintenance implementation plan

> **For agentic workers:** Use executing-plans for the coordinator and dispatching-parallel-agents for the independent Android updater domain. User explicitly requests design and real implementation in this session.

**Goal:** Preserve custom Reel controls through upstream releases and publish only verified personal updates.
**Architecture:** Merge official release tag commits into reviewable candidate branches; independently gate source, applied APK, manual device evidence and publication. Personal updater checks signed clone-only releases.
**Tech Stack:** Python standard library, Git/GitHub REST/CLI, Actions, Gradle/Kotlin, Android Java, SDK tools/Morphe.
**Spec:** ../specs/2026-10-14-personal-maintenance-design.md

## Global constraints

- No upstream writes, force push, reset, data clearing or key rotation.
- Package com.instagram.android.feurstagram, signer 301f3f08b064fc151841e701bfc49c5b2855cefe69b71143c0b8e1d6fc269e54.
- Keep existing Clips guards and upstream filters; missing actual application fails.
- Never publish APKs on source-only success; device results are manual and byte-bound.

## Review focus

- A conflicting or moved upstream tag must preserve stable source and report a conflict.
- Bot token events must not bypass candidate CI, and missing credentials must not produce green build claims.
- Report, manifest and device evidence must identify exactly the same APK and source SHA.
- Updater must refuse an upstream APK, wrong signature/package, equal/downgrade code or missing marker.
- Old settings and signing key must remain update-compatible.

### Task 1: Maintenance controller and evidence policy

Files: custom/config.json, scripts/personal/policy.py, sync_upstream.py, tests/test_personal_maintenance.py. Produces manifest schema and safe candidate state used by Tasks 2–4.
- [ ] Write failing policy and real temporary-Git fixtures for success/conflict/duplicate/moved tags.
- [ ] Implement API discovery, exact-tag resolution, comparison and draft PR candidate handling.
- [ ] Implement strict report/manifest/device gate policy and watch tests turn green.

### Task 2: Personal-only Android updater

Files: extensions/.../personal/*.java, minimal Settings/Config/Hiders call/default changes, tests/PersonalUpdatePolicyTest.java. Consumes exact manifest and metadata schema from spec.
- [ ] Fail tests on official URL, wrong package/cert/hash, bad version, missing features/checks.
- [ ] Implement personal check, explicit approval and archive verification before installation.
- [ ] Compile extension, test pure policy, preserve upstream UpdateChecker untouched.

### Task 3: Build identity and applied APK verification

Files: patches/.../personal/*.kt, scripts/personal/build_candidate.py, verify_apk.py, tests/InspectPersonalBundle.java and InspectPersonalDex.java. Consumes policy and produces byte-bound local candidate receipt.
- [ ] Add failing tests for skipped patch, failed stage, invalid APK identity/evidence.
- [ ] Implement resource identity patch, runtime inclusion gate, signed clone build and final DEX verification.
- [ ] Compile actual full source; run bundle/DEX guard checks; report APK/Gradle limitations honestly.

### Task 4: Actions, publication and operating docs

Files: .github/workflows/*.yml, scripts/personal/publish_release.py, CUSTOM_FEATURES.md, UPSTREAM_UPDATE.md, BUILD_AND_RELEASE.md.
- [ ] Write CI fixtures checking schedule/manual trigger, no deployment on PR, no silent Gradle skip, explicit candidate dispatch and protected publication.
- [ ] Implement workflows and safe draft publication verification.
- [ ] Document local inputs, package token, protected environment, key backup and recovery as higher-version forward rebuilds.
- [ ] Run complete suite, fresh review, address material findings, commit and prepare an own-repository PR.

Expected final result: Reviewable source/workflows and tested maintenance policies; source/API/cloud/phone evidence reported separately. No new APK release before explicit user/device approval.
