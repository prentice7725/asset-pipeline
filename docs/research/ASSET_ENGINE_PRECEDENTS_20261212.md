# 에셋 제작 엔진 선례와 적용 기준 — 2026-12-12

공식 문서에 근거한 설계 제안이다. 외부 도구 실행이나 통합 검증은 수행하지 않았다. 적용 범위는 [저장소 지침](../../AGENTS.md)과 [모션 작업 계약](../factory/MOTION_JOB.md)을 따른다.

## 1. 어떤 산출물을 다시 만들 것인가

O3DE Asset Processor는 의존 작업이 변하면 해당 작업에 의존하는 소스를 다시 처리한다. 빌더의 버전 지문이 바뀌면 그 빌더를 사용한 소스도 재처리한다. 캐시에는 대상 플랫폼별 제품, 작업 정보와 의존 관계가 들어간다. [O3DE 의존 작업과 빌더 변경](https://docs.o3de.org/docs/user-guide/assets/pipeline/source-assets/#changes-to-job-dependencies) · [Asset Cache](https://www.docs.o3de.org/docs/user-guide/assets/pipeline/asset-cache/)

**적용 제안** — 결정적으로 재현할 수 있는 변환마다 입력의 역할·순서·내용 해시, 해당 단계의 설정, 변환기와 도구 버전, 필요한 대상 플랫폼을 정규화해 키를 만든다. 재사용할 때에는 실제 출력 해시도 대조하고 현재 게이트를 확인한다. 생성 원본, 편집본과 승인 기록은 캐시를 비워도 보존한다. 의존성 변경으로 생성 요청을 자동 제출하지 않는다.

## 2. 접수 후 연결이 끊기면 어떻게 복구할 것인가

ComfyUI는 POST /prompt에서 검증한 요청을 대기열에 넣고 prompt_id와 번호를 반환한다. GET /queue로 현재 대기열을, GET /history/{prompt_id}로 개별 이력을 조회한다. 이력은 삭제할 수 있다. [ComfyUI 서버 경로](https://docs.comfy.org/development/comfyui-server/comms_routes)

**적용 제안** — 전송 전에 로컬 실행 ID, 예약과 요청 해시를 기록하고 응답을 받으면 prompt_id를 연결한다. 연결이 끊기면 해당 ID로 기존 작업만 조회한다. ID를 받지 못했거나 이력이 비어 실행 여부를 판별할 수 없으면 미확정으로 멈춘다. 자동 재전송과 대체 제공자 호출을 금지한다. 결과 파일과 해시를 로컬에 확보한 뒤 QA와 사람 검토를 별도로 진행한다.

## 3. 무엇을 묶어 전달할 것인가

Aseprite CLI는 --sheet로 시트 이미지를, --data로 JSON을 출력한다. --list-tags를 함께 지정하면 JSON의 meta에 태그도 담긴다. [Aseprite 시트 데이터](https://aseprite.org/docs/cli/#data) · [태그 출력](https://aseprite.org/docs/cli/#list-tags)

Godot은 소스 옆의 <asset>.import에 가져오기 설정을 저장하고 내부 변환 리소스는 res://.godot/imported/에 둔다. [Godot 가져오기 과정](https://docs.godotengine.org/en/stable/tutorials/assets_pipeline/import_process.html)

**적용 제안** — 시트 PNG와 프레임 메타데이터를 한 묶음으로 고정한다. 프레임 사각형이 이미지 안에 있는지, 태그 범위와 프레임 순서·시간이 계획과 일치하는지 검사한다. Godot에는 원본과 필요한 가져오기 설정을 전달하고 내부 캐시를 제외한다. 실제 엔진에서의 로드와 재생은 별도 검증 항목으로 남긴다.

## 설계 검증 예시

| 변경 또는 장애 | 기대 동작 |
|---|---|
| Phaser 내보내기 코드만 변경 | 공통 시트와 Godot 결과의 해시가 맞으면 재사용하고 Phaser 결과만 다시 만든다. |
| 시트 PNG는 동일하나 태그 구간이 변경됨 | 메타데이터를 읽는 대상만 다시 처리한다. 기존 승인 기록은 보존하고 변경본의 승인 범위를 다시 확인한다. |
| 생성 접수 직후 연결이 끊기고 이력도 없음 | 기존 예약을 다시 쓰지 않는다. 실행 여부를 확인할 때까지 후속 변환을 차단한다. |
| 캐시 키가 같지만 PNG 일부가 손상됨 | 재사용을 거부한다. 보존된 원본으로 복구 가능한 변환만 다시 수행한다. |