# Asset Pipeline

한국어 | [日本語](README.ja.md)

게임에 쓸 그림, 픽셀 아트, 동작 시트, 효과음, 배경음악, 3D 모델의 **후보**를 만드는 Python 명령줄 도구입니다.
ComfyUI 같은 생성 도구를 부르고, 결과를 자동으로 검사한 뒤, 입력과 출력의 SHA-256을 실행 기록에 남깁니다.
명령을 직접 치거나, Codex·Claude Code에 말로 요청해서 씁니다.

> **채택은 사람이 합니다.** 끝난 결과는 모두 후보이고, 자동 검사 결과는 함께 보여 줄 뿐 후보를 숨기지 않습니다.
> 쓸 파일은 `assetpipe adopt <파일> --reason "이유"`로 채택하고, 쓰지 않을 파일은 `assetpipe reject`로 거절합니다.

## 무엇을 만들 수 있나

| 만드는 것 | 쓰는 도구 | 상태 | 안내 |
| --- | --- | --- | --- |
| 일반 그림(캐릭터, 소품, 배경) | ComfyUI의 Anima·Krea2 | 사용 가능 | [이미지 생성](docs/USAGE.md#이미지와-효과음-생성) |
| 〃 | Codex CLI, Grok CLI, Nano Banana 3(Gemini API, **유료**) | 실험적 | [이미지 provider](docs/USAGE.md#nonpixel-이미지-provider-comfyui--codex-cli--grok-cli) |
| 기준 그림과 같은 화풍의 그림 | Krea2 Style Reference | 실험적 | [화풍 맞추기](docs/factory/STYLE_REFERENCE.md) |
| 같은 인물의 표정·포즈 바꾸기 | Codex CLI, Grok CLI | 실험적 | [동일 인물 변형](docs/factory/IDENTITY_VARIANT.md) |
| 참조 그림 여러 장으로 편집하기 | MOSS-Image | 실험적. 편집 LoRA의 라이선스가 확인되지 않아 실제 제작에는 쓰지 않음 | [다중 참조 편집](docs/factory/MULTI_REFERENCE_EDIT.md) |
| 64px 픽셀 캐릭터·소품 | Krea2 Pixel64 | 이름을 지정하면 사용 가능 | [64px 제작](docs/factory/PIXEL64_PRODUCTION.md) |
| 64px 픽셀 걷기·대기·공격 | MiniMax H3 영상 | 실험적 | [64px 애니메이션](docs/USAGE.md#64px-픽셀-애니메이션-walkidleattack) |
| 일반 그림 캐릭터의 대기·걷기·달리기·공격·피격·쓰러짐(기본 192px 셀) | MiniMax H3 영상 | 실험적 | [동작 시트](docs/NONPIXEL_ANIMATION.md) |
| 효과음 | Stable Audio 3 | 사용 가능 | [SFX](docs/SFX.md) |
| UI·레트로 합성 효과음 | rfxgen(직접 만든 `.rfx` 필요) | 실험적 | [rfxgen](docs/SFX_RFXGEN.md) |
| 배경음악 | ACE Music V1 Flash, YuE2 | 실험적 | [BGM](docs/BGM.md) |
| 여러 방향 그림으로 만드는 3D 모델(GLB) | Pixal3D, Blender | 실험적 | [MODEL_3D](docs/MODEL_3D.md) |

이미 있는 결과를 새로 생성하지 않고 손볼 수도 있습니다. 원본은 바뀌지 않고 새 실행 기록이 남습니다.

| 하는 일 | 명령 | 안내 |
| --- | --- | --- |
| 배경을 지우고 정해진 크기로 맞추기. 다른 도구로 만든 그림도 됨 | `reprocess` | [규격으로 내보내기](docs/USAGE.md#크기투명용량-규격으로-내보내기) |
| 64px 픽셀 그림의 일부 고치기 | `pixel-agent-edit` | [편집 절차](docs/factory/PIXEL64_AGENT_EDIT.md) |
| 배경음악에서 끊기지 않고 반복되는 구간 자르기 | `bgm-loop` | [반복 구간 자르기](docs/BGM.md#반복-구간-자르기) |
| 사람 모양 3D 모델에 뼈대 붙이기(실험적, 동작은 없음) | `model-3d-rig` | [뼈대 붙이기](docs/MODEL_3D.md#뼈대-붙이기-실험용) |

‘실험적’인 기능은 자동으로 선택되지 않습니다. `create`로 만들 때는 `--workflow <이름>`과 `--allow-experimental`을 함께 줘야 합니다.
32px 픽셀 그림은 만들지 않습니다.

## 샘플

아래는 이 도구로 만든 뒤 **사람이 확인하고 승인하거나 수용한 결과만** 모은 것입니다. 골라낸 좋은 결과이며, 생성하면 매번 이렇게 나온다는 뜻은 아닙니다.
원본 파일과 해시는 [samples.json](docs/samples/samples.json)에 기록돼 있습니다.

**일반 그림: 화풍 메뉴** (STYLE MENU 24종 중 8종. 사용자가 고른 화풍 대표 이미지이며, 애셋 승인은 아님)

<p>
<img src="docs/samples/style101.jpg" width="120" alt="STYLE-101 90년대 야경 셀 애니">
<img src="docs/samples/style104.jpg" width="120" alt="STYLE-104 모던 플랫 만화">
<img src="docs/samples/style106.jpg" width="120" alt="STYLE-106 러버호스 카툰">
<img src="docs/samples/style110.jpg" width="120" alt="STYLE-110 과슈 동화책">
<img src="docs/samples/style113.jpg" width="120" alt="STYLE-113 빈티지 판화">
<img src="docs/samples/style119.jpg" width="120" alt="STYLE-119 네온 사이버펑크">
<img src="docs/samples/style123.jpg" width="120" alt="STYLE-123 점토 장난감">
<img src="docs/samples/style124.jpg" width="120" alt="STYLE-124 복셀 디오라마">
</p>

전체 24종은 [STYLE MENU v1](docs/style_menu/v1/STYLE_MENU_v1.md)에 있습니다.

**64px 픽셀 캐릭터·소품** (Krea2 Pixel64, Aseprite 확인 후 승인, 4배 확대)

<p>
<img src="docs/samples/pixel64_knight.png" width="128" alt="기사">
<img src="docs/samples/pixel64_sword_knight.png" width="128" alt="칼을 든 기사">
<img src="docs/samples/pixel64_cleric.png" width="128" alt="성직자">
<img src="docs/samples/pixel64_archer.png" width="128" alt="궁수">
<img src="docs/samples/pixel64_sd_cleric.png" width="128" alt="SD 성직자">
<img src="docs/samples/pixel64_coin.png" width="96" alt="동전">
<img src="docs/samples/pixel64_key.png" width="96" alt="열쇠">
</p>

**64px 픽셀 애니메이션** (승인된 캐릭터 1장 → 동작 영상 → 프레임 선택 → 64px 변환, Aseprite 확인 후 승인)

| 기사 걷기 | 성직자 걷기 | SD 성직자 걷기 | 기사 공격 |
| :---: | :---: | :---: | :---: |
| <img src="docs/samples/pixel64_knight_walk.gif" width="160" alt="기사 걷기"> | <img src="docs/samples/pixel64_cleric_walk.gif" width="160" alt="성직자 걷기"> | <img src="docs/samples/pixel64_sd_cleric_walk.gif" width="160" alt="SD 성직자 걷기"> | <img src="docs/samples/pixel64_sword_knight_attack.gif" width="160" alt="기사 공격"> |

공격은 게임에서는 한 번만 재생됩니다. GIF에서는 잠깐 멈췄다가 다시 반복됩니다.

**동일 인물 변형** (사람이 고른 베이스 1장 → 참조 편집 1회. 사용자가 같은 인물로 수용함, 최종 미술 승인은 아님)

| 베이스 | 표정 (Grok) | 표정 (Codex) | 포즈 (Codex) |
| :---: | :---: | :---: | :---: |
| <img src="docs/samples/variant_base.png" width="150" alt="베이스"> | <img src="docs/samples/variant_expression_grok.png" width="150" alt="표정 변형 Grok"> | <img src="docs/samples/variant_expression_codex.png" width="150" alt="표정 변형 Codex"> | <img src="docs/samples/variant_pose_codex.png" width="150" alt="포즈 변형 Codex"> |

**아직 샘플이 없는 것:** 일반 그림 캐릭터의 동작 시트, 3D 모델, 효과음, 배경음악.

## 설치

필요한 것:

- Windows (다른 운영체제는 아직 확인하지 않았습니다)
- Python 3.13 권장(3.11 이상이면 설치 가능)
- ComfyUI: 로컬에서 그림·영상·소리·3D를 생성할 때 필요합니다. 기본 주소는 `http://127.0.0.1:8188`입니다.
- FFmpeg: 영상과 소리를 다룰 때 필요합니다. `PATH`에서 실행되어야 합니다.
- Aseprite: 픽셀 그림을 확인하고 내보낼 때 필요합니다.
- Blender 5.x: 3D 모델을 만들 때 필요합니다.

모델 파일과 외부 프로그램은 저장소에 없고 자동으로 내려받지도 않습니다. 기능마다 필요한 모델은 위 표의 안내 문서에 있습니다.

PowerShell에서:

```powershell
git clone https://github.com/prentice7725/asset-pipeline.git
cd asset-pipeline
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,mcp]"
assetpipe providers
```

`assetpipe providers`는 어떤 생성 도구를 지금 쓸 수 있는지 알려 줍니다. 유료 요청은 보내지 않습니다.
가상환경을 켜지 않았다면 `.venv\Scripts\assetpipe.exe`를 직접 실행하면 됩니다.

ComfyUI 주소와 제한 시간은 [config/pipeline.yaml](config/pipeline.yaml)에서 바꿉니다.
Aseprite와 Blender의 위치는 같은 파일이나 환경변수 `ASEPRITE_PATH`, `ASSETPIPE_BLENDER`로 지정합니다.

## 처음 써 보기

그림 후보 하나:

```powershell
assetpipe create --type nonpixel-image --project game-a --asset-id scout --workflow anima_base --preset smoke --seed 101 --prompt "fantasy scout, short brown hair, blue cloak, light armor, dagger"
```

마음에 드는 그림을 프로젝트의 기준 그림으로 등록하면, 그 뒤로 글만 보낸 일반 그림 요청은 같은 화풍으로 나옵니다.

```powershell
assetpipe style-reference set <고른 그림.png> --project game-a
```

효과음 후보 하나(2초):

```powershell
assetpipe create --type sfx --project game-a --asset-id sword_hit --duration 2 --prompt "A single steel sword striking a steel shield, sharp bright clang with a short metallic ring and fast decay, close-miked in a dead room"
```

결과는 `workspace/<프로젝트>/runs/<애셋>/<실행ID>/`에 저장됩니다. 명령이 끝나면 `run_manifest.json` 경로를 알려 주는데,
여기에 사용한 모델, 프롬프트, seed, 검사 결과가 기록됩니다. 그림은 직접 보고, 소리는 직접 들어 본 뒤 쓸지 정하세요.

```powershell
assetpipe adopt <파일> --reason "칼날 모양이 기획과 맞음"
assetpipe adoptions
```

## 작동 방식

```text
요청(Brief) → 어떤 workflow로 만들지 고르기 → 생성 → 자동 검사(보고만) → 사람이 채택 또는 거절
```

- **Brief**: 무엇을 만들지 적은 요청서입니다. 프로젝트 문서에 근거가 있는 내용만 정본으로 다룹니다.
- **workflow**: 생성 방법 하나(모델과 설정의 묶음)입니다. 전체 목록은 [workflow registry](config/workflow_registry.yaml)에 있습니다.

| workflow 상태 | 뜻 |
| --- | --- |
| `ACTIVE` | 자동으로 골라 쓸 수 있음 |
| `VALIDATED` | 이름을 지정하면 쓸 수 있음 |
| `EXPERIMENTAL` | 이름 지정과 `--allow-experimental`이 함께 있어야 쓸 수 있음 |
| `REJECTED` | 쓸 수 없음 |

- 실패해도 **자동으로 다시 시도하거나 다른 도구로 바꾸지 않습니다.** 다시 할지는 사람이 정합니다.
- 생성 결과는 git에 올리지 않습니다(`workspace/` 폴더는 무시됨).

## Codex·Claude Code에서 쓰기

Codex와 Claude Code는 같은 MCP 서버를 씁니다.

1. 설정 파일을 만듭니다(이미 있으면 건너뜁니다).

   ```powershell
   Copy-Item config\mcp_adapter.example.yaml config\mcp_adapter.local.yaml
   ```

2. `source_roots`에 작업할 게임 프로젝트 폴더를 적습니다.

   ```yaml
   core_root: ..
   source_roots:
     - C:/workspace/game-a
   output_root: ../workspace/plugin_runs
   ```

3. 서버를 등록합니다. 저장소가 `C:\workspace\asset-pipeline`에 있을 때:

   ```powershell
   claude mcp add asset-pipeline --scope user -- "C:\workspace\asset-pipeline\.venv\Scripts\assetpipe-mcp.exe" --config "C:\workspace\asset-pipeline\config\mcp_adapter.local.yaml"
   ```

   ```powershell
   codex mcp add asset-pipeline -- "C:\workspace\asset-pipeline\.venv\Scripts\assetpipe-mcp.exe" --config "C:\workspace\asset-pipeline\config\mcp_adapter.local.yaml"
   ```

4. Claude Code나 Codex를 다시 시작하고 이렇게 요청합니다.

   > asset_capabilities로 준비 상태를 확인해줘.
   >
   > game-a 프로젝트에 칼 충돌 효과음을 2초로 만들어줘. 음악과 목소리는 없이.

| MCP 도구 | 하는 일 |
| --- | --- |
| `asset_capabilities` | 지금 쓸 수 있는 생성 도구와 workflow 확인 |
| `asset_build_brief` | 요청을 Brief로 정리 |
| `asset_route` | Brief에 맞는 workflow 고르기(생성 안 함) |
| `asset_generate` | 후보 생성 |
| `asset_reprocess` | 이미 있는 결과 손보기: 배경 제거, 배경음악 반복 구간 자르기, 3D 모델에 뼈대 붙이기 |
| `asset_inspect_run` | 실행 결과와 남은 검토 단계 확인 |

스킬까지 함께 설치하는 플러그인과 상세 설정은 [로컬 설치 안내](docs/plugin/LOCAL_SETUP.md)에,
도구별 입력과 출력은 [도구 계약](docs/plugin/MCP_TOOL_CONTRACT.md)에 있습니다.

### 서버 갱신하기

서버는 켜질 때의 코드를 계속 씁니다. 코드를 바꿨다면 열려 있는 Claude Code·Codex 세션을 다시 시작하세요.

main의 특정 커밋을 고정 사본으로 배포해 쓰는 PC에서는 먼저 다음 명령으로 사본을 갱신합니다.
이 스크립트는 `workspace/` 안에 있어 저장소를 새로 받은 PC에는 없습니다.

```powershell
.venv\Scripts\python workspace\mcp_runtime\redeploy.py              # origin/main으로 갱신
.venv\Scripts\python workspace\mcp_runtime\redeploy.py --status     # 지금 버전과 이전 버전
.venv\Scripts\python workspace\mcp_runtime\redeploy.py --rollback   # 이전 버전으로 되돌리기
```

## 더 찾아보기

| 알고 싶은 것 | 볼 곳 |
| --- | --- |
| 모든 명령과 옵션 | [상세 사용 안내](docs/USAGE.md) |
| 결과가 저장되는 위치를 프로젝트별로 나누기 | [프로젝트별 저장](docs/USAGE.md#프로젝트별-저장) |
| Brief 쓰기, 프롬프트 미리 보기 | [Asset Brief와 공통 프롬프트](docs/USAGE.md#asset-brief와-공통-프롬프트), [PromptSpec 안내](docs/PROMPT_SPEC.md) |
| 결과 채택·거절하기 | [채택과 거절](docs/USAGE.md#채택과-거절) |
| 화풍 고르기 | [STYLE MENU v1](docs/style_menu/v1/STYLE_MENU_v1.md) |
| 경로별 설계 문서 | [Factory 문서 색인](docs/factory/README.md) |
| 바뀐 내용 | [CHANGELOG](CHANGELOG.md) |

## 개발

```powershell
python -m pytest
```

테스트는 CPU 코어 수만큼 병렬로 돕니다. 디버거를 붙일 때는 `python -m pytest -n 0`으로 끕니다.
단위 테스트에는 ComfyUI가 필요 없습니다. Aseprite가 없으면 Aseprite 테스트는 건너뜁니다.
기여 규칙은 [AGENTS.md](AGENTS.md)에 있고, 코드 구조와 실행 기록 형식은 [상세 사용 안내](docs/USAGE.md#실행-기록과-개발)에 있습니다.
