# Output classes

| Class | Contract |
| --- | --- |
| PIXEL_STATIC | Candidate generation, safe refinement, Pixel Gate, Resolution Gate, Aseprite review/export. |
| PIXEL_ANIMATION | Approved static master + existing reviewed motion → verified direct pixelization → Pixel Gate → Aseprite sheet. |
| NONPIXEL_IMAGE | Registered provider generation (ComfyUI workflow, or explicitly requested Codex/Grok CLI) → shared basic image QA → visual-review candidate. |
| NONPIXEL_ANIMATION | SUPPORTED_EXPERIMENTAL contract only; execution blocked in v0.1. |

The MCP builder accepts an output type or uses a prepared brief's type. If neither
is supplied it returns BLOCKED instead of guessing. Derive the type from the user's
stated intent when clear; ask if choosing it would change the requested asset.
# SFX 출력 확장

`SFX`는 텍스트 기반 게임 효과음 후보를 생성한다.
`audio.duration_seconds`는 1–30초이며 생략하면 5초다.
`asset_build_brief`에서도 `duration_seconds`를 전달할 수 있다.
등록된 ACTIVE workflow는 `audio_stable_audio_3_medium`이다.
프롬프트는 영어 1–2문장으로 음원(재질), 동작(어택·감쇠), 녹음(마이크 거리·공간)을 쓴다. "no music,
no voice" 같은 부정어는 오히려 그 소리를 부르므로 쓰지 않는다(파이프라인이 빼고 기록한다). 파이프라인이
`TrackType: SFX`와 `Length: N seconds`를 붙인다. 길이는 소리에 맞춘다: 충격·클릭 1–3초, 이동 3–6초, 환경음 6–15초.
기본 오디오 QA를 통과해도 청취 검토가 필수이며 자동 승인하지 않는다.
원본 FLAC과 PCM WAV를 프로젝트별 실행 폴더에 보존한다.

# SFX 합성 경로 (rfxgen)

`sfx_rfxgen`은 사람이 만든 rfxgen `.rfx`를 WAV로 렌더링하는 EXPERIMENTAL·explicit_only 경로다.
prepared brief에 `synth: {engine: rfxgen, params_path, params_sha256}`와 `workflow_id: sfx_rfxgen`을
명시해야 하며, 프롬프트만으로는 선택되지 않는다. 길이는 `.rfx`가 정하므로 `duration_seconds`와
함께 쓰지 않는다. 실제 rfxgen 실행은 아직 검증하지 않았다. 청취 검토는 텍스트 SFX와 같다.

# BGM 출력 확장

`BGM`은 게임 배경음악 후보다. `bgm.duration_seconds`는 10–300초(기본 60),
기본은 연주곡(`instrumental: true`, 빈 `lyrics`)이고 루프(`loop: true`)다.
workflow는 `audio_ace_music_flash_bgm`(ACE Music V1 Flash, 연주곡에 권장)과 `audio_yue2_bgm`(YuE2)이며
둘 다 EXPERIMENTAL이라 `workflow_id`와 experimental 허용을 명시해야 한다.
프롬프트에는 들리는 것(장르, 선율 악기, 반주, 분위기, 템포)을 영어로 쓴다. YuE2 연주곡은 악보를 계획한 뒤
Vocal 선율을 악기 성부로 옮겨 렌더한다. 보컬 유무·분위기·루프 이음매는 청취 검토 항목이며 자동 승인하지 않는다.
