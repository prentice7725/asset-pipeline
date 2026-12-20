# 에셋 생산 엔진 · 구현 에이전트 작업 배정표

**2026-12-12 · 설계 제안 · 구현 전**. 기준은 Asset Pipeline `b16a2fa` (Pixel64 D0–D3 포함)다. 확인 당시 `origin/main`은 `c6573ad`였다. 착수 시 `git merge-base --is-ancestor b16a2fa HEAD` 또는 동등 변경 포함 여부를 먼저 확인한다. 일부 코드가 없다면 해당 작업을 독립 구현하지 말고 기준 차이를 기록한다. 이 문서 자체는 실행 권한이나 동결 해제 지시가 아니다.

**목표** — 게임의 제작 의도는 상위 에이전트가 정한다. 엔진은 입력을 검사하고, 명시된 허가 안에서 한 번 실행하고, 원본과 결과를 보존하고, 검토할 파일과 다음 행동을 정확하게 반환한다. 사용자는 그림·소리와 승인 범위를 판단한다. 이 순서로 구현한다.

1. [공식 선례 비교](https://github.com/prentice7725/asset-pipeline/blob/archive/pre-cleanup-20261220/docs/research/ASSET_ENGINE_PRECEDENTS_20261212.md) — O3DE의 의존 작업과 캐시, ComfyUI 접수와 이력, Aseprite의 시트 메타데이터, Godot의 원본과 임포트 결과 구분.
2. [1단계 엔진 명세](engine.md) — E1~E7. 기존 이미지·편집·모션·픽셀·음향 경로의 결과와 실패 처리를 완성한다.
3. [2단계 호출 명세](hosts.md) — H1~H5. 현재 호환성 문제 재현, MCP 6종 유지, Codex·Claude Code·Gemini CLI·hf-game-studio 연결.
4. [기계 판독용 기대 사례](cases.json) — 엔진 18개, 호출부 11개. 입력 스키마가 아닌 테스트용 요약 데이터다. 아직 구현된 테스트가 아니다.

## 바로 복사해 맡길 지시문

아래의 E1을 배정표에서 선택한 작업 하나로 바꾼다. 배정표와 연결된 문서 파일을 작업 브랜치에 함께 제공한다. 링크만 보내는 경우 상대방이 해당 로컬 파일에 접근 가능한지 확인한다.

```text
Asset Pipeline의 AGENTS.md와 docs/factory/asset-engine/README.md를 읽고 E1 한 건만 구현해.
기준 커밋, 현재 코드, 선행 작업 완료 여부를 대조한 뒤 해당 카드와 cases.json을 읽어.
기존 동작을 먼저 재현하고 실패 테스트를 추가한 다음 최소 변경으로 통과시켜.
명시된 소유 파일과 해당 테스트만 수정해. 공용 계약 변경이 필요하면 통합 담당자에게 근거와 함께 요청해.
실제 생성, 사람 승인, 동결 해제, 라이브 설정 교체, 커밋과 푸시는 이번 위임 범위에서 제외해.
마지막에 변경 파일, 실행 명령, 성공·실패·skip, 미검증 범위, 다음 작업에 넘길 계약을 보고해.
```

H4는 **hf-game-studio 소스 저장소**에서 배정한다. 위의 첫 문장을 “hf-game-studio의 저장소 지침과 제공된 Asset Pipeline hosts.md의 H4를 읽고 H4만 구현해”로 바꾼다. 개발용 소스와 설치본을 구분한다. hf에만 필요한 변경을 Asset Pipeline 입력 검증 완화로 해결하지 않는다.

## 배정 순서와 충돌 방지

| 순서 | 작업 | 선행 | 인수 조건 | 최소 검사 |
|---|---|---|---|---|
| 1 | E1 결과 계약 | 기준 확인 | 상태·파일 역할을 사용하는 순수 함수와 사례 로더 | test_result_contract |
| 2 | E2 실행 복구 | E1 | 예약 보존, 원인 유실·중복 전송 0 | test_execution_recovery, test_manifest_writes, test_motion_executor |
| 2 | E3 일반 이미지·참조 | E1 | 규격본과 원본 구분, 참조 해시 검증 | test_image_delivery_contract, test_project_portrait, test_general_reference_edit |
| 2 | E4 Pixel64 | E1 | 실패 파일 격리, 승인 불변, 중단 세션 진단 | test_pixel_delivery_contract, test_pixel_agent_edit, test_static_approval_delivery |
| 2 | E6 음향 | E1 | WAV·FLAC·합성 구분, 청취와 승격 분리 | test_audio_delivery_contract, test_sfx_operations, test_sfx_rfxgen, test_bgm |
| 3 | E5 모션 | E2, E3, E4 | 영상 재사용, 타이밍과 출력 묶음 검증 | test_motion_delivery_contract, test_pixel64_motion, test_motion_recipe, test_motion_package |
| 4 | E7 엔진 통합 | E1~E6 | 오프라인 전체 회귀 및 실증 공백 표 | tests/integration/test_engine_contract.py, 전체 pytest |
| 5 | H1 MCP 호환성 | E7 | 입력 스키마 차이 0, 중단 판정 | test_adapter, test_run_recovery, test_tool_compat |
| 5 | H2 기능표 | E7 | 경로별 실제 지원·환경·근거 표시 | test_capability_matrix, test_pixel64_exposure |
| 6 | H3 호스트 | H1, H2 | stdio 실왕복 및 세 호스트별 검증표 | test_host_stdio, test_package |
| 6 | H4 hf-game-studio | H1, H2 | F1~F5 회귀, 안전한 선택과 중단 복구 | hosts.md의 Node 명령 |
| 7 | H5 통합 | H3, H4 | 신·구 조합, 중복 제출·잘못된 복사 0 | test_cross_host, 전체 pytest 및 hf npm test |

같은 순서의 작업만 서로 다른 브랜치에서 병렬 진행할 수 있다. 카드에 명시한 파일은 담당자 한 명만 쓴다. E1이 결과 타입과 공통 테스트 로더를 고정하고 E3~E6은 개별 모듈에 함수를 추가한다. E7이 import와 등록을 맡는다. H1은 adapter, H2는 api를 소유한다. cases.json과 배정표는 통합 담당자만 바꾼다. 실험·기준 변경을 기능 PR에 섞지 않는다.

### 사례 사용법

- engine 배열의 raw_status와 evidence는 합성 fixture의 최소 조건이다. owner별 reader가 읽는 실제 구조는 해당 테스트에서 만든다. 생략한 기본 조건은 유효한 루트, 대상 일치, 필수 증거 정상, 검토·승인 미기록이다. 임의 파일이나 실제 승인으로 대체하지 않는다.
- expect.execution, review, game_ready는 정확히 비교하고 action은 next_actions의 첫 항목과 비교한다. id 문자열에 따라 결과를 반환하는 구현은 금지한다. 순서 섞기·단일 바이트 변경 등 독립적인 실패 테스트도 넣는다.
- hosts 배열의 events는 모의 이벤트 순서다. outcome은 하네스의 관찰 판정으로 기존 MCP status와 별개다. generate_calls는 해당 시나리오에서 모의 asset_generate가 받은 호출 수, game_writes는 임시 게임 대상으로 완료한 복사 수다. 실제 외부 호출은 항상 0건이다. missing_resolution 사례는 수정된 prepareBrief가 키를 보존하고 라우팅에서 멈추는 시험이다.

### 검증과 제출

엔진의 단위 테스트명은 `tests/unit/<이름>.py`, H 작업은 `integrations/mcp/tests/<이름>.py`로 해석한다. 신규 테스트는 카드에서 작성한다. 아래는 E1 예시와 통합 검사다. 설치 전 기존 가상환경과 현재 변경을 확인한다.

```powershell
git status -sb
.venv/Scripts/python -m pip install -e ".[dev,motion,mcp]"
.venv/Scripts/python -m pytest -q tests/unit/test_result_contract.py
.venv/Scripts/python -m pytest
.venv/Scripts/assetpipe --help
git diff --check
```

보고서에 작업 ID, 기준 SHA, 소유 파일, 재현 전후, 실행한 명령과 종료 코드, 테스트 수와 skip 사유, 모의 호출 횟수, 실제 도구 실행 여부, 남은 위험을 적는다. 실패하면 후속 실행을 차단하고 마지막 유효 증거를 인계한다. 비교용 초기 기준은 b16a2fa 작업 당시 로컬 1,134 통과·2 skip이다. 새 작업의 합격선은 테스트 개수가 아니라 회귀 없음과 각 불변 조건 충족이다.

## 이번 범위에서 제외

기획서 전체 분석과 일정·비용 결정, 재시도 승인, 게임 저장소 반입 결정은 상위 담당자에게 남긴다. 새 모델·스타일, 32/128px, D4, 레거시 변경, GUI·DB, 전역 캐시 서비스, 새 MCP 도구·입력 변경은 포함하지 않는다. 사용자의 별도 실증 요청이 있을 때만 허용된 후보로 실제 검증한다. 자동 승인과 무단 재생성은 허용하지 않는다. 실제 후보 및 무거운 산출물은 workspace/에 두고 커밋하지 않는다.
