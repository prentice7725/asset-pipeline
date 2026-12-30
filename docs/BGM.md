# Codex/CLI에서 BGM 만들기

`BGM` 출력 유형은 로컬 ComfyUI의 음악 모델로 게임 배경음악 후보를 만듭니다. 두 workflow가 있고 둘 다
`EXPERIMENTAL`이라 자동 라우팅되지 않으며 workflow id와 experimental 허용을 명시해야 합니다.

| workflow | 모델 | 연주곡 처리 | 상태 |
| --- | --- | --- | --- |
| `audio_ace_music_flash_bgm` | ACE Music V1 Flash (2B, 48 kHz 스테레오, 최대 600초) | 빈 가사 → 모델이 `[Instrumental]`로 계획 | 연주곡 BGM에 권장 |
| `audio_yue2_bgm` | YuE2 3B (노래 모델) | 악보 계획 → Vocal 선율을 악기 성부로 옮겨 렌더 | 보컬 혼입 대응 후 청취 확인 필요 |

```powershell
assetpipe create --type bgm --project game-a --asset-id forest_loop --duration 60 --mood calm --tempo-bpm 90 --workflow audio_ace_music_flash_bgm --allow-experimental --prompt "Gentle fantasy forest exploration theme, harp lead melody, flute, soft strings, warm pads"
```

MCP에서는 기존 `asset_build_brief`에 `requested_output_type: BGM`, `duration_seconds`,
`workflow_id`를 전달하고, 다른 BGM 설정은 prepared brief의 `bgm` 객체로 넘깁니다.

## Brief `bgm` 설정

| 필드 | 기본값 | 설명 |
| --- | --- | --- |
| `duration_seconds` | 60 | 10–300초. 모델의 최대 길이로 전달. 모델이 더 일찍 끝낼 수 있으며 QA가 길이를 검사 |
| `instrumental` | true | 기본은 연주곡. `lyrics`가 있으면 false여야 하며 CLI `--lyrics`는 자동으로 false |
| `lyrics` | `""` | 보컬 곡에서만. `[Verse]`, `[Chorus]` 태그를 각 줄에 두고 그 아래 부를 가사만 씀 |
| `tempo_bpm` | 없음 | 40–240, 텍스트에 추가 |
| `mood` | 없음 | 텍스트에 추가 |
| `loop` | true | 게임 루프 BGM. CLI `--no-loop`은 일회성 큐 |

프롬프트에는 **듣는 사람에게 들리는 것**을 씁니다: 장르, 멜로디를 맡는 악기(먼저), 받쳐 주는 악기,
분위기, 템포, 믹스 느낌. 문서(GDD)에서 온 identity·시각 특징과 실루엣은 음악 모델에 보내지 않고
receipt의 `sent_text.not_sent_brief_text`에 남깁니다. 실제로 보낸 텍스트와 가사는 `sent_text`에 있습니다.
negative prompt는 지원하지 않으며 지정 시 라우팅이 차단됩니다.

## ACE Music V1 Flash (`audio_ace_music_flash_bgm`)

[공식 프롬프트 가이드](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/main/docs/PROMPTING.md)와
ComfyUI 0.49 템플릿 `audio_ace_music_flash`를 따릅니다. 그래프는 템플릿과 같습니다:
Generate ABC가 악보와 계획(BPM·조·박자·언어)을 쓰고, Generate Music이 그 계획과 악보로 음악 토큰을
만든 뒤 `KSampler(15 steps, CFG 1, ab3, simple)`로 렌더합니다. 출력만 MP3 대신 FLAC입니다.

- 캡션: `<설명>. <BPM>. <분위기>. Instrumental track with no vocals; the lead instrument carries the melody.`
  루프면 `Steady energy from start to end ...` 문장을 덧붙입니다.
- 가사: 연주곡이면 빈 문자열을 보냅니다. 공식 계약상 빈 가사(또는 태그만 있는 가사)는 `[Instrumental]`이
  되어 노래하는 단어가 없습니다. 캡션과 가사는 합쳐서 4,096자까지입니다.
- 보컬 곡에서 가사가 영어가 아니면 캡션에 언어를 쓰세요.
- 체크포인트: `ace_music_v1_flash_int8_convrot.safetensors`(6.92 GB, `models/checkpoints`).
- 라이선스: ACE Music v1 Flash Community License. 상업 사용 가능, 연매출 50만 달러 초과 시 30일 안에
  서면 통지가 필요하고, 다른 사람에게 음악 생성 서비스로 제공하려면 별도 라이선스가 필요합니다.

## YuE2 (`audio_yue2_bgm`)

