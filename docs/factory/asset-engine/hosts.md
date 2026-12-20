# 2단계 · AI 호스트와 오케스트레이터 연결 명세

[작업 배정표](README.md) · [엔진 계약](engine.md) · [계약 사례](cases.json)

2026-12-12 설계 제안. E7 통과 후 시작한다. 설치된 서버와 호스트 설정은 변경하지 않는다. 지원 범위는 Codex 로컬, Claude Code, Gemini CLI, hf-game-studio다. 웹 채팅·클라우드 런타임이 사용자 PC의 stdio 서버와 파일을 곧바로 읽을 수 있다고 가정하지 않는다.

## 1. 실제 호출 경계에서 확인한 문제

검토 기준은 Asset Pipeline `b16a2fa`, 이웃 저장소 hf-game-studio HEAD `a8d5632`의 로컬 작업 트리다. 후자에는 다른 변경이 있었다. 2026-12-12 확인한 저장소와 설치본의 `scripts/assets.mjs`는 SHA-256 `31b512e317a4d911d2e578f2d274f1491b1ff28a005f2374d8a7c928323c8dc3`로 일치했다. 버전이 다르면 줄 번호보다 함수명과 재현 결과를 우선한다.

| 번호 | 관찰과 근거 | 영향과 처방 |
|---|---|---|
| F1 · 재현 | Python api.build_brief → Node prepareBrief → Python brief.validate. PIXEL_STATIC에서 assets.mjs 383행이 resolution을 삭제한다. 엔진은 필수 키로 요구한다. hf tests/assets.test.mjs 219행은 오히려 삭제를 기대한다. | `constraints: 'resolution' is a required property`. 키를 null로 유지하거나 확인된 native 64 규격에 [64,64]를 넣으면 둘 다 ROUTED. 일반 제작·Factory 차이는 H4 참조 |
| F2 · 코드 판독 | prepareBrief 379행은 workflow_id가 있으면 allow_experimental을 true로 설정한다. 엔진 registry는 검증 근거가 달라지면 VALIDATED를 EXPERIMENTAL로 내릴 수 있다. | 워크플로 선택과 실험 허용을 독립적으로 확인한다. 강등 시 새 동의 없이 실행 금지 |
| F3 · 일부 재현 | 임시 합성 manifest로 Adapter.inspect를 호출하면 FAILED에도 경로 하나를 반환한다. hf generate는 pickOutput으로 첫 확장자를 복사하고 pick은 approved와 규격을 검사하지만 실패 상태·원본 해시 검증이 없다. | 실제 게임 반입은 실행하지 않았다. 실패 파일은 진단 열람만 허용하고 두 시점 모두 채택을 차단한다 |
| F4 · 재현 | 새 Adapter 객체에 자식 추적 정보가 없는 합성 요청과 manifest를 주면 각각 STARTING, RUNNING으로 남는다. hf의 TIMEOUT은 원격 실패 증거가 아니다. | E2와 H1에서 미확정 상태로 분리하고 H4에서 같은 run_id만 재조회한다 |
| F5 · 코드 판독 | generate는 후보별 UUID를 생성한다. hf는 응답을 받은 뒤에야 note에 run_id를 쓴다. note 읽기 예외를 모두 신규 노트로 취급하고, 조회 후 실패 정지는 FAILED와 TIMEOUT에 한정된다. | 응답 유실·손상 노트·BLOCKED/UNAVAILABLE 후 다음 후보 실행을 막는다 |
| F6 · 코드 판독 | api.capabilities의 animation_actions는 레거시 경로 기준이다. asset_continue_animation은 기존 brief로 다시 generate한다. 일반 모션은 명시적 job, Pixel64 모션은 별도 CLI다. | 지원하지 않는 MCP 호출을 유도하지 않도록 인터페이스별 기능표를 제공한다 |

### F1 재현 명령

두 저장소가 같은 부모 폴더에 없으면 첫 줄만 바꾼다. Asset Pipeline 루트의 PowerShell과 Node 24 환경에서 실행한다. 실제 생성·서버 등록·게임 쓰기는 없다.

