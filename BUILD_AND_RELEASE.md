# 개인 APK 빌드와 승인 후 공개

이 절차는 현재 설치된 clone 앱의 패키지, 기존 서명과 데이터를 유지하면서 새 후보를 검증하는 경로입니다. 소스 PR과 CI는 APK를 공개하지 않습니다. 신뢰한 입력 APK, 기존 BKS 키, 실제 적용 보고서, 최종 APK 검사와 사람이 작성한 기기 검증이 모두 필요합니다.

## 먼저 준비할 것

- JDK 21, Python 3.12, Android SDK command-line tools와 platform 36/build-tools 36.0.0을 설치하고 `ANDROID_HOME`과 도구 경로를 지정합니다. [Android sdkmanager 문서](https://developer.android.com/tools/sdkmanager)의 설치 및 라이선스 절차를 따릅니다.
- 개인 후보 빌드는 `custom/public-build`와 해시를 고정한 Morphe 공개 라이브러리를 사용합니다. 원본의 별도 Gradle 플러그인 빌드에는 GitHub Packages 인증이 필요할 수 있습니다.
- 사용자가 신뢰하는 단일 stock Instagram APK와 SHA256, 획득 출처를 준비합니다. 기본 `full` 모드는 이 입력에 업스트림 기본 패치, 개인 패치와 `Clone`을 함께 적용합니다. CI에서 Instagram APK를 수집하거나 다운로드하지 않습니다.
- 현재 설치 앱과 같은 인증서를 가진 **기존 BKS 키 저장소**와 alias `Morphe`를 사용합니다. 새 키, 대체 키와 임시 테스트 키를 릴리스에 사용할 수 없습니다.
- `custom/upstream-state.json`과 실제 후보 소스를 검토하고 작업 트리를 정리합니다. 공개할 소스는 `main`에 검토돼 있어야 하며 manifest의 `sourceCommit`과 정확히 일치하는 source CI 성공이 필요합니다.

로컬 키는 따로 백업합니다. GitHub의 `personal-signing` 환경에는 기존 인증서와 대조한 암호화 PKCS12와 별도 암호를 `PERSONAL_SIGNING_P12`, `PERSONAL_SIGNING_PASSWORD`로 등록합니다. 일반 저장소 비밀값, 코드, 로그에 키를 넣지 않습니다. 세 보호 환경은 모두 main 전용이며 소유자 승인이 필요합니다. 관리자 우회는 끕니다.

## 소스와 도구 확인

저장소 루트에서 실행합니다. `fetch_tools.py`는 `custom/config.json`에 고정된 공식 Morphe CLI를 가져와 해시를 검사합니다. 현재 버전은 `1.18.1`, SHA256은 `1b506ab5f03d16a2f65026d5e0e1910d01fc1e2152f21eaeb44ed2f30856597b`입니다.

```sh
python scripts/personal/verify_source.py --unit-only
python scripts/personal/fetch_tools.py
./gradlew -p custom/public-build clean build
python scripts/personal/verify_source.py --bundle custom/public-build/build/libs/patches-personal.mpp --cli tools/morphe-desktop-1.18.1-all.jar
```

첫 명령은 `test_personal_*.py`와 Java 정책 시험을 수행합니다. Gradle로 MPP를 빌드한 뒤 실제 패치 등록과 DEX 회귀 시험을 확인합니다. CI 결과에는 MPP와 소스 검증 보고서만 담습니다. 최종 APK 검증은 별도로 진행합니다.

## PC가 꺼져 있을 때

개인 포크의 `Personal CI`는 push 및 수동·예약 동기화에서 실행됩니다. `python -m scripts.personal.cloud_apk`가 원본 태그의 소스 커밋, 공식 Clone 자산의 릴리스 ID, 주소, 크기, SHA-256을 대조합니다. 일치하면 해당 실행에서 컴파일한 MPP를 적용해 서명 전 APK를 만듭니다. 원본 확장 메서드 보존, 개인 패치 보고서, 패키지, 버전, 식별 정보와 DEX를 검사합니다.

검사에 사용하는 APK는 실행기 임시 폴더에서 삭제합니다. 설치용 파일과 기기 검증 기록은 만들지 않습니다. PR 검사는 소스와 패치 컴파일만 수행하므로 후보 브랜치의 push 또는 workflow_dispatch 실행 결과에서 APK 검사도 확인하세요. 충돌 또는 검증 실패 시 기존 설치본을 유지합니다.

## 폰에서 승인하기

1. 원본 업데이트가 깨끗하게 통합되면 GitHub Actions의 **Review clean upstream candidate**에서 비교 내용을 보고 `personal-integration`을 승인합니다. 충돌이나 보호 대상 파일 변경은 따로 검토합니다.
2. main 검사가 통과하면 **Personal phone candidate**가 APK를 다시 빌드해 `ci-unsigned-…` 초안에 검사 자료를 보관합니다. 이 파일은 설치하지 않습니다. 해당 실행의 커밋과 검사 결과를 보고 **Review deployments → personal-signing → Approve and deploy**를 선택합니다. GitHub가 별도 실행기에서 승인한 파일을 검증하고 서명합니다. 서명키는 서명 단계만 읽습니다.
3. 서명, 패키지, 개인 식별 정보, DEX와 업로드 해시가 일치하면 `phone-test-숫자` 초안이 준비되고 `phone-ready-숫자` 태그가 생성됩니다. 태그 이름과 소스 커밋은 공개됩니다. 초안은 저장소 쓰기 권한이 있는 계정만 읽을 수 있습니다. 초안 화면의 **Publish release**를 누르지 마세요.
4. 폰에서 GitHub에 로그인하고 [릴리스 목록](https://github.com/jademinrabbit09/FeurStagram---freind-s-reel-is-available/releases)에서 **기기 확인용** APK를 받아 업데이트합니다. 이후 자동 확인과 알림 권한이 켜져 있으면 앱 실행 시와 약 6시간마다 새 버전을 확인합니다. GitHub는 미공개 초안에 임시 주소를 사용하므로 테스트 알림을 누르면 릴리스 목록이 열립니다. **알림에 표시된 번호와 일치하는 기기 확인용 초안**에서 APK 다운로드를 선택하세요. 정식 버전은 앱에서 검증 후 Android 설치 승인을 받습니다.
5. 해당 APK에서 16개 항목을 직접 확인한 경우에만 **Publish personal release → Run workflow**에서 main, `phone-test-숫자`, 초안의 APK SHA-256을 입력하고 확인란 세 개를 체크합니다. `personal-release` 승인 후 검증한 바이트만 정식 공개됩니다. 기기 식별 정보나 비밀번호를 입력할 필요가 없습니다.

실패하면 이전 안정판이 유지됩니다. GitHub의 **Re-run failed jobs**로 일시적인 다운로드 실패만 재시도합니다. 아카이브 해시나 소스가 다르면 승인을 중단하고 새 커밋에서 새 후보를 만듭니다. 기존 서명키 폐기 없이 권한을 회수하려면 서명 워크플로를 중지하고 해당 환경의 두 비밀값을 삭제합니다.

## 로컬 후보 만들기

새 `versionCode`는 `385611395`, 입력 APK 코드와 이전 공개 stable 코드보다 모두 높고 Android 허용 범위 안이어야 합니다. 임의로 같은 코드를 재사용하지 않습니다. 다음 PowerShell 예시의 경로·입력 해시·출처·버전 코드는 실제 준비한 값으로 바꿉니다. 예시 자체는 실행을 승인하거나 기기 검증을 대신하지 않습니다.

```powershell
$inputApk = 'C:\trusted-inputs\instagram-stock.apk'
$inputSha256 = (Get-FileHash -LiteralPath $inputApk -Algorithm SHA256).Hash.ToLowerInvariant()
$inputProvenance = '입력 APK의 실제 출처와 획득 일시'
$newVersionCode = 385611396 # 예시: 입력/설치/이전 공개 코드보다 높은지 먼저 확인
$existingKeystore = 'C:\private-signing\existing-morphe.bks'
$env:PERSONAL_KEYSTORE_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host '기존 BKS 암호' -AsSecureString)).Password
$env:PERSONAL_KEY_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host '기존 alias 암호' -AsSecureString)).Password
python scripts/personal/build_candidate.py --input "$inputApk" --input-sha256 "$inputSha256" --input-provenance "$inputProvenance" --version-code "$newVersionCode" --keystore "$existingKeystore" --key-alias Morphe --cli tools/morphe-desktop-1.18.1-all.jar --out .personal-local/candidate
Remove-Item Env:PERSONAL_KEYSTORE_PASSWORD, Env:PERSONAL_KEY_PASSWORD -ErrorAction SilentlyContinue
```

`--mode full`이 기본값입니다. `--mode upstream-clone`은 현재 upstream 태그와 버전, 공식 릴리스 해시가 일치하는 Clone 입력을 사용합니다. 개인 설정과 업데이트에 필요한 클래스만 교체하고, 원본 APK에 이미 적용된 응답 필터와 Notes 등의 연결 코드는 보존합니다. 최종 DEX에서 앱의 확장 호출 대상과 응답 필터의 실제 요청 주소·HTTP 상태 읽기를 검사합니다.

후보 폴더는 다음 증거를 보관합니다.

| 파일 | 의미 |
| --- | --- |
| `feurstagram-personal-clone.apk` | 실제 패치·재빌드·기존 키 서명을 거친 후보 |
| `candidate-evidence.json` | 입력 해시와 출처, 소스·업스트림 SHA, 적용·DEX·APK 식별 검사 증거 |
| `personal-release.json` | 공개 schema 1 manifest; 생성 직후 `checks.sourceCi`와 `checks.device`는 `false` |
| `device-attestation.json` | 후보 APK 해시와 소스 SHA에 연결된 수동 시험 양식 |
| `patch-report.json`, `patch-inventory.json`, `dex-report.json` | 실제 적용 보고서, 컴파일된 필수 패치 등록과 최종 DEX 검사 |
| `personal-patches.mpp` | 해당 소스로 빌드한 실제 patch bundle |

빌드는 Morphe의 실제 application report에서 필수 패치의 정확한 1회 적용과 PATCHING/REBUILDING 단계 성공을 확인합니다. CLI에서는 unsigned APK를 만들고, Android SDK의 apksigner로 기존 키를 사용해 서명한 뒤 실제 APK의 v2 이상 서명을 다시 검증합니다. 최종 APK의 DEX에서 두 Clips 가드, 개인 updater 호출과 필요한 후크를 확인하고, 패키지·버전·서명·개인 메타데이터를 읽어 manifest와 대조합니다. 서명만 성공하거나 패치 소스가 존재하는 것으로 대신하지 않습니다.

## 정확한 후보 APK를 실제 기기에서 검증

사람이 설치 전에 후보 해시, 패키지와 같은 기존 인증서를 확인합니다. 업데이트 설치를 승인한 뒤 앱의 실제 동작을 [`CUSTOM_FEATURES.md`](CUSTOM_FEATURES.md)의 16개 항목대로 검증합니다. 현재 450 설치본의 이전 시험 결과를 새 후보에 복사하지 않습니다.

생성된 `device-attestation.json`의 `apkSha256`, `sourceCommit`, `package`, `versionCode`는 해당 후보 값이어야 합니다. 실제 시험을 마친 사람이 `tester`, `device`와 시간대가 포함된 `testedAt`을 작성하고, 통과한 항목만 JSON boolean `true`로 바꿉니다. 예를 들어 시간은 `2026-10-14T19:00:00+09:00` 형식입니다. 미실행·실패 항목은 `null` 또는 `false`로 남겨 두고 공개하지 않습니다. 모든 결과가 실제 기기에서 통과해야 합니다. [`custom/device-attestation.example.json`](custom/device-attestation.example.json)은 구조 설명용이며 실제 검증 증거로 사용할 수 없습니다.

후보 APK, source SHA 또는 패치 결과가 바뀌면 새 증거와 새 기기 시험이 필요합니다. source CI, DEX 검사와 사람의 기기 검증은 각각 별도의 사실입니다. CI에서 에뮬레이터나 실제 기기 시험을 수행했다고 표시하지 않습니다.

## GitHub 공개 승인 설정

저장소 소유자가 **Settings → Environments → New environment**에서 `personal-release`를 직접 만들고 다음 보호 규칙을 저장합니다.

1. **Required reviewers**에 소유자를 지정합니다. 한 명이 운영하는 개인 저장소에서는 **Prevent self-review**를 끄고 소유자가 직접 시작한 실행을 승인할 수 있게 합니다.
2. **Allow administrators to bypass configured protection rules**를 끄고, **Deployment branches and tags → Selected branches and tags**에 branch `main`만 허용합니다.
3. 공개 workflow는 `main`에서 수동 실행합니다. APK 서명 키와 암호를 environment 또는 repository secret에 올리지 않습니다.

처음 workflow가 없는 environment 이름을 참조하면 GitHub가 보호 규칙 없는 환경을 자동 생성할 수 있습니다. 이름이 존재하는 것만으로 승인 설정을 완료한 것은 아닙니다. 공개 제어기는 required-reviewer 규칙이 없거나 읽어 검증할 수 없으면 중단합니다. 환경 보호 기능을 사용할 수 없는 저장소·요금제에서는 이 공개 경로를 진행하지 않습니다. [GitHub 환경 설정 문서](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)를 참고하세요.

## 검증된 draft 준비와 최종 공개

`prepare_draft.py`는 검증한 후보 폴더와 사용자가 승인한 정확한 APK SHA256을 받아 개인 저장소의 draft release만 준비합니다. 정확한 소스 SHA의 GitHub CI 성공, 최종 APK 증거와 기기 attestation을 검증한 뒤 `checks.sourceCi`와 `checks.device`를 `true`로 채웁니다. 이 단계의 GitHub 접근 토큰은 `GH_TOKEN`으로 제공하고 개인 키 암호와 분리합니다. `--approve`에는 실제 후보 APK의 SHA256을 넣습니다.

```sh
python scripts/personal/prepare_draft.py --candidate .personal-local/candidate --approve <실제 후보 APK SHA256>
```

Draft에 올린 후에도 APK나 증거를 교체하지 않습니다.

Actions에서 **Publish personal release → Run workflow**를 열고 branch `main`을 선택합니다. 기존 draft의 `tag`와 기기에서 시험한 `apk_sha256`을 입력합니다. `personal-release` 환경의 대기 중인 실행에서 그 태그·해시·증거를 확인한 뒤 소유자가 승인합니다. 승인 후 workflow가 다음 명령을 수행합니다.

```sh
python scripts/personal/publish_release.py --tag "$PERSONAL_TAG" --apk-sha256 "$APK_SHA256" --publish --ci-required
```

공개 제어기는 개인 저장소의 해당 draft asset을 다시 읽어 해시·크기·단일 인증서·패키지·증가하는 버전·개인 메타데이터·최종 DEX·실제 적용 보고서·사람의 attestation을 검사합니다. Manifest의 정확한 `sourceCommit`에서 source CI가 성공했는지도 확인합니다. 검사와 환경 승인 확인이 모두 성공해야 draft가 공개 stable release로 바뀝니다. PR 이벤트, upstream 태그 또는 source 성공으로 이 workflow가 자동 실행되지는 않습니다.

## 설치 유지와 복구

앱은 기본으로 개인 저장소의 검증된 stable manifest를 확인합니다. 기존에 자동 확인을 껐다면 설정에서 Automatic update check를 켭니다. Android의 FeurStagram 알림도 허용해야 합니다. 업데이트 알림을 누르면 다운로드가 시작되며 Android에서 설치를 승인해야 합니다. 설치 권한은 사용자가 직접 요청할 때만 안내합니다.

문제가 발견되면 기존 설치 앱과 데이터를 보존합니다. 이전에 검증한 소스를 사용하되 이미 설치·공개한 코드보다 **더 높은 새 versionCode**를 부여하고 같은 기존 키로 복구 후보를 다시 빌드합니다. 16개 기기 시험과 공개 승인을 다시 거칩니다. 앱 삭제, 앱 데이터 초기화, hard reset과 키 교체는 이 절차에 없습니다.

워크플로 파일, 토큰 또는 보호 환경 설정을 작성한 사실은 GitHub hosted 실행 성공을 뜻하지 않습니다. 실제 CI 실행 URL과 source SHA, 로컬 후보 해시, 사람의 시험 기록, 공개 실행 결과를 각각 남겨 검증 상태를 판단합니다.
