# 개인 Feurstagram에서 유지할 기능

이 저장소는 `jademinrabbit09/FeurStagram---freind-s-reel-is-available`의 개인 포크입니다. 업스트림 릴리스를 가져와도 아래 기능, 설치 패키지와 기존 서명을 유지해야 합니다. 정책의 기준은 [`custom/config.json`](custom/config.json)이며, 후보 빌드와 공개 단계에서 실제 결과를 검사합니다.

| 기능 식별자 | 유지할 동작 | 확인 방법 |
| --- | --- | --- |
| `dm-single-reel` | DM으로 받은 Reel 한 개의 영상과 소리를 재생한다. 위·아래 스와이프와 재생 종료로 추천 Reel에 진입하지 않는다. | 최종 DEX의 두 Clips 가드 + 실제 기기 |
| `dm-return` | Reel에서 뒤로 가면 원래 DM으로 돌아온다. 다른 공유 Reel도 개별적으로 열 수 있다. | 실제 기기 |
| `reels-tab-block` | 일반 Reels 탭과 추천 스크롤 진입은 계속 차단한다. | 업스트림 후크 검사 + 실제 기기 |
| `explore-block` | Explore/검색의 추천 피드는 차단하면서 계정 검색은 사용한다. | 업스트림 후크 검사 + 실제 기기 |
| `stories-notes-account-access` | Stories, Notes, 계정 검색, 프로필과 알림을 사용할 수 있다. | 실제 기기 |
| `upstream-ad-block` | 기존 광고·추천 콘텐츠 차단을 유지한다. | 실제 적용 보고서 + 후크 검사 + 실제 기기 |

| 기능 | 관련 구현 파일 |
| --- | --- |
| DM 단일 Reel·스와이프 차단 | `patches/src/main/kotlin/com/feurstagram/patches/reels/DisableReelsScrollingPatch.kt`, `extensions/extension/src/main/java/com/feurstagram/extension/Config.java`, `tests/ReelsScrollingPatchTest.java` |
| DM 복귀·Stories·Notes·검색·프로필·알림 | `extensions/extension/src/main/java/com/feurstagram/extension/Config.java`, `Hiders.java`, `Settings.java`, `Block.java`; 기기 양식 `custom/device-attestation.example.json` |
| Reels·Explore·광고·추천 차단 | `patches/src/main/kotlin/com/feurstagram/patches/network/`, `patches/src/main/kotlin/com/feurstagram/patches/ui/`, `extensions/extension/src/main/java/com/feurstagram/extension/Block.java` |
| 개인 업데이트·설치 식별 | `patches/src/main/kotlin/com/feurstagram/patches/personal/PersonalBuildPatch.kt`, `extensions/extension/src/main/java/com/feurstagram/extension/personal/`, `scripts/personal/` |

`Disable Reels scrolling`은 기존 Clips 가드를 담는 독립 패치입니다. `Personal update safety`는 개인 업데이트 경로를 연결하고, `Personal build identity`는 버전과 출처 정보를 APK에 넣습니다. `Hide permission reminders`는 연락처·위치 권유창을 줄입니다. 네 패치 모두 실제 패치 객체로 등록돼 있어야 하고, 대상 APK에 각각 한 번 적용돼야 합니다. 기본 `full` 빌드는 적용 가능한 업스트림 기본 패치와 `Clone`까지 함께 적용합니다. 필요한 패치가 0회 또는 여러 번 적용되거나 재빌드·서명 단계가 실패하면 후보를 만들 수 없습니다.

| 설치·출처 기준 | 고정 값 |
| --- | --- |
| 패키지 | `com.instagram.android.feurstagram` |
| 기존 인증서 SHA256 | `301f3f08b064fc151841e701bfc49c5b2855cefe69b71143c0b8e1d6fc269e54` |
| 개인 패치 버전 | `2.0.0` |
| 설치된 버전 코드 하한 | `385611395` |
| 업스트림 | `jean-voila/FeurStagram` |
| 업스트림 기준과 태그 커밋 | [저장소의 업스트림 상태](custom/upstream-state.json) |

새 APK의 `versionCode`는 설치된 하한, 입력 APK 코드와 이전 공개 stable 코드보다 모두 커야 합니다. `versionName`은 `<기본 Instagram 버전>-personal.2.0.0` 형식이며, 릴리스 태그는 `personal-<업스트림 태그>-r<versionCode>`입니다. 같은 패키지와 같은 기존 키를 사용해 업데이트 설치를 이어갑니다.

APK에는 `feur.personal.repository`, `feur.personal.patchVersion`, `feur.personal.sourceCommit`, `feur.personal.upstreamTag`, `feur.personal.upstreamCommit`, `feur.personal.features` 메타데이터가 들어갑니다. 커밋은 각각 소문자 40자리 SHA이고 `features`는 위 식별자의 CSV입니다. 최종 APK에서 읽은 값이 공개 manifest와 정확히 같아야 합니다.

## 개인 업데이트 동작

설정의 업데이트 확인은 `PersonalUpdateChecker`를 사용합니다. 자동 확인은 기본으로 켜져 있으며 저장된 끄기 설정을 존중합니다. 앱을 처음 열면 `UpdateJob`이 네트워크 연결 시 약 6시간 주기로 확인합니다. Android가 실행을 늦출 수 있습니다. 기기 알림을 끄면 앱에서 권한을 재촉하지 않습니다. 설정의 수동 확인은 계속 사용할 수 있습니다.