```powershell
$hf = (Resolve-Path ../hf-game-studio/scripts/assets.mjs).Path
@'
import json, subprocess, sys
from pathlib import Path
from assetpipe import api
from assetpipe.brief import validate
js = """import {prepareBrief} from '%s'; import fs from 'node:fs';
const b=JSON.parse(fs.readFileSync(0,'utf8'));
console.log(JSON.stringify(prepareBrief(b,{asset_pipeline:{output_class:b.output_class,workflow_id:'krea2_pixel64'}},{file:'a.png',width:64,height:64,alpha:true})))""" % Path(sys.argv[1]).as_uri()
b = api.build_brief(request_text='test', output_class='PIXEL_STATIC', workflow_id='krea2_pixel64')
p = json.loads(subprocess.check_output(['node','--input-type=module','-e',js],input=json.dumps(b).encode()))
for x in [p]+[{**p,'constraints':{**p['constraints'],'resolution':size},'workflow_preferences':{'id':'krea2_pixel64'}} for size in (None,[64,64])]:
    print(x['constraints'], x['workflow_preferences'])
    try:
        validate(x)
        print(api.route_brief(x,Path.cwd())['status'])
    except ValueError as e:
        print(e)
'@ | .venv/Scripts/python -B - $hf
```

ROUTED만으로 설치·모델 가용성이나 생성 성공을 주장하지 않는다. F3·F4는 [Adapter](../../../integrations/mcp/tools/adapter.py)의 임시 output_root 아래 프로젝트/requests/{32자리 소문자 hex}.json에 STARTING과 manifest 경로를 기록하고, **새 인스턴스**로 inspect한다. manifest 없음, RUNNING, FAILED + outputs 1개, RESOLUTION_REVIEW_REQUIRED를 각각 시험한다. 임시 폴더의 합성 파일만 사용한다.

## 2. H1 · 기존 MCP 계약 보존과 상태 조회

**소유** — Asset Pipeline의 integrations/mcp/tools/adapter.py, tests는 integrations/mcp/tests/test_run_recovery.py, test_tool_compat.py. [서버](../../../integrations/mcp/server/__init__.py)의 입력과 툴 수는 고정한다.

| 도구 | 지원하는 행동 | 반환·중단 규칙 |
|---|---|---|
| asset_capabilities | 현재 서버가 가진 기능 확인 | H2 기능표, 명시적 선택 필요 여부와 설치 확인 결과 |
| asset_build_brief | 기존 요청서 작성·검증 | BRIEF_READY인 경우에만 다음 단계. 문서에서 정본을 임의 추출하지 않는다 |
| asset_route | 사전 검사 | ROUTED도 실행 허가가 아니다. BLOCKED면 생성 0 |
| asset_generate | 기존 지원 범위에서 한 번 제출 | 기존 run_id로 추적. 응답을 잃으면 자동 재호출 금지 |
| asset_inspect_run | 요청 상태와 증거 조회 | 기록 재검증 후 result_v1 추가. GPU 제출, 자동 승인, 자동 복구 실행 0 |
| asset_continue_animation | 레거시 호환 경로 | Pixel64 수정 마스터, 일반 motion-job을 이 도구로 우회하지 않는다 |

