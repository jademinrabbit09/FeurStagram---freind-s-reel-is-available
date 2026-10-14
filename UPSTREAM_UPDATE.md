# 업스트림 릴리스 유지보수

`origin`은 개인 저장소이고 `upstream`은 `jean-voila/FeurStagram`입니다. `main`은 검토한 개인 소스이며 업스트림 브랜치로 덮어쓰지 않습니다. 새 stable 릴리스의 태그가 가리키는 정확한 커밋을 `main`에 일반 3-way merge한 후보를 검토합니다.

## GitHub 최초 설정

다음은 저장소 소유자가 명시적으로 설정할 항목입니다. 코드 PR은 설정을 변경하거나 APK를 공개하지 않습니다.

1. 세 워크플로와 개인 유지보수 코드를 검토해 기본 브랜치 `main`에 병합합니다. schedule은 기본 브랜치의 워크플로만 실행되므로 PR 또는 후보 브랜치에 파일이 있는 것만으로 작동하지 않습니다.
2. 저장소 **Settings → Actions → General**에서 Actions를 활성화하고, workflow가 pull request를 만들 수 있도록 **Allow GitHub Actions to create and approve pull requests**를 켭니다. 필요한 권한은 워크플로별로 명시합니다. 자동 PR 승인을 수행하는 코드는 없습니다.
3. **Settings → Secrets and variables → Actions**에 `MORPHE_PACKAGES_TOKEN`을 등록합니다. Morphe GitHub Packages를 읽을 수 있는 classic PAT의 `read:packages` 권한이 필요합니다. 개인 서명 키와 암호는 Actions에 올리지 않습니다.
4. `main`의 branch protection 또는 ruleset에 PR 검토와 `Personal source tests`, `Personal compiled patches` 성공을 요구합니다. force push와 삭제는 허용하지 않습니다. 새 후보를 만드는 봇에는 `main` 우회 병합 권한을 주지 않습니다.
5. 포크의 Actions에서 예약 workflow가 비활성화돼 있다면 `Sync upstream releases`를 활성화합니다. 공개 저장소에서 60일간 활동이 없으면 예약이 자동 비활성화될 수 있고, 예약 실행은 지연될 수 있습니다. 일회 실행은 Actions의 **Run workflow**로 할 수 있습니다. [GitHub 이벤트 문서](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)를 참고하세요.

토큰이 없거나 유효하지 않으면 Gradle 작업은 실패로 표시됩니다. 별도의 Python/Java 소스 시험은 실행되지만 그 성공만으로 컴파일 검증을 대체할 수 없습니다. 외부 포크 PR에는 secret이 전달되지 않으므로 승인할 코드를 검토한 후 개인 저장소의 후보 브랜치에서 전체 CI를 실행합니다. `pull_request_target`은 사용하지 않습니다.

