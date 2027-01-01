# Asset Pipeline

[한국어](README.md) | 日本語

ゲーム用の画像、ピクセルアート、モーションシート、効果音、BGM、3Dモデルの**候補**を作るPythonのコマンドラインツールです。
ComfyUIなどの生成ツールを呼び出し、結果を自動で検査して、入力と出力のSHA-256を実行記録に残します。
コマンドを直接実行するか、Codex・Claude Codeに言葉で依頼して使います。リンク先のドキュメントは韓国語です。

> **採用を決めるのは人です。** 完了した結果はすべて候補です。自動検査の結果は一緒に表示するだけで、候補を隠しません。
> 使うファイルは`assetpipe adopt <ファイル> --reason "理由"`で採用し、使わないファイルは`assetpipe reject`で却下します。

## 作れるもの

| 作るもの | 使うツール | 状態 | 案内 |
| --- | --- | --- | --- |
| 一般的な画像（キャラクター、小物、背景） | ComfyUIのAnima・Krea2 | 利用可能 | [画像の生成](docs/USAGE.md#이미지와-효과음-생성) |
| 〃 | Codex CLI、Grok CLI、Nano Banana 3（Gemini API、**有料**） | 実験的 | [画像provider](docs/USAGE.md#nonpixel-이미지-provider-comfyui--codex-cli--grok-cli) |
| 基準画像と同じ画風の画像 | Krea2 Style Reference | 実験的 | [画風を合わせる](docs/factory/STYLE_REFERENCE.md) |
| 同じ人物の表情・ポーズの変更 | Codex CLI、Grok CLI | 実験的 | [同一人物のバリエーション](docs/factory/IDENTITY_VARIANT.md) |
| 複数の参照画像を使った編集 | MOSS-Image | 実験的。編集LoRAのライセンスが未確認のため、実際の制作には使わない | [複数参照の編集](docs/factory/MULTI_REFERENCE_EDIT.md) |
| 64pxのピクセルキャラクター・小物 | Krea2 Pixel64 | 名前を指定すれば利用可能 | [64pxの制作](docs/factory/PIXEL64_PRODUCTION.md) |
| 64pxピクセルの歩き・待機・攻撃 | MiniMax H3の動画 | 実験的 | [64pxアニメーション](docs/USAGE.md#64px-픽셀-애니메이션-walkidleattack) |
| 一般的な画像のキャラクターの待機・歩き・走り・攻撃・被弾・ダウン（既定は192pxセル） | MiniMax H3の動画 | 実験的 | [モーションシート](docs/NONPIXEL_ANIMATION.md) |
| 効果音 | Stable Audio 3 | 利用可能 | [SFX](docs/SFX.md) |
| UI・レトロ風の合成効果音 | rfxgen（自作の`.rfx`が必要） | 実験的 | [rfxgen](docs/SFX_RFXGEN.md) |
| BGM | ACE Music V1 Flash、YuE2 | 実験的 | [BGM](docs/BGM.md) |
| 複数方向の画像から作る3Dモデル（GLB） | Pixal3D、Blender | 実験的 | [MODEL_3D](docs/MODEL_3D.md) |

既存の結果を、新しく生成せずに加工することもできます。元のファイルは変わらず、新しい実行記録が残ります。

| すること | コマンド | 案内 |
| --- | --- | --- |
| 背景を消して決まったサイズに合わせる。ほかのツールで作った画像も可 | `reprocess` | [規格に合わせた書き出し](docs/USAGE.md#크기투명용량-규격으로-내보내기) |
| 64pxピクセル画像の一部を直す | `pixel-agent-edit` | [編集の手順](docs/factory/PIXEL64_AGENT_EDIT.md) |
| BGMから途切れずに繰り返せる区間を切り出す | `bgm-loop` | [ループ区間の切り出し](docs/BGM.md#반복-구간-자르기) |
| 人型の3Dモデルに骨格を付ける（実験的、モーションは含まない） | `model-3d-rig` | [骨格の追加](docs/MODEL_3D.md#뼈대-붙이기-실험용) |

「実験的」な機能は自動では選ばれません。`create`で作るときは`--workflow <名前>`と`--allow-experimental`の両方が必要です。
32pxのピクセル画像は作りません。
生成結果のサンプルは[韓国語版README](README.md#샘플)にあります。

## インストール

必要なもの：

- Windows（ほかのOSはまだ確認していません）
- Python 3.13を推奨（3.11以上ならインストール可能）
- ComfyUI：ローカルで画像・動画・音・3Dを生成するときに必要です。既定のアドレスは`http://127.0.0.1:8188`です。
- FFmpeg：動画と音を扱うときに必要です。`PATH`から実行できるようにしてください。
- Aseprite：ピクセル画像の確認と書き出しに必要です。
- Blender 5.x：3Dモデルを作るときに必要です。

モデルファイルと外部プログラムはリポジトリに含まれず、自動ダウンロードもしません。機能ごとに必要なモデルは、上の表の案内にあります。

PowerShellで：

```powershell
git clone https://github.com/prentice7725/asset-pipeline.git
cd asset-pipeline
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,mcp]"
assetpipe providers
```

`assetpipe providers`は、いま使える生成ツールを表示します。有料のリクエストは送りません。
仮想環境を有効にしていない場合は、`.venv\Scripts\assetpipe.exe`を直接実行してください。

ComfyUIのアドレスとタイムアウトは[config/pipeline.yaml](config/pipeline.yaml)で変更します。
AsepriteとBlenderの場所は、同じファイルか環境変数`ASEPRITE_PATH`、`ASSETPIPE_BLENDER`で指定します。

## 使ってみる

画像の候補を1つ：

```powershell
assetpipe create --type nonpixel-image --project game-a --asset-id scout --workflow anima_base --preset smoke --seed 101 --prompt "fantasy scout, short brown hair, blue cloak, light armor, dagger"
```

気に入った画像をプロジェクトの基準画像に登録すると、それ以降、文章だけで依頼した一般的な画像は同じ画風になります。

```powershell
assetpipe style-reference set <選んだ画像.png> --project game-a
```

効果音の候補を1つ（2秒）：

```powershell
assetpipe create --type sfx --project game-a --asset-id sword_hit --duration 2 --prompt "A single steel sword striking a steel shield, sharp bright clang with a short metallic ring and fast decay, close-miked in a dead room"
```

結果は`workspace/<プロジェクト>/runs/<アセット>/<実行ID>/`に保存されます。コマンドが終わると`run_manifest.json`のパスを表示します。
このファイルには、使ったモデル、プロンプト、seed、検査結果が入っています。画像は自分の目で見て、音は実際に聴いてから、使うかどうかを決めてください。

```powershell
assetpipe adopt <ファイル> --reason "刃の形が企画どおり"
assetpipe adoptions
```

## 仕組み

```text
依頼（Brief）→ 使うworkflowを選ぶ → 生成 → 自動検査（報告のみ）→ 人が採用または却下
```

- **Brief**：何を作るかを書いた依頼書です。プロジェクトのドキュメントに根拠がある内容だけを正本として扱います。
- **workflow**：生成方法の1つ（モデルと設定の組み合わせ）です。一覧は[workflow registry](config/workflow_registry.yaml)にあります。

| workflowの状態 | 意味 |
| --- | --- |
| `ACTIVE` | 自動で選ばれる |
| `VALIDATED` | 名前を指定すれば使える |
| `EXPERIMENTAL` | 名前の指定と`--allow-experimental`の両方が必要 |
| `REJECTED` | 使えない |

- 失敗しても、**自動で再試行したり、別のツールに切り替えたりしません。** やり直すかどうかは人が決めます。
- 生成結果はgitに入れません（`workspace/`フォルダは無視されます）。

## Codex・Claude Codeで使う

CodexとClaude Codeは同じMCPサーバーを使います。

1. 設定ファイルを作ります（すでにある場合は飛ばします）。

   ```powershell
   Copy-Item config\mcp_adapter.example.yaml config\mcp_adapter.local.yaml
   ```

2. `source_roots`に、作業するゲームプロジェクトのフォルダを書きます。

   ```yaml
   core_root: ..
   source_roots:
     - C:/workspace/game-a
   output_root: ../workspace/plugin_runs
   ```

3. サーバーを登録します。リポジトリが`C:\workspace\asset-pipeline`にある場合：

   ```powershell
   claude mcp add asset-pipeline --scope user -- "C:\workspace\asset-pipeline\.venv\Scripts\assetpipe-mcp.exe" --config "C:\workspace\asset-pipeline\config\mcp_adapter.local.yaml"
   ```

   ```powershell
   codex mcp add asset-pipeline -- "C:\workspace\asset-pipeline\.venv\Scripts\assetpipe-mcp.exe" --config "C:\workspace\asset-pipeline\config\mcp_adapter.local.yaml"
   ```

4. Claude CodeまたはCodexを再起動して、次のように依頼します。

   > asset_capabilitiesで準備状況を確認して。
   >
   > game-aプロジェクトに、剣がぶつかる効果音を2秒で作って。音楽と声はなしで。

| MCPツール | すること |
| --- | --- |
| `asset_capabilities` | いま使える生成ツールとworkflowの確認 |
| `asset_build_brief` | 依頼をBriefにまとめる |
| `asset_route` | Briefに合うworkflowを選ぶ（生成はしない） |
| `asset_generate` | 候補の生成 |
| `asset_reprocess` | 既存の結果の加工：背景の除去、BGMのループ区間の切り出し、3Dモデルへの骨格の追加 |
| `asset_inspect_run` | 実行結果と残りのレビュー手順の確認 |

スキルも一緒に入るプラグインと詳しい設定は[ローカルインストール案内](docs/plugin/LOCAL_SETUP.md)に、
ツールごとの入力と出力は[ツール契約](docs/plugin/MCP_TOOL_CONTRACT.md)にあります。

### サーバーの更新

サーバーは起動したときのコードを使い続けます。コードを変えたら、開いているClaude Code・Codexのセッションを再起動してください。

mainの特定のコミットを固定コピーとして配置しているPCでは、先に次のコマンドでコピーを更新します。
このスクリプトは`workspace/`の中にあるため、リポジトリを新しく取得したPCにはありません。

```powershell
.venv\Scripts\python workspace\mcp_runtime\redeploy.py              # origin/mainに更新
.venv\Scripts\python workspace\mcp_runtime\redeploy.py --status     # 現在と前のバージョン
.venv\Scripts\python workspace\mcp_runtime\redeploy.py --rollback   # 前のバージョンに戻す
```

## さらに詳しく

| 知りたいこと | 参照先 |
| --- | --- |
| すべてのコマンドとオプション | [詳しい使い方](docs/USAGE.md) |
| 結果の保存先をプロジェクトごとに分ける | [プロジェクト別の保存](docs/USAGE.md#프로젝트별-저장) |
| Briefの書き方、プロンプトの事前確認 | [Asset Briefと共通プロンプト](docs/USAGE.md#asset-brief와-공통-프롬프트)、[PromptSpec案内](docs/PROMPT_SPEC.md) |
| 結果の採用・却下 | [採用と却下](docs/USAGE.md#채택과-거절) |
| 画風を選ぶ | [STYLE MENU v1](docs/style_menu/v1/STYLE_MENU_v1.md) |
| 経路ごとの設計文書 | [Factoryドキュメント索引](docs/factory/README.md) |
| 変更点 | [CHANGELOG](CHANGELOG.md) |

## 開発

```powershell
python -m pytest
```

テストはCPUコア数だけ並列で動きます。デバッガを使うときは`python -m pytest -n 0`で無効にします。
単体テストにComfyUIは必要ありません。Asepriteがない場合、Asepriteのテストはスキップします。
貢献のルールは[AGENTS.md](AGENTS.md)に、コードの構成と実行記録の形式は[詳しい使い方](docs/USAGE.md#실행-기록과-개발)にあります。