- 변경 전 기준 커밋의 tools/list에서 이름별 inputSchema를 정렬해 테스트 fixture로 고정한다. 같은 Python·MCP 버전에서 비교한다. 도구 6개, additionalProperties=false, 기존 필드·필수 여부 동일. 임의 키를 brief 안에 숨겨 idempotency_key를 전달하지 않는다.
- 기존 최상위 status, engine_status, outputs, qa, run_id, review_items, static_approval, edited_static_approvals는 호환 유지. 신규 result_v1은 inspect의 추가 객체다. 알 수 없는 실행은 구형 소비자에게 status=FAILED, error_code=RUN_STATE_UNKNOWN, outputs=[]로 안전하게 중단시키고 result_v1.execution=UNKNOWN과 RECONCILE_ONLY로 구분한다. 실제 엔진 기록에 FAILED를 덮어쓰지 않는다.
- 구형 소비자가 받을 outputs에는 실패·미확정·기술검토·해상도검토 시 채택 가능한 파일을 싣지 않는다. 기존 사용자에게 필요한 미리보기는 별도 review 자료에 보존한다. 이 의미 변경은 호환성 시험을 거쳐 배포한다. 기존 계약이 깨지면 구형 서버 유지, H4 방어부터 배포하고 재검증한다.
- 현재 자식 핸들은 같은 프로세스에서만 유효하다. 자식이 정상적으로 시작하는 순간의 경합은 STARTING으로, 추적 상실 시 E2를 통해 판정한다. 최종 manifest가 있는 경우에도 승인·파일·프로젝트 일치 확인을 생략하지 않는다. 다른 프로젝트와 같은 ID를 발견하면 차단한다.
- 실행 자체의 오류와 정상적으로 조회된 실패 기록을 구분한다. 잘못된 MCP 요청은 기존 프로토콜 오류, 실행 실패의 조회는 정상 응답 안의 상태다. stdout은 프로토콜 전용이다. [MCP Tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools#structured-content) 기준 structuredContent와 텍스트 JSON의 의미가 같은지 실제 stdio 왕복으로 확인한다. 잘못된 JSON·isError면 중단한다.

## 3. H2 · 기능표와 에이전트 응답

**소유** — src/assetpipe/api.py, 신규 src/assetpipe/results/capabilities.py, integrations/mcp/tests/test_capability_matrix.py. H1은 result_v1을 조립하고 H2는 기능표만 조립한다.

- 기존 응답에 capabilities_v1을 더한다. 행 키는 (output_class, workflow_id, interface, operation). registry_status, selection, environment, evidence, requirements, actions, review_required를 구분한다. environment는 READY/BLOCKED/UNKNOWN, evidence는 CONTRACT_ONLY/OFFLINE_TESTED/REAL_RUNS/REAL_VERIFIED/UNKNOWN. REAL_RUNS는 검증 기록은 없지만 output_root 아래에 끝난 run 기록이 있다는 뜻이다. review_required는 생성 행 모두 ADOPTION이다. 현재 요청의 실행 권한은 capabilities에서 부여하지 않는다.
- registry.load_registry의 유효 상태와 기존 diagnose 결과를 읽는다. 모델·노드·도구를 확인하지 못하면 UNKNOWN이다. ComfyUI 접속만으로 특정 그래프를 READY로 만들지 않는다. ACTIVE와 REAL_VERIFIED를 독립 표시한다. 설치된 서버가 새 기능표를 제공하지 않으면 해당 기능은 미확인으로 남긴다.
- [기존 API](../../../src/assetpipe/api.py)의 레거시 walk 제한을 명시하고 Pixel64 walk/idle/attack은 CLI_ONLY로 표시한다. 편집은 CLI_ONLY, 채택(ADOPT)은 출력 종류마다 사람이 하는 CLI 단계로 표시한다. BGM/rfxgen의 실증 근거가 없으면 CONTRACT_ONLY로 남긴다.
- 응답에 전체 로그·프롬프트·Base64·비밀값을 추가하지 않는다. 호스트는 요약만 모델에 전달하고 상세 자료는 명시된 허용 경로로 필요할 때만 읽는다. 테스트는 고정 fixture의 직렬화 크기 전후와 누락 필드를 기록한다. 기존 상세 필드 삭제는 별도 호환성 변경이다.

## 4. H3 · Codex, Claude Code, Gemini CLI 연결

**소유** — Asset Pipeline plugin/references/ 아래 호스트별 문서, integrations/mcp/tests/test_host_stdio.py. 기존 플러그인 설정·설치본·개인 설정은 수정하지 않는다. 착수 시 아래 공식 문서와 설치 버전을 대조한다.

| 호스트 | 설정 예시 | 개별 확인 |
|---|---|---|
| [Codex MCP](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) | 로컬 stdio, config.toml의 mcp_servers.asset_pipeline, command와 args, enabled_tools | 조회 프로필은 조회 4종만 허용한다. 앱과 CLI에서 실제 선택된 실행 경로를 각각 확인한다 |
| [Claude Code MCP](https://code.claude.com/docs/en/mcp#installation-scopes) | 개인 시험은 local 범위. 팀 공유 .mcp.json은 별도 배포 결정 | 프로젝트 범위와 user 범위의 동명 서버 충돌, 이전 플러그인 중복을 확인한다 |
| [Gemini CLI MCP](https://geminicli.com/docs/tools/mcp-server/) | settings.json의 mcpServers, includeTools, trust=false | 제외 목록과 이름 충돌, 프로젝트 신뢰 상태를 확인한다. Gemini API 직접 호출과 Gemini CLI의 MCP 실행을 구분한다 |
| hf-game-studio | Node가 서버를 직접 실행한다. 시험에서는 HFGS_ASSET_MCP로 임시 명령을 주입한다 | 호스트에 등록한 서버와 실제 Node가 찾은 실행 경로·버전이 같은지 검사한다 |

조회 4종은 capabilities, build_brief, route, inspect_run이다. 호스트별 샘플은 동일한 절대 실행 파일과 분리된 인자 배열, 명시한 --config를 사용한다. 작업 폴더와 사용자 환경에 우연히 의존하지 않는다. 서버 등록과 실제 쓰기 권한은 별개다.

**검증** — 임시 설정에서 initialize → tools/list → capabilities → build_brief → route → 준비된 가짜 run 조회. 정상·차단·호출 오류·시간 초과·한글 및 공백 경로를 포함한다. 도구 호출 기록과 선택한 서버 버전만 남긴다. 호스트별 실연결을 하지 못하면 NOT_RUN이다. 테스트 클라이언트 하나가 통과해도 세 호스트를 일괄 PASS 처리하지 않는다. CLI 전용 단계는 필요한 증거와 절차만 안내하고 권한 확인 없이 셸을 호출하지 않는다.

## 5. H4 · hf-game-studio 전용 변경

**별도 저장소** — hf-game-studio의 scripts/assets.mjs, tests/assets.test.mjs, 필요 시 신규 tests/asset-pipeline-contract.test.mjs만 소유한다. 설치된 ~/.codex/skills 복사본은 편집하지 않는다. 작업 전에 해당 저장소 지침·사용자 변경을 확인한다. task 스키마, 검사 기준, 게임 매니페스트 변경은 제외한다.

1. **요청**. prepareBrief에서 PIXEL_STATIC은 resolution 키를 유지한다. 명시적 krea2_pixel64에서 native 64 계약을 사용할 때 [64,64], 그 외 크기 미지정은 null. 일반 Factory PIXEL64 계약은 [64,64] 필수다. 상위 게임의 납품 크기 128을 생성 크기로 복사하지 않는다. 다른 크기 제작을 활성화하지 않는다. alpha와 max_kb는 납품 요구로 보존한다. 기존 삭제 기대 테스트를 실제 엔진 스키마 왕복 테스트와 함께 교정한다.
2. **동의**. workflow_id만으로 allow_experimental을 true로 만들지 않는다. 이미 검증 가능한 사용자 동의가 없는 실험 경로는 BLOCKED로 멈춘다. 현 입력에서 동의 출처를 표현할 수 없으면 요구 조건을 명시하고 별도 설계에 넘긴다. brief를 수정한 뒤 다시 route한다.
3. **실행 기록**. 요청 전 task_id, project_id, 대상 상대 경로, task·규격·brief 해시, 후보 순번, 로컬 의도 ID, seed, 선택한 workflow와 상태를 note에 먼저 저장한다. 같은 작업의 동시 실행은 배타적 생성으로 막는다. 노트 파일이 없는 경우만 초기화한다. 파싱 실패·동일 task_id의 다른 프로젝트·변경된 대상은 충돌로 중단한다. 기존 기록을 삭제하지 않는다.
4. **응답 유실**. run_id 수신 즉시 저장한다. 이후 연결이 끊기면 status에서 기존 ID만 조회한다. ID를 받기 전에 끊기면 UNKNOWN으로 멈추고 해당 요청의 수동 대조를 요구한다. 현행 6개 MCP 입력으로 서버 전역의 정확히 한 번 실행은 보장할 수 없다. 내용이 같은 다른 후보를 자동 병합하지 않는다. 일반 task retry가 생성 재시도로 이어지지 않게 한다.
5. **후보 반복**. 명시적으로 허용된 후보 수 안에서 각각 독립 실행한다. STARTING/RUNNING만 제한 시간 내 조회한다. FAILED, BLOCKED, UNAVAILABLE, TIMEOUT, UNKNOWN, 무결성 오류, 모르는 상태는 현재 반복을 즉시 종료한다. 납품 역할이 불명확하거나 기술 검토가 남으면 후보 생성을 더 진행하지 않는다.
6. **선택**. 생성 직후와 pick 양쪽에서 result_v1 및 저장한 해시를 다시 검사한다. 실패한 raw 이미지는 진단용으로만 표시한다. 첫 PNG 탐색을 제거하고 투명 요청은 TRANSPARENT_DELIVERY, 효과음은 AUDIO_WAV만 선택한다. 구형 응답에서 역할·QA가 불명확하면 검토용으로만 남긴다. --from도 허용한 변환의 입력·출력 해시와 사용자 확인이 없으면 거부한다.
7. **게임 반입**. 사용자 확인은 정확한 후보 해시에 묶는다. Pixel64의 별도 마스터·투명 승인 근거도 필요하다. 일반 이미지·음향은 기존 시각·청취 검토 규칙과 실제 사용자 pick을 요구한다. --approved 자동 부여 금지. checkAsset, 규격과 경로를 재검사하고 대상이 계획 뒤 바뀌면 중단한다. 복사 후 해시와 출처를 남긴다. 프로젝트 편입을 엔진의 game_ready=true로 환산하지 않는다.

**완료 검사** — Node 24 이상, hf 저장소에서 `node --test tests/assets.test.mjs tests/check-assets.test.mjs`와 `npm test`. Python 실제 서버를 임시 설정으로 시작해 F1을 다시 검증한다. 생성·복사는 모의 공급자와 임시 게임 저장소만 사용한다. F2~F5 각 사례에서 차단 뒤 추가 제출 0, 승인 없는 게임 쓰기 0, 같은 run_id 재조회 시 신규 생성 0, 다른 프로젝트 note 재사용 0을 단언한다.

## 6. H5 · 통합과 되돌리기

**소유** — Asset Pipeline integrations/mcp/tests/test_cross_host.py, plugin/README.md. hf 변경은 해당 저장소 담당자가 별도 PR로 관리한다.

1. 구 서버 × 구 클라이언트는 기준 관찰만 수행한다. 신 서버 × 구 클라이언트는 필수 키·구형 상태·실패 격리, 구 서버 × 신 클라이언트는 안전한 거부, 신 서버 × 신 클라이언트는 정상 후보 선택까지 대조한다. 위험한 구 조합으로 실제 생성하지 않는다.
2. 코드 작업은 E → H 순이다. 배포는 별도 허가 후 실패를 차단하는 소비자 방어를 먼저 적용하고 검증된 서버를 연결한다. 실패하면 이전 고정 버전으로 돌리고 미확정 요청은 재제출하지 않는다. 승인·작업·예산 기록은 되돌리거나 삭제하지 않는다.
3. 호스트별 서버 경로 식별값·버전, 도구 입력 해시, 실제 호출 수, 보존된 run_id, 판정, 미검증 사유를 보고한다. 로그·원본 자료는 저장소에 커밋하지 않는다. 호스트 등록, 플러그인 교체, production 활성화는 이 문서로 허가되지 않는다.
