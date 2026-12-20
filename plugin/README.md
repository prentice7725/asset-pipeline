# Asset Pipeline 로컬 플러그인

프롬프트, 레퍼런스 이미지, 프로젝트 기획문서를 바탕으로 등록된 로컬 생산 workflow를
사용해 검증된 게임용 애셋을 만듭니다.

```text
Codex 또는 Claude Code 호스트 → 플러그인 지침 + MCP 도구 6개 → assetpipe → 로컬 프로바이더
```

이 패키지에는 지침·참고 문서와 MCP 연결 설정만 들어 있습니다. 엔진은 따로 설치해야 하며,
생산 코드·모델·벤치마크 결과는 복사하지 않습니다.
[로컬 설치 안내](./references/LOCAL_HOST_SETUP.md)와 [도구 계약](./references/ENGINE_RESOURCES.md#mcp-tool-contract)부터 읽으세요.

## 호스트별 매니페스트

| 호스트 | 매니페스트 | 공유 구성 요소 |
| --- | --- | --- |
| Codex | `.codex-plugin/plugin.json` | `skills/`, `.mcp.json` |
| Claude Code | `.claude-plugin/plugin.json` | `skills/`, `.mcp.json` |

두 매니페스트는 이름·버전·공유 경로가 같아야 하며 `scripts/package_plugin.py`가 이를 검사합니다.
Claude Code 마켓플레이스 정의는 저장소 루트의 `.claude-plugin/marketplace.json`에 있습니다.

stdio MCP 명령은 호스트 `PATH`에 `assetpipe-mcp`가 있고 `ASSETPIPE_MCP_CONFIG`가 신뢰할 수 있는
로컬 어댑터 설정을 가리킨다고 가정합니다. 설정이 없으면 실행을 거부합니다.

## 결과 요약과 호스트 연결 (2026-12-12)

도구 6개와 입력 스키마는 그대로입니다. 응답에 두 객체가 추가됩니다.

- `asset_inspect_run` → `result_v1`: 실행·검수 상태와 역할별 파일. 끝난 run의 파일은 검사 결과와 상관없이 후보로 `outputs`에 실리고, 실패·미확정 상태에서는 `outputs`가 비고 열람용 `review_files`에만 실립니다. `result_v1.review`는 사람이 채택 장부에 기록한 결정(ADOPTED·REJECTED)을 보여 줍니다. 끝났는지 알 수 없는 실행은 `status: FAILED`, `error_code: RUN_STATE_UNKNOWN`이며 같은 `run_id`만 다시 조회합니다(재제출 금지).
- `asset_capabilities` → `capabilities_v1`: 출력 종류·workflow·인터페이스별 지원 범위. `CLI_ONLY` 행은 MCP로 호출하지 않으며, 이 표는 실행 권한을 주지 않습니다.

호스트별 설정 예시와 읽는 법은 엔진 저장소의 `plugin/references/HOST_CONNECTIONS.md`에 있습니다(로컬 설치 준비 스크립트의 복사 목록에는 아직 없습니다).

| 조합 | 상태 |
| --- | --- |
| 신 서버 × result_v1을 모르는 소비자(동작 모사) | `integrations/mcp/tests/test_cross_host.py` 통과 |
| 신 서버 × Codex·Claude Code·Gemini CLI 실연결 | NOT_RUN |
| 신·구 서버 × hf-game-studio 신 클라이언트 | NOT_RUN (hf-game-studio 변경 미착수) |

되돌릴 때는 이전 고정 버전의 서버로 돌아갑니다. 미확정 요청은 다시 제출하지 않고, 승인·작업·예산 기록은 삭제하거나 되돌리지 않습니다. 이 문서는 호스트 등록, 설치본 교체, 운영 활성화를 허가하지 않습니다.

## 검증 상태

- 로컬 SDK/MCP 실행: 검증 완료
- Claude Code: Linux에서 `claude plugin validate`, 로컬 마켓플레이스 설치, MCP 서버 연결 확인
- Codex: 공식 Creator 검증과 실제 플러그인 호스트 설치 미검증. Creator를 쓸 수 없어 M0 전체 PASS는 보류
- ChatGPT 웹 원격 등록은 이 로컬 전용 패키지 범위가 아니며, 공개 엔드포인트나 앱 ID를 만들지 않습니다.

측정된 게이트는 [상태 기록](./references/ENGINE_RESOURCES.md#validation-status)을 확인하세요. 공개 제출이나 배포는 하지 않습니다.
MCP 스모크 근거가 통과한 뒤 `scripts/package_plugin.py`가 Git 추적 제외 폴더인 `workspace/` 아래에 ZIP을 만듭니다.

호스트별 pinned 연결 준비와 재설치 검사는 [Local host setup](./references/LOCAL_HOST_SETUP.md)을 따릅니다. 현재 설치의 진단 결과는 해당 호스트의 로컬 보고서에 기록하며, 위의 역사적 검증 상태나 공식 Creator 결과를 자동으로 승격하지 않습니다.