YuE2는 노래 모델입니다. 스타일에 "instrumental, no vocals"를 쓰고 가사를 비워도 악보 계획기가 Vocal
성부에 선율을 쓰고, 렌더러는 그 선율을 부르거나 흥얼거립니다. 예전 workflow는 악보 계획을 끄고 빈 가사로
렌더해서 보컬이 섞였습니다. 지금은 [YuE2 저자들의 연주곡 방법](https://github.com/multimodal-art-projection/YuE/blob/main/skills/yue2-music/instrumental/SKILL.md)을
따릅니다(구현은 `assetpipe.audio.yue2_score`).

1. **악보 계획** `audio_yue2_bgm_plan`: `YuE2GenerateABC`(템플릿 값)가 Vocal·Ins 두 성부 ABC 악보를 씁니다.
   연주곡은 가사 대신 섹션 태그만 보냅니다(`[Verse]`/`[Chorus]` 교대, 일회성 큐는 `[Intro]`…`[Outro]`).
2. **Vocal → Ins 전환**: Vocal의 모든 음(음높이·시작·길이)을 Ins로 옮기고, 겹치는 Ins 음은 선율에 자리를
   내줍니다. Vocal에는 쉼표와 코드만 남습니다. 다시 파싱해 음·코드·박자·조·템포가 보존됐는지 확인하고,
   지원하지 않는 표기나 검사 실패면 렌더하지 않고 멈춥니다.
3. **구간 선택**: 계획기는 길이를 스스로 정합니다(태그 4개로 104초가 나온 경우가 있음). 요청 길이를 덮는
   마디만 고르고, 루프면 `% intro` 다음 섹션부터 시작합니다. 계획이 요청보다 짧으면 렌더하지 않습니다.
4. **렌더** `audio_yue2_bgm`: 고친 악보를 `abc`에 넣어 `YuE2GenerateMusic`(full, cfg_scale 1.0) →
   `KSampler(32 steps, dpm_2, sgm_uniform)` → FLAC.

`005_score/`에 원래 계획(`score_plan.abc`), 렌더한 악보(`score_render.abc`), 전환·구간 기록
(`score_transfer.json`), 계획 실행 기록을 해시와 함께 남깁니다. 두 ComfyUI 프롬프트는 한 번의 시도이며
재시도·fallback은 없습니다. 악보 검사는 무보컬을 보장하지 않으므로 청취로 확인해야 합니다.

## 저장 결과와 QA

SFX와 같은 구조로 `010_generation/`(원본 FLAC·workflow·파라미터), `020_audio/`(16-bit PCM WAV,
`audio_qa.json`, `bgm_receipt.json`)에 저장합니다.

기술 QA(실패 시 FAILED, 청취 검토 차단. 루프 이음매만은 경고로 남기고 후보를 유지):

- 디코딩, 무음, 요청 길이 대비 ±max(1초, 10%)
- 피크·RMS·클리핑 비율 기록, 클리핑 샘플 1% 초과 시 실패
- FFmpeg EBU R128 통합 라우드니스·LRA·true peak 기록(−30~−8 LUFS 밖이면 경고만, 노멀라이즈 없음)
- `loop: true`: 파일 전체 루프 지점(`loop_start_sample=0`, `loop_end_sample=길이`)을 receipt에 기록하고
  끝→처음 이음매의 샘플 점프(클릭), 앞뒤 0.25초 레벨 차이(6 dB), 인트로/페이드 무음 간격(본문 대비 24 dB)을 검사.
  걸리면 검사 결과는 `NEEDS_REVIEW`이고 이유는 `warnings`에 남습니다

생성할 때 자동으로 자르지 않으며 보컬 판별도 하지 않습니다. 통과해도 `AUDIO_CANDIDATE_READY_REVIEW_REQUIRED`,
`game_ready: false`입니다.

## 반복 구간 자르기

생성된 곡은 대부분 조용히 시작하고 끝나서 그대로는 이어지지 않습니다. 다시 생성하지 말고 끝난 run에서 반복 구간을 자르세요.

```powershell
assetpipe --root C:/workspace/asset-pipeline bgm-loop --run workspace/game-a/runs/forest_loop/<run_id>
```

곡 안에서 같은 선율이 다시 나오는 두 지점을 찾아 그 사이를 자르고, 끝 0.08초를 시작 직전 소리와 겹칩니다. 곡 길이의 절반 이상,
최소 10초를 남깁니다. 원본 run은 바뀌지 않고 새 run에 다음이 남습니다.

| 파일 | 내용 |
| --- | --- |
| `020_audio/<asset_id>_loop.wav` | 처음부터 끝까지 반복 재생할 파일 |
| `020_audio/seam_preview.wav` | 끝 6초와 처음 6초를 이은 것. 이음매를 바로 들어 볼 수 있음 |
| `020_audio/bgm_receipt.json` | 원본 해시, 자른 위치(`cut`), 두 지점의 비슷한 정도(`similarity`) |

예전에 이음매 때문에 `FAILED`로 남은 run에도 쓸 수 있습니다. MCP에서는 `asset_reprocess`에 그 `run_id`를 넘깁니다.
검사 통과는 자연스럽게 들린다는 뜻이 아닙니다. 직접 들어 보세요.

## 청취 검토

`listening_review_template.json`의 항목: 의도한 분위기, 원치 않는 보컬 없음, 잡음 없음, 들리는 클리핑 없음,
루프 이음매가 들리지 않음(루프일 때만), 게임 맥락 적합성. 직접 들은 뒤 true/false와 PASS/HOLD/REJECT를 기록합니다.

```powershell
assetpipe --root C:/workspace/asset-pipeline bgm-review --run workspace/game-a/runs/forest_loop/<run_id> --review workspace/bgm_observations.json --listened
```

기록은 덮어쓸 수 없고 PASS여도 `game_ready: false`입니다. Factory 라인(`factory plan`)은 아직 BGM을 지원하지 않습니다.
