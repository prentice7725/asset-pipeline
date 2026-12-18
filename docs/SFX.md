# Codex에서 SFX 만들기

짧은 UI·레트로 합성 효과음은 [rfxgen 합성 경로](SFX_RFXGEN.md)(오프라인 계약)를 참고하세요.

M3.1 오프라인 receipt·청취 기록 절차는 [SFX 운영 계약](factory/M31_SFX_OFFLINE.md)을
참조하세요. 기술 QA 통과 시에도 승인하지 않습니다. `clip_receipt.json`과
검토 템플릿을 보존하며, `sfx-review`는 명시적 청취 관찰만 기록합니다.
새 factory plan은 생성이나 예산 예약을 수행하지 않습니다.

`audio_stable_audio_3_medium`을 `SFX` 출력 유형의 ACTIVE workflow로 등록했습니다.
현재 설치된 체크포인트와 텍스트 인코더를 사용합니다. 기존 템플릿의 생성 노드는
유지하고 선택적인 Qwen 프롬프트 확장·카테고리 분기를 제외한 직접 입력 경로입니다.
원래 갤러리 템플릿을 그대로 실행하는 것과는 다릅니다.

Codex MCP를 연결한 뒤 앱을 재시작하고 다음처럼 요청하세요.

> game-a 프로젝트에 칼 충돌 효과음을 2초로 만들어줘. 짧은 금속 충돌과 짧은 울림.

Codex는 `asset_build_brief`에 `requested_output_type: SFX`, `project_id: game-a`,
`duration_seconds: 3`을 전달한 뒤 기존 `asset_route`, `asset_generate`,
`asset_inspect_run`을 사용합니다. 새 MCP 도구를 추가하지 않았습니다.

CLI에서도 사용할 수 있습니다.

```powershell
assetpipe create --type sfx --project game-a --asset-id sword_hit --duration 2 --prompt "A single steel sword striking a steel shield, sharp bright clang with a short metallic ring and fast decay, close-miked in a dead room"
```

준비된 Brief 예제는 `examples/sfx_sword_hit.yaml`입니다.
길이는 1–30초를 지정할 수 있으며 생략하면 5초입니다.
현재는 텍스트 기반 SFX만 지원합니다. 이미지·오디오 레퍼런스, 음악 생산 경로,
음성 합성, 자동 청취 승인, 자동 무음 제거·노멀라이즈는 지원하지 않습니다.

## 프롬프트 작성법 (Stable Audio 3 공식 형식)

[공식 프롬프트 가이드](https://github.com/Stability-AI/stable-audio-3/blob/main/docs/guides/prompting.md)와
ComfyUI 템플릿의 SFX 재작성 지시문을 따릅니다. 파이프라인은 Brief 프롬프트를 다음 형식으로 바꿔 보냅니다.

```text
TrackType: SFX, <소리 설명>. Length: <요청 길이> seconds
```

- **소리 설명은 영어 1–2문장**으로, 세 가지를 씁니다: 무엇이 소리를 내는지(재질 포함), 어떻게
  나고 얼마나 지속되는지(어택·감쇠), 어떻게 녹음됐는지(마이크 거리, 방 울림, 처리).
- **부정어를 쓰지 않습니다.** 텍스트 인코더는 "no music, no voice"를 부정으로 읽지 못하고 오히려
  music·voice를 조건에 넣습니다. 증류 체크포인트는 CFG 1로 샘플링하므로 negative prompt도 효과가 없습니다.
  `no`/`without`으로 시작하는 구절은 자동으로 빼고 `clip_receipt.json`의 `prompt_compile.removed_negations`에
  기록합니다. "no reverb" 대신 "dry, close-miked in a dead room"처럼 원하는 소리를 쓰세요.
- **길이를 소리에 맞춥니다.** 모델은 요청 길이를 채우려 하고, 소리가 일찍 끝나면 뒤가 무음입니다.
  템플릿 기준: 충격·클릭 1–3초, 발소리·이동·전환 3–6초, 환경음 6–15초.
- 문서(GDD)에서 온 identity 특징·시각 특징은 모델에 보내지 않고 `prompt_compile.not_sent_brief_text`에
  남깁니다. 기획 의도는 소리 묘사로 옮겨 프롬프트에 쓰세요.

샘플링은 템플릿과 같습니다(증류 Medium, 8 steps, CFG 1, lcm/simple). 별도 negative 입력이 있으면
라우팅을 차단합니다. 프롬프트 준수 여부는 생성 후 반드시 직접 들어보고 판단해야 합니다.

같은 저장소의 다른 Stable Audio 3 체크포인트(설치되어 있지 않음): `stable_audio_3_small_sfx`(효과음 전용,
2.27 GB), `stable_audio_3_medium_base`(50 steps, CFG 7, negative prompt 유효, 9.2 GB).

## 저장 결과와 검증

MCP 결과는 `output_root/프로젝트ID/runs/애셋ID/실행ID/`에 저장합니다.

- `010_generation/`: 원본 FLAC, 실제 주입한 workflow, 프롬프트·seed·생성 파라미터
- `020_audio/`: 16-bit PCM WAV와 `audio_qa.json`
- `run_manifest.json`: workflow 모델·해시, 실행 상태와 결과 파일 목록

기본 검증은 디코딩, 길이, 무음 여부를 확인하고 채널·샘플레이트·피크·RMS·클리핑 비율을 기록합니다.
실패하면 실행을 FAILED로 남기고 승인하지 않습니다. 통과해도
`AUDIO_CANDIDATE_READY_REVIEW_REQUIRED`이며 `game_ready`는 false입니다.
음색·의도·잡음·클리핑·실제 게임에서의 적합성은 청취 검토가 필요합니다.
ComfyUI와 FFmpeg가 준비돼 있어야 합니다.

기반 템플릿: `audio_stable_audio_3_medium` (Comfy-Org/workflow_templates).
모델 참고: [Stable Audio 3 공식 저장소](https://github.com/Stability-AI/stable-audio-3).