같은 버전 알림은 한 번만 표시합니다. 알림을 누르면 외부에서 직접 실행할 수 없는 `UpdateActivity`가 최신 릴리스의 버전과 해시를 다시 확인하고 APK를 내려받습니다. Android 설치 승인 전에는 기존 앱이 유지됩니다.

공개 릴리스에는 `personal-release.json`과 `feurstagram-personal-clone.apk`가 있어야 합니다. Manifest의 schema·저장소·태그·기능·패키지·버전·서명·출처와 `checks.sourceCi`, `checks.patches`, `checks.dex`, `checks.device`가 검증돼야 업데이트 후보가 됩니다. 다운로드와 설치는 사용자가 승인하며 Android 설치 확인도 거칩니다. 다운로드 후 크기·SHA256·APK 패키지·버전·단일 인증서·개인 메타데이터를 다시 확인합니다.

같거나 낮은 버전, 공식 업스트림 APK, 다른 서명, 필수 기능 누락, 잘못된 URL 또는 manifest와 다른 APK는 거부합니다. 개인 릴리스가 없으면 업데이트하지 않습니다. 검증 실패 시 현재 설치 앱은 유지하고 해당 업데이트 과정에서 받은 파일만 정리합니다.

## 검증 상태를 읽는 방법

소스 CI는 Python/Git 정책 시험, Java 정책 시험, Gradle 컴파일, 실제 패치 등록과 DEX 가드 회귀 시험을 수행합니다. source CI 성공은 특정 Instagram APK의 패치 적용이나 기기 동작을 증명하지 않습니다. 최종 APK 검사와 아래 16개 항목의 사람 검증은 별도로 필요합니다.

| `device-attestation.json` 항목 | 사람이 확인할 내용 |
| --- | --- |
| `dm_video` | DM에서 공유 Reel 영상이 재생된다. |
| `dm_audio` | 그 Reel의 소리가 정상 재생된다. |
| `dm_swipe_up` | 위로 스와이프해도 다음 추천 Reel이 열리지 않는다. |
| `dm_swipe_down` | 아래로 스와이프해도 다른 Reel로 이동하지 않는다. |
| `dm_return` | 뒤로 가면 원래 DM으로 돌아온다. |
| `separate_dm_reel` | DM의 다른 공유 Reel은 별도로 정상 열리고 재생된다. |
| `playback_end` | 재생이 끝나도 추천 Reel로 넘어가지 않는다. |
| `stories` | Stories 열기와 재생이 정상 동작한다. |
| `notes` | Notes 접근이 정상 동작한다. |
| `account_search` | 계정 검색과 검색 결과 계정 접근이 가능하다. |
| `profile` | 프로필 접근이 정상 동작한다. |
| `notifications` | 알림 목록과 알림에서의 접근이 정상 동작한다. |
| `reels_tab_block` | 일반 Reels 탭의 추천 피드가 차단된다. |
| `explore_block` | Explore 추천 피드가 차단된다. |
| `ads_block` | 기존 광고 차단이 유지된다. |
| `permission_reminders` | 위치·연락처를 거부한 채 앱 재시작, DM과 스토리 왕복, 백그라운드 복귀를 반복해도 자동 권유창이 다시 뜨지 않는다. 직접 요청한 권한과 Android의 허용·거부 선택은 정상 동작한다. |

`Display and popups → Hide permission reminders`는 기본으로 켜져 있습니다. `PermissionRemindersPatch.kt`와 `Config.java`는 복귀 시 예약하는 연락처 팝업, 위치 사전 안내, 두 NDX 화면과 별도로 자동 안내 요청의 `ci_nux_eligible`을 끕니다. 서버가 연락처 초대를 다시 보내도 자동 안내 목록에서 제외합니다. 연락처 접근이 거부된 경우 연락처가 포함된 일괄 권한 안내도 제외합니다. 알림 전용 요청, 계정 보호 안내, 직접 선택한 친구 찾기와 Android의 권한 설정은 유지합니다.

`tests/InspectPersonalDex.java`는 최종 APK에서 연락처 요청과 응답이 모두 연결되며 푸시 필드와 빈 목록 처리가 보존되는지 검사합니다. `tests/test_personal_config.py`에서 반복 요청, 빈 응답, 혼합 목록의 순서, 끄기 설정을 확인합니다. 기기에서는 연락처 거부 상태로 여러 차례 앱을 다시 열고 검색과 DM을 오가며 확인합니다. 간헐적인 재발 여부는 실제 사용 중에 별도로 확인합니다.

현재 설치된 450 APK는 기존 안정 기준으로 보존합니다. 이 소스 변경으로 새 updater와 identity 패치가 실제 기기에서 검증됐다고 간주하지 않습니다. 후보 APK의 정확한 SHA256과 source SHA에 연결된 검증 기록이 생긴 뒤에만 새 릴리스를 공개합니다. 절차는 [`BUILD_AND_RELEASE.md`](BUILD_AND_RELEASE.md), 업스트림 대응은 [`UPSTREAM_UPDATE.md`](UPSTREAM_UPDATE.md)를 따릅니다.