워크플로의 Action은 2026-10-14에 공식 API의 최신 stable tag와 커밋을 확인해 전체 SHA로 고정했습니다. 모두 Node 24를 사용합니다. GitHub는 Node 20 Action 런타임을 종료했으므로 과거 버전으로 되돌리지 않습니다. [GitHub 런타임 변경 공지](https://github.blog/changelog/2026-09-23-node-20-is-no-longer-available-in-github-actions/)를 참고하세요.

| Action | 확인한 안정 버전 | 공식 tag SHA 확인 |
| --- | --- | --- |
| `actions/checkout` | `v7.0.1` | [GitHub API](https://api.github.com/repos/actions/checkout/git/ref/tags/v7.0.1) |
| `actions/setup-python` | `v7.0.0` | [GitHub API](https://api.github.com/repos/actions/setup-python/git/ref/tags/v7.0.0) |
| `actions/setup-java` | `v6.0.1` | [GitHub API](https://api.github.com/repos/actions/setup-java/git/ref/tags/v6.0.1) |
| `actions/upload-artifact` | `v7.0.2` | [GitHub API](https://api.github.com/repos/actions/upload-artifact/git/ref/tags/v7.0.2) |
| `gradle/actions/setup-gradle` | `v6.4.0` | [태그 객체의 실제 커밋](https://api.github.com/repos/gradle/actions/git/tags/b9bee63ef481cc545e4517ec730544a4d8b1dfa0) |

Gradle은 GitHub의 기본 캐시를 사용하며 `main`에서만 새 캐시를 저장하고 후보/PR에서는 읽기만 합니다. Action을 갱신할 때도 공식 릴리스, 태그가 해석되는 커밋과 `action.yml` 런타임을 확인한 후 SHA를 변경하고 workflow 검증을 다시 수행합니다.

## 매일 확인되는 내용

[`upstream-sync.yml`](.github/workflows/upstream-sync.yml)은 매일 01:23 UTC, 한국 시간 10:23에 실행을 요청하며 수동 실행도 지원합니다. 동시 실행은 직렬화합니다. 제어 명령은 다음과 같습니다.

```sh
python scripts/personal/sync_upstream.py --apply
```

스크립트는 공식 최신 stable 릴리스를 읽고 해당 태그를 fetch해 실제 커밋으로 해석합니다. 릴리스의 `target_commitish` 또는 upstream의 최신 main을 대신 사용하지 않습니다. `custom/upstream-state.json`의 초기 기준은 릴리스 ID `410854849`, 태그 `v451-0-0-20-80`, 커밋 `3e02bcc99e874b5195b90e0a1748a4a218f822ba`입니다.

새 릴리스에는 `codex/upstream-<release-id>` 후보와 개인 저장소의 draft PR을 만듭니다. `custom/updates/<release-id>.json`은 기준 SHA, 태그 SHA, 비교 결과와 상태를 기록합니다. 이미 처리한 릴리스는 반복 병합하지 않으며, 이전에 본 태그가 다른 SHA로 이동하면 중단하고 사람이 검토해야 합니다. 워크플로는 force push, reset 또는 업스트림 쓰기를 수행하지 않습니다.

봇의 `GITHUB_TOKEN`으로 만든 push와 PR은 후속 CI 이벤트를 항상 발생시키지 않습니다. 따라서 스크립트가 `personal-ci.yml`을 후보 branch ref로 명시적으로 dispatch합니다. PR 화면의 체크가 없으면 성공으로 취급하지 말고 Actions에서 해당 후보의 정확한 SHA에 대한 실행을 확인합니다. [GitHub 토큰 트리거 문서](https://docs.github.com/en/actions/how-tos/writing-workflows/choosing-when-your-workflow-runs/triggering-a-workflow)를 참고하세요.

## 충돌과 검토

충돌이 발생하면 merge를 abort하고 충돌 파일 목록과 소스 비교를 담는 보고용 draft PR을 만듭니다. `main`과 개인 기능은 유지됩니다. 이 PR의 `conflict` 또는 `blocked` 기록은 소스 검증과 APK 빌드를 막습니다. 충돌을 해결하기 위해 개인 코드를 삭제하거나 upstream 파일로 통째로 교체하지 않습니다.

후보에서 양쪽 변경을 검토해 직접 해결한 후, 보고 기록을 해결된 실제 상태로 갱신하고 CI를 다시 실행합니다. 보고용 후보는 실제 업스트림 merge가 완료되기 전까지 병합하지 않습니다. 이동한 태그도 기존 기록을 덮어써 자동 통과시키지 말고 출처와 SHA가 바뀐 원인을 검토합니다.

후보 PR을 검토할 때는 다음을 확인합니다.

- `CUSTOM_FEATURES.md`의 모든 기능과 기존 Clips 가드가 보존됐는지 확인합니다.
- 두 source CI 작업이 정확한 후보 커밋에서 통과하고, MPP의 실제 패치 등록과 기본 활성화·호환성이 확인됐는지 확인합니다.
- `main`에 병합 후 SHA가 달라졌다면 병합된 SHA의 CI를 실행하고, 공개할 APK도 그 소스로 다시 빌드합니다.
- [`BUILD_AND_RELEASE.md`](BUILD_AND_RELEASE.md)의 실제 적용 보고서, 서명·패키지·버전·최종 DEX 검사와 15개 기기 검증을 수행합니다.

소스 병합, source CI 성공, 업스트림 태그 생성은 APK 공개 트리거가 아닙니다. 공개는 기존 draft release의 태그와 정확한 APK SHA256을 넣은 수동 workflow와 `personal-release` 환경 승인을 통해 진행합니다.

## 문제가 생겼을 때

입력 APK 버전이 패치 fingerprint와 맞지 않거나 필수 패치가 적용되지 않으면 후보 빌드를 중단합니다. 실패 보고서와 새 fingerprint를 검토하고 기존 450 설치본을 계속 사용합니다. 새 버전에서 문제가 확인되면 이전에 검증한 소스로 돌아가 **더 높은 새 versionCode**와 같은 기존 키로 복구 APK를 다시 빌드·검증합니다. 앱 삭제, 데이터 초기화, 낮은 versionCode 강제 설치와 서명 키 교체는 복구 절차에 포함하지 않습니다.
