# Personal maintenance system design

The user requests an implemented, persistent personal fork, daily upstream release discovery and reviewed APK publication. Their detailed constraints are the design brief and explicit instruction to execute.

## Branch and synchronization

origin is the personal repository. upstream is jean-voila/FeurStagram. main holds the reviewed personal source. codex/upstream-<release-id> candidates merge the exact fetched release tag commit into origin/main with a normal three-way merge; no reset, force push, or conflict auto-resolution. The successful source baseline is recorded in custom/upstream-state.json. Candidates and their PRs form the processing ledger. Failed merges leave main intact and produce a report-only draft PR listing conflicts and the source comparison. Repeated release IDs/SHAs are idempotent; moved previously seen tags are rejected.

## Preservation and build gates

custom/config.json owns repository, package, certificate and mandatory features. The existing Clips guard remains its own patch. Mandatory Personal update safety and Personal build identity patches carry the runtime and build marker. Compilation checks resolve the real patch objects and their default/compatibility registration. A local clone build requires an explicit versionCode above the installed floor, source/upstream identities, a trusted APK, the existing keystore, and a successful actual Morphe report. Final DEX inspection checks both injected Clips guards and the personal update call sites; a signed output alone is insufficient. Full builds require upstream defaults; overlay builds must use a verified official clone, audit existing network/filter hooks, and record input provenance. No APK scraping, emulator claims, automatic signature replacement, or test keys for releases.

## Personal updater

Keep upstream UpdateChecker.java untouched. Settings delegates update entry points to a separate com.feurstagram.extension.personal.PersonalUpdateChecker. Auto checking defaults off; manual checks only query the personal repository. The stable personal-release.json manifest schema is 1 and includes repository, tag, channel, apk{name,sha256,size,package,versionCode,versionName}, signerSha256, customPatchVersion, upstream{repository,tag,commit}, sourceCommit, features, checks{sourceCi,patches,dex,device}. All checks must be true. Assets must have exact personal GitHub release URLs, supported metadata and a higher versionCode. Before staging, verify file SHA/size, parsed archive package/version, current and archive single signer certificates against the existing pinned certificate, and feur.personal.* Android application metadata against manifest values. User approves download/install; Android also confirms installation. Any failure keeps the current app and deletes only the updater's downloaded file. No upstream fallback. Missing personal releases safely do nothing.

Manifest metadata keys: feur.personal.repository, patchVersion, sourceCommit, upstreamTag, upstreamCommit, features (CSV). Source and upstream commits are lowercase 40-digit SHA. APK tag format personal-<upstream-tag>-r<versionCode>.

## CI and publication

Daily UTC cron plus workflow_dispatch discovers releases, compares sources and creates candidates. Candidate validation is explicitly dispatched so bot-created PR event behavior cannot suppress checks. Source CI runs Python/Git regression fixtures, Java policy tests, Gradle :patches:build/check, compiled patch registration and existing DEX guard regression. Missing package credentials fail compilation visibly. APK-dependent checks stay local by default; hashes tie local evidence and manual device attestation to the exact candidate bytes and source commit. A manually dispatched publish workflow checks draft release assets, CI success for the exact source SHA, attestation and signer/package/version policy, then publishes only after the personal-release environment approval. No deployment on an upstream tag, PR event or successful source-only check.

## Tests and limits

Automated coverage includes safe/failed Git merges, duplicate releases, moved tags, missing/zero/wrong patches, failed signing stages, manifest URL/hash/package/certificate/version substitutions, invalid or stale device receipts, and compiled patch activation. Device tests remain an explicit human attestation for DM playback/audio, both swipes, playback end, back, separate shared Reel, stories, Notes, account search, profile, notifications and existing blocks. Existing installed 450 is the stable device baseline; new updater/identity code is not declared device-tested until an APK with these changes is built and tested.
