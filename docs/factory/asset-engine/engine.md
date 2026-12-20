# 1단계 · 에셋 생산 엔진 구현 명세

[작업 배정표](README.md) · [비교 조사](https://github.com/prentice7725/asset-pipeline/blob/archive/pre-cleanup-20261220/docs/research/ASSET_ENGINE_PRECEDENTS_20261212.md) · [계약 사례](cases.json) · [2단계](hosts.md)

설계 제안, 2026-12-12. 기준은 Asset Pipeline `b16a2fa`. 아래 E 번호는 미구현 작업이다. 새 엔진을 따로 만들지 않는다. 기존 Python 제작 경로에서 **실패한 파일이 채택되지 않고, 결과를 잃어도 중복 생성하지 않으며, 원본에서 필요한 변환만 다시 수행**할 수 있도록 한다.

## 1. 먼저 확인한 사실

| 현행 근거 | 문제 또는 한계 | 결정 |
|---|---|---|
| [기본 실행](../../../src/assetpipe/pipelines/__init__.py) create | 팔레트 불일치 검사가 폴더 생성 뒤에 있다. finally에서 generation.json을 읽다 실패하면 첫 예외와 최종 상태 쓰기를 놓칠 수 있다. | E2에서 사전 검사 위치와 실패 기록 순서 교정 |
| [Pixel Gate](../../../src/assetpipe/pipelines/pixel_static/__init__.py) process_candidate | FAIL 분기 전에 outputs에 PNG를 넣는다. [일반 이미지](../../../src/assetpipe/pipelines/nonpixel_image/__init__.py)는 rejected_outputs로 격리한다. | E1/E3에서 파일 존재와 사용 허가를 분리 |
| [Factory](../../../src/assetpipe/factory/executor.py) execute_file | 한 번의 예약과 해시 검사가 이미 있다. REVIEW_REQUIRED 접미사만으로는 해상도 검토와 최종 후보를 구분할 수 없다. | 기존 예산 보존, E1에서 정확한 상태표 적용 |
| [영상 실행기](https://github.com/prentice7725/asset-pipeline/blob/archive/pre-cleanup-20261220/src/assetpipe/providers/video/executor.py) | QUEUE_STARTED와 QUEUED를 구분하고 prompt_id로 이력을 검사한다. 일반 ComfyUI 호출은 [기존 실행기](../../../src/assetpipe/_ported/comfy_bridge/runner.py)에서 접수 후에 generation.json이 생긴다. | E2에서 기존 기록을 우선 읽고 접수 증거가 없는 구간을 보수적으로 처리 |
| [Pixel64 승인](../../../src/assetpipe/pipelines/pixel_static/approval.py) | 수정본은 write_new, 기존 일반 승인 경로는 write로 덮어쓴다. 기존 애니메이션이 기억한 승인 해시가 달라질 수 있다. | E4에서 첫 승인 보호. 다른 사용처의 기존 validate_approval 동작은 유지 |
| [편집 세션](../../../src/assetpipe/pixel/agent_edit.py) | result 생성 뒤 종료 기록 저장 사이에 프로세스가 사라지면 OPEN인데 재종료는 불가능할 수 있다. | E4에서 불완전 세션을 표시하고 원본을 보존 |
| [모션 계약](https://github.com/prentice7725/asset-pipeline/blob/archive/pre-cleanup-20261220/docs/factory/MOTION_JOB.md) · [실제 임포트 기록](https://github.com/prentice7725/asset-pipeline/blob/archive/pre-cleanup-20261220/docs/factory/MOTION_ENGINE_IMPORT_20261027.md) | 명시적 job과 엔진 출력은 있다. 일반 Factory의 IMAGE_TO_SPRITE는 차단된다. 기존 샘플 임포트가 새 조합의 품질을 입증하지 않는다. | E5에서 기존 영상 재처리와 엔진별 검사를 구분 |
| [오디오](../../../src/assetpipe/audio/) | SFX·BGM은 개별 검증기와 사람 청취 절차가 있다. BGM·rfxgen은 계약과 실생성 근거를 구분해야 한다. | E6에서 형식·청취·실행 증거를 각각 반영 |

상기 항목은 코드 판독이다. 실제로 재현한 범위는 [호스트 명세](hosts.md)의 관찰 기록을 본다. 새로 생성한 이미지나 음원, 실제 게임 검수 근거는 없다.

## 2. 공통 계약 · E1이 먼저 고정

새 Python 모듈 `src/assetpipe/results/`에 읽기 전용 함수를 둔다. 경로는 이하 src/assetpipe 기준이다. 원본 manifest·기존 승인·예산의 스키마나 해시를 바꾸지 않는다. 아래는 **새 내부 반환값 v1**이다. 외부 노출은 2단계에서만 한다.

- `summarize_run(path, *, kind, resolver, expected_sha256=None)`은 형식별 검증기에 위임한다. kind는 STATIC_RUN, FACTORY_RECEIPT, MOTION_JOB, PIXEL64_BUILD, VARIANT, AUDIO_RUN 중 하나다. 파일명만 보고 추측하지 않는다. 기존의 더 강한 검증 인자(예: motion job의 계획과 영수증 해시, allowed_roots)는 호출자가 반드시 전달한다. 증거를 제공할 수 없으면 미검증으로 반환한다.
- `classify(raw_status, output_class, evidence)`는 부작용 없는 상태 변환이다. `select_artifacts(items, requested_role)`는 검증된 역할 하나 또는 명시한 묶음만 반환한다. 디렉터리 정렬이나 확장자 우선순위는 사용하지 않는다.
- `result_v1` 필수 키와 타입은 아래 예시를 따른다. execution은 실행 종료 여부다. review는 해당 산출물의 명시적 검토 범위다. game_ready는 모든 신규 경로에서 false다.

```json
{
  "version": 1,
  "execution": "COMPLETED",
  "engine_status": "RESOLUTION_REVIEW_REQUIRED",
  "technical_qa": "PASS",
  "review": "RESOLUTION_REQUIRED",
  "dispatch": "CONFIRMED",
  "artifacts": [],
  "blocked_reason": null,
  "next_actions": ["REQUEST_RESOLUTION_REVIEW"],
  "game_ready": false
}
```

예시는 역할이 확정된 납품 파일이 아직 없는 경우다. 프리뷰 경로가 검증되면 review 전용 항목으로 포함한다. engine_status는 원문 또는 아직 없으면 null. technical_qa는 PASS, FAIL, NEEDS_REVIEW, NOT_RUN, UNKNOWN. dispatch는 NOT_SENT, ATTEMPTED, CONFIRMED, UNKNOWN, NOT_APPLICABLE. 생성 호출이 없는 재처리는 NOT_APPLICABLE. blocked_reason은 null 또는 `{code,stage,detail}`이며 detail은 사용자 자료·절대 경로·토큰을 제거한 설명이다. next_actions는 허용된 안내 코드 배열로, 명령 실행이나 승인 권한을 주지 않는다.

| 조건, 위에서부터 우선 | execution / review | 내보낼 수 있는 것 | next_actions |
|---|---|---|---|
| 원본 변조, 허용 루트 이탈, 필수 출력 손상 | BLOCKED / NOT_ELIGIBLE | 없음 | INSPECT_EVIDENCE |
| 실행 결과 미확정, 접수 여부 불명 | UNKNOWN / NOT_ELIGIBLE | 없음 | RECONCILE_ONLY |
| 시작·실행 중이며 생존 증거 있음 | RUNNING / NOT_ELIGIBLE | 없음 | POLL |
| BLOCKED, UNAVAILABLE, 사전 조건 누락 | BLOCKED / NOT_ELIGIBLE | 없음 | FIX_INPUT 또는 CHECK_ENVIRONMENT |
| FAILED 또는 **필수 최종** 게이트 FAIL | FAILED / NOT_ELIGIBLE | 진단 전용 | INSPECT_FAILURE |
| PIXEL_GATE_REVIEW_REQUIRED | COMPLETED / TECHNICAL_REQUIRED | 검토 전용 | REQUEST_TECHNICAL_REVIEW |
| RESOLUTION_REVIEW_REQUIRED | COMPLETED / RESOLUTION_REQUIRED | 검토 전용 | REQUEST_RESOLUTION_REVIEW |
| EXPORT_READY_REVIEW_REQUIRED, CANDIDATE_READY_REVIEW_REQUIRED, 검증한 모션·편집 후보 | COMPLETED / HUMAN_REQUIRED | 후보와 검토 자료 | REQUEST_HUMAN_REVIEW |
| 오디오 후보와 청취 미완료 | COMPLETED / LISTENING_REQUIRED | 청취용 후보 | REQUEST_LISTENING |
| 검증된 청취 기록 | COMPLETED / LISTENED 또는 HOLD | 관찰과 대상 해시 | REQUEST_HUMAN_REVIEW 또는 INSPECT_FAILURE |
| 사람의 유효한 범위별 승인 | COMPLETED / APPROVED_FOR_SCOPE | 승인 기록에 포함된 바이트만 | CHECK_TARGET_IMPORT |
| 알 수 없는 상태, 누락된 증거 | UNKNOWN / NOT_ELIGIBLE | 없음 | INSPECT_EVIDENCE |

**판정 규칙**. 실패·불명 판정이 승인보다 우선한다. 정상 완료인 경우에만 유효한 승인/청취 기록이 기본 후보 상태를 대체한다. 원본 분석이 FAIL이어도 문서화된 허용 변환 후 필수 게이트가 통과한 경우 초기 분석은 이력이다. 기존 경로가 중단하도록 정한 FAIL을 무시하지 않는다. 투명 납품만 막히면 불투명 마스터 상태는 유지하되 투명 요청에는 BLOCKED를 반환한다. 검토 가능한 후보와 게임으로 복사할 수 있는 승인본은 다르다.

산출물 항목은 `{id,role,path,sha256,bytes,usage,bundle_id}`. id는 run 내 고유 문자열, path는 허용 루트에서 검증한 실제 파일, sha256은 소문자 64자리, bytes는 정수, bundle_id는 없으면 null. usage는 DIAGNOSTIC, REVIEW_ONLY, CANDIDATE, APPROVED_FOR_SCOPE. 역할은 SOURCE, PREVIEW, OPAQUE_MASTER, TRANSPARENT_DELIVERY, IMAGE, AUDIO_ORIGINAL, AUDIO_WAV, FRAME, SHEET, TIMING, GODOT, PHASER, REPORT. 승인 범위는 관련 기록의 경로·해시·대상 해시로 검증한다. 승인되지 않은 경로에 새 승인 제도를 임의로 만들지 않는다. 증거가 없는 해시는 현재 측정값으로만 기록하고 과거 일치로 표시하지 않는다.

## 3. 작업 카드

### E1 · 결과 해석과 파일 선택

**소유** — results/__init__.py, results/state.py, results/artifacts.py, tests/unit/test_result_contract.py. 별도 경로별 reader는 E3~E6 소유다. E1은 순수 함수와 공통 타입을 제공하고 E7이 연결한다.

1. 위 상태표와 [사례 파일](cases.json)을 매개변수 테스트로 고정한다. 예외 문자열 파싱보다 기존 상태·검사 코드·검증기 판정을 우선한다.
2. 허용 루트는 paths.RootResolver를 유지한다. 출력 파일은 해당 실행 폴더 또는 검증된 별도 납품 폴더에 속해야 한다. 경로 이탈, 역할 중복, 일부 묶음 누락, 해시 불일치 시 선택 결과는 비운다. 원래 실패 증거는 내부 기록에 유지한다.
3. 산출물 순서를 바꿔도 선택 결과가 동일하고 PNG 두 개가 같은 역할인데 식별자가 없으면 AMBIGUOUS_ARTIFACT로 차단한다. 구형 기록을 읽을 때 어떤 파일도 수정하지 않는다.

### E2 · 실행 기록과 중단 판정

**소유** — pipelines/__init__.py, 신규 manifests/execution.py, providers/comfyui/__init__.py, tests/unit/test_execution_recovery.py. Factory와 영상 실행기의 예약은 기존 권위 기록으로 유지한다.

1. 순수 입력 오류는 폴더 생성 전 처리한다. 시작 증거는 run 내부 별도 파일에 기록한다. 최종화 시 손상된 compiled_prompt.json·generation.json을 각자 처리해 최초 오류를 유지하고 부수 오류를 구분한다. 마지막 쓰기 자체가 실패하면 성공을 반환하지 않는다.
2. 실행 ID별 독점 생성으로 동시 진입을 제어한다. 로컬 시작 → 공급자 호출 직전 → 접수 확인 → 출력 확보 → 최종 QA → 종료 순서로 관찰한 사실만 남긴다. 기존 예약 ID는 참조만 한다. 호출 직전 표시를 큐 접수 증거로 쓰지 않는다. 기존 _ported 내부를 수정하지 않으며 prompt_id를 모르면 null이다.
3. 생존 확인에는 실행 ID와 프로세스 생성 시각 등 일치 증거를 사용한다. PID 단독·오래된 시간·빈 history로 실패나 미실행을 확정하지 않는다. 로컬 최종 기록이 검증되면 이를 우선한다. 확인된 prompt_id로 같은 작업만 조회할 수 있다. 조회는 큐 제출·취소·새 예약을 하지 않는다.
4. 수집 도중 중단, 응답 유실, 이력 삭제, PID 재사용, 부분 JSON, 동시 호출을 가짜 공급자로 시험한다. 같은 예약에서 실제 전송 횟수 최대 1, 미확정 자동 재전송 0, 최초 실패 원인 보존. 독립적인 두 후보 생성 의도까지 합치지 않는다.

### E3 · 일반 이미지·참조 편집

**소유** — results/images.py, pipelines/nonpixel_image/__init__.py, portrait_delivery.py, factory/variant.py, tests/unit/test_image_delivery_contract.py. 기존 [참조 편집 계약](../IDENTITY_VARIANT.md)과 [넌픽셀 계획](https://github.com/prentice7725/asset-pipeline/blob/archive/pre-cleanup-20261220/docs/factory/NONPIXEL_PRODUCTION_PLAN_20261027.md)을 먼저 확인한다.

- 일반 이미지, 투명 초상화, 명시적 참조 편집 각각에서 원본·규격 변환본·미리보기·거절본을 구분한다. 크기·알파·용량은 요청된 조건만 검사한다. 프로젝트 Visual SOT 우선순위, 원본 RGB 보존 규칙, 외부 CLI의 seed 미지원 표기를 유지한다.
- 변형은 부모 해시, 실제 전달한 참조, 편집 종류와 보존 목록을 검증한다. 편집 후 부모의 내용과 상태는 그대로여야 한다. 동일 인물 수용과 최종 미술 승인을 구분한다.
- 사전 검사에서 미지원 형식·참조 수·누락된 프로필을 거부한다. 다른 모델로 우회하지 않는다. 원본만 유효하고 변환이 실패하면 원본에서 별도 출력 폴더로 변환하는 Python 함수를 시험한다. 생성 호출 0, 원본 변경 0, 유효 후보만 반환한다.

### E4 · Pixel64 마스터·편집·승인

**소유** — results/pixel.py, pipelines/pixel_static/{__init__,approval}.py, pixel/agent_edit.py, tests/unit/test_pixel_delivery_contract.py. [D0–D3 지시서](../PIXEL64_AGENT_EDIT.md)와 기준 커밋 포함 여부를 먼저 확인한다.

- FAIL 이미지를 진단용으로 분류하고 신규 실패 run의 후보 outputs는 비운다. 구형 실패 run은 읽을 때 격리한다. 최종 게이트, 해상도 선택, Aseprite 내보내기, 정지 승인, 납품 승인 순서를 강제한다. 기술 리뷰가 필요한 후보에 승인 버튼을 안내하지 않는다.
- 일반 승인도 기존 경로에 write_new로 한 번만 쓴다. 동일 대상 재요청에 기존 파일을 반환하거나 명시적 ALREADY_APPROVED로 거부하되 바이트를 바꾸지 않는다. 변경된 요청은 충돌로 차단한다. 기존 승인 갱신에 의존하는 사용처를 조사해 별도 호환성 테스트를 먼저 제출한다. 승인 버전 교체는 후속 결정이다.
- 수정본에 투명 납품까지 필요하면 **편집 종료 → 수정본에서 pixel-transparent 및 왕복 → 두 파일을 사용자에게 제시 → 동의한 범위만 단일 approve-static --edit-report … --transparent …** 순으로 처리한다. 이미 승인한 세션을 덮어써 납품을 덧붙이지 않는다. 기존 지시서의 실제 확인 3~4단계와 순서가 다른 이유를 안내한다.
- OPEN + result 존재, CLOSED + 보고서 누락, 해시 누락은 INCOMPLETE_SESSION으로 표시한다. 같은 세션을 다시 사용하지 않는다. 유효하지 않은 승인·중간 보고서 변경·구형 승인 덮어쓰기·권한 없는 승인·투명본 원본 오인 테스트를 추가한다. 기존 validate_approval, 레거시 애니메이션, _ported, D4는 변경하지 않는다.

### E5 · 일반 모션과 Pixel64 모션

**소유** — results/motion.py, motion/exports.py, factory/motion.py, pixel/motion64/__init__.py, tests/unit/test_motion_delivery_contract.py. 기존 inspect_job과 validate_animation_approval을 사용한다.

- 일반 모션은 명시적인 1장 부모와 고정된 job만 사용한다. create의 motion-job, factory_motion.json, 계획 해시·검사 해시를 구분한다. 외부 입력 2~3장 및 일반 Factory 모션 실행은 활성화하지 않는다.
- 프레임 순서·갯수·선택 인덱스·피벗·태그·각 duration·총 재생 시간·루프·시트 경계·출력 해시를 **실제 파일을 다시 읽어** 대조한다. Pixel64는 걷기·대기 반복, 공격 단발을 각각 검사한다. master_lock이 있으면 최종 시트와 실제 내보낸 프레임의 RGBA를 대조하고 입력과 혼동하지 않는다. 불일치 시 차단하고 D4 편집 기능은 구현하지 않는다.
- 단계 재사용은 먼저 기존 영상 → 프레임 → 변환 → 시트 → 엔진별 출력 한 경로로 한정한다. 키는 정렬된 JSON 객체의 UTF-8 SHA-256이다. 입력 배열 순서, 역할별 해시, 단계 관련 설정, 구현 지문, 실제 도구 버전, 해당 타깃을 포함한다. 불명 버전·출력 변조 시 재사용하지 않는다. 타깃 설정만 바뀌면 공통 프레임을 검증 후 새 폴더에 재사용한다. 기존 inspect_job이 구현 변경으로 거부한 실행은 그대로 차단하고, 새 계획에서 독립 검증된 원본만 다시 입력한다.
- 검수용 내보내기와 실제 게임 편입은 분리한다. 임시 프로젝트에서 Godot 로드와 Phaser 메타데이터·재생을 각각 확인하고 근거가 없으면 NOT_RUN으로 남긴다. 새 실영상 생성, 게임 저장소 수정, 자동 접지 승인은 없다.

### E6 · SFX·BGM

**소유** — results/audio.py, audio/{sfx,bgm,rfxgen}.py, pipelines/{sfx,bgm}/__init__.py, tests/unit/test_audio_delivery_contract.py. [BGM](../../BGM.md)과 [rfxgen](../../SFX_RFXGEN.md)을 따른다.

- SFX는 원본 FLAC과 WAV를 구분하고 기존 validate_receipt로 길이·파일·검사 내역을 대조한다. 합성 SFX는 명시한 사람이 만든 .rfx 입력과 출력 WAV를 검증한다. FLAC을 일괄 요구하지 않는다. 임의 프리셋·레이어링·다른 음원으로 대체하지 않는다.
- BGM은 실제 계약에 맞는 파일과 샘플레이트·길이·음량·루프 경계 보고서를 확인한다. 음량 미측정은 0으로 대체하지 않는다. 무음·클리핑·길이 오류·변조·청취 HOLD를 개별 시험한다. 기존 임계값의 근거 없이 새 자동 탈락 기준을 만들지 않는다.
- 사람이 청취한 기록만 LISTENED로 표시한다. 합성 시험 신호로 계약을 통과해도 BGM·rfxgen 실생성 증거 또는 게임 사용 승인으로 승격하지 않는다.

### E7 · 통합과 1단계 종료

**소유** — results/readers.py, factory/executor.py, 신규 tests/integration/test_engine_contract.py, .github/workflows/asset-engine-offline.yml, docs/USAGE.md. E1~E6 이후 한 담당자가 reader를 등록한다.

1. 별도 CLI·MCP 계약을 만들기 전에 Python 호출로 [사례](cases.json)를 전부 검증한다. Factory는 기존 승인·예약·경로 검사를 계속 수행하며 명시한 출력 종류별 후보만 인정한다. 수동 해상도 심사를 기다리는 상태를 완성 납품으로 승격하지 않는다.
2. Python 3.11·3.13에서 오프라인 회귀를 수행한다. Windows 경로·공백·한글·동시 쓰기와 다른 환경의 차이를 분리한다. GPU·실제 Aseprite·FFmpeg·엔진 의존 검사는 설치 여부와 skip 이유를 기록한다. 일괄 skip 추가나 임의 PASS 대체를 금지한다.
3. 비디오·이미지·음향별로 정상 1건, 변조 1건, 실패 1건, 구형 기록 1건 이상을 검증한다. 서로 다른 출력 종류가 무관한 provider를 호출하지 않아야 한다. 테스트에서 외부 생성·자동 승인·예산 재사용·기존 승인 해시 변경은 각각 0건이다.
4. 결과표에 경로별 계약 검사, 도구 실실행, 사람 검수, 실제 게임 임포트를 따로 적는다. 미실행은 NOT_RUN. 미검증 경로는 기존 차단 상태로 유지할 때에만 2단계의 읽기 전용 연결에 포함한다. 활성화 변경은 이 작업의 범위 밖이다.
