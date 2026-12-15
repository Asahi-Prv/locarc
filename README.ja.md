# LocArc

[English README is here](README.md)

> [!IMPORTANT]
> 本プロジェクトは個人が開発した非公式のコミュニティプロジェクトです。**Intel Corporation
> との提携・承認・スポンサー関係はありません**。「Intel」「OpenVINO」は Intel Corporation の
> 商標であり、本プロジェクトでは互換性の説明のためにのみ使用しています。Intel の公式製品では
> ありません。

**LocArc** は、[OpenVINO GenAI](https://github.com/openvinotoolkit/openvino.genai) を使って
OpenVINO IRモデルをアプリ内で直接実行するローカル優先のデスクトップアプリです。別プロセスの
サーバーやランタイムのインストールは不要で、モデルのダウンロードからロード、チャット、
画像生成までをネイティブウィンドウ（WebView2）で操作できます。

> [!NOTE]
> **LocArc** は旧称 **Intel AI Studio** です。旧名向けの互換提供は終了しました。旧環境からの
> 移行は [Intel AI Studio からの移行](#intel-ai-studio-からの移行) を参照してください。

- **アプリ内推論** — OpenVINO GenAI（同梱のOpenVINOランタイム）でアプリ内で推論します。
  OVMSのように別途インストールするランタイムはありません。
- **モデルのダウンロード** — Hugging Face（トークン使用のゲート付きモデル対応）または任意の
  直リンク（zip/tar は自動展開）。ダウンロードはタスクパネルからキャンセルできます。
- **モデル検索** — Hugging Face 上の **OpenVINO IR** モデルのみを検索。`openvino` タグと公式
  `OpenVINO` org を優先して検索し（通常の全文検索はPyTorch版が上位を占めるため）、一致する
  `.xml` + `.bin` のペアで検証したうえで、クエリとの関連度 → 公式 → 人気の順にランキング
  します。結果は無限スクロールでページング読み込みされ、ダウンロードでは IR 以外の重み
  （PyTorch / ONNX 等）を除外して容量を節約できます。リポジトリ名/タグから量子化を判定して
  CW（channel-wise）版にはバッジを表示します。ロード時に NPU を選ぶと CW 推奨のヒント
  （非CWモデルの場合は警告）を表示します。
- **モデルのロード / アンロード** — デバイス選択（CPU/GPU/NPU/AUTO）、サーブモード自動判定、
  KVキャッシュ容量・精度（u8）・コンテキスト長・prefixキャッシュなどのLLMロード設定。
  コンパイル済みモデルは既定でキャッシュされ、再ロードが高速化されます（設定でオフ可）。
  ダイアログはモデル種別の判定結果を表示し、プリセット未保存の初回ロードではこのPCの推奨値を
  初期値として入力します。
- **チャット** — ストリーミング応答、Markdownレンダリング、思考（reasoning）表示、タイトル
  自動生成、チャットごとの生成パラメータ、履歴の保存。サイドバーから全履歴のJSON書き出し・
  取り込み（マージ）・全削除ができます。追加パラメータを取るチャットテンプレート（翻訳モデルが
  代表例）では、パラメータ欄が自動で拡張されます。名前はモデル自身のテンプレートから取得し、
  モデル固有のハードコードはありません（[テンプレートパラメータ](#テンプレートパラメータ)）。
- **画像生成** — 拡散モデル（SDXL系IR書き出し）をアプリ内で生成。512×512が実用的です
  （[画像生成](#画像生成)参照）。
- **利用統計** — 統計タブでモデル別・デバイス別の実行回数、生成トークン数、tok/s、TTFT、
  成功率を確認できます（日別チャート付き。画像生成は生成時間として記録）。記録は
  `data/stats/` にローカル保存され、
  ネットワークへは一切送信しません（タブ内で記録をオフにできます）。
- **ローカルAPI** — UIポートで `/proxy/v3/chat/completions` と
  `/proxy/v3/images/generations` をアプリ内で提供します。独立したモデルサーバーは
  なくなりました（[他アプリからモデルAPIを利用する](#他アプリからモデルapiを利用する)参照）。
- **アップデート** — パッケージ版は起動時にGitHub Releasesを確認（1日1回まで）。ワンクリックで
  ダウンロード→SHA-256検証→自動で入れ替え・再起動（モデルやチャットは保持）。
- **日英UI** — 実行中にワンクリックで切り替え。

## インストール

各リリースには Windows / Linux 版があります。それぞれがPythonとOpenVINO GenAIランタイムを同梱し、データ
（モデル・チャット・設定）は実行ファイルと同じフォルダの `data` に保存されます
（Linux の `.deb` 版は `~/.local/share/locarc/data`）。

### Windows

| ビルド | ダウンロード | 動作 |
| --- | --- | --- |
| **インストーラー版**（推奨） | `LocArc-Setup-x64.exe` | ユーザー単位でインストール（管理者権限不要）。スタートメニューとデスクトップ（任意）にショートカットを作成し、ネイティブウィンドウ（WebView2）で起動します |
| **ポータブル版** | `LocArc-windows-x64.zip` | 任意の場所に展開して `LocArc.exe` を実行。ネイティブウィンドウ（WebView2）で起動します（インストール不要） |

どちらも同じexeを使い、インストーラーはショートカットとアンインストーラーを追加するだけです。
署名がないためWindowsのSmartScreen警告が出る場合があります（*詳細情報 → 実行*）。

### Linux（Ubuntu 22.04 / 24.04 / 26.04、RHEL 9+）

| ビルド | ダウンロード | 動作 |
| --- | --- | --- |
| **インストーラー版**（推奨・Ubuntu/Debian） | `LocArc-linux-x64.deb` | `sudo apt install ./LocArc-linux-x64.deb` — `/opt/locarc` にインストールし、`locarc` コマンドとアプリメニュー登録を追加します。データは `~/.local/share/locarc/data` に保存され、更新は新しい `.deb` をインストールします（deb版ではアプリ内更新は無効になります） |
| **ポータブル版** | `LocArc-linux-x64.tar.gz` | 任意の場所に展開して `./LocArc` を実行。`./install.sh` でユーザー単位インストール（ランチャー+アプリメニュー登録、管理者権限不要） |

ポータブル版の `install.sh` はアプリを `~/.local/share/locarc` へコピーし、`~/.local/bin` に
`locarc` コマンドを、アプリメニューに `.desktop` エントリを登録します。
`./uninstall.sh` は `data` を残してアプリを削除します（`--purge` でデータも削除）。
`.deb` 版とポータブル版は同じデータフォルダを使うため、乗り換えてもモデルと
チャットはそのまま引き継がれます。

Linux版は Ubuntu 22.04（glibc 2.35）をベースにビルドするため、同じ `.deb` / tarball が
22.04・24.04・26.04 で動作します。ネイティブウィンドウには WebKitGTK を使います:

```bash
sudo apt install python3-gi gir1.2-webkit2-4.1
```

`install.sh` はこれを検出し、無い場合は上記コマンドを案内します。WebKitGTK が無い場合は既定の
ブラウザで開きます（機能は変わりません）。

## 動作要件

- Windows 10/11 (x64) または Ubuntu 22.04 以降 / RHEL 9+ (x64)
- Microsoft Edge WebView2 ランタイム（Windows 11 およびほとんどの Windows 10 に同梱）
- Linuxではネイティブウィンドウに WebKitGTK（`python3-gi` / `gir1.2-webkit2-4.1`）を使用（任意。無い場合はブラウザで起動）
- ソースから実行する場合は Python 3.12 以上（配布exeはPython同梱）
- ディスク容量: モデル分のみ（配布版はOpenVINOランタイムを同梱。別途ランタイムの導入は不要）

## クイックスタート（ソースから）

Windows:

```bat
git clone https://github.com/Asahi-Prv/locarc.git
cd locarc
run.bat
```

Linux:

```bash
git clone https://github.com/Asahi-Prv/locarc.git
cd locarc
./run.sh
```

または手動で:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m app.main
```

デスクトップウィンドウが自動で開きます（ローカルサーバーは `http://127.0.0.1:8810` で待受け）。

## はじめの手順

1. **モデルをダウンロード** — 「モデル管理」タブで Hugging Face のリポジトリID
   （例: `OpenVINO/Qwen3-8B-int4-ov`）または直リンクURLを指定。ランタイムの先行導入は
   不要です（推論は同梱のOpenVINO GenAIでアプリ内実行されます）。
2. **ロード** — ロードダイアログでデバイスと（必要なら）ロード設定を選び「ロード」。
   初回はこのPCの推奨値が自動入力されます。エンジンがモデル準備完了を報告するまで
   UIが待機します。
3. **チャット** — 右サイドバーにチャット専用の生成パラメータ（temperature、top-p/k、
   max_tokens、systemプロンプト、思考制御）があります。
4. **画像生成（任意）** — 拡散モデル（例: `OpenVINO/stable-diffusion-xl-base-1.0-int8-ov`）
   をGPUでロードすると画像パネルから生成できます（[画像生成](#画像生成)参照）。
   チャットモデルと画像モデルを同時にロードすることはできません。

## 単体実行ファイルのビルド

Windows:

```bat
build.bat
```

`dist\LocArc\LocArc.exe`（PythonとOpenVINO GenAI同梱のポータブルフォルダ）が生成されます。
出荷前にスモークテストで起動確認できます:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\smoke-test.ps1
```

Linux:

```bash
./build.sh
```

`dist/LocArc/LocArc`（`install.sh` / `uninstall.sh` 込み・PythonとOpenVINO GenAI同梱の
ポータブルフォルダ）が生成されます。起動確認:

```bash
scripts/smoke-test.sh dist/LocArc/LocArc
```

データはexeと同じフォルダの `data` に保存されます。配布するときは `dist/LocArc`
フォルダごと固めます（Windowsはzip、Linuxは `tar.gz`）。Windowsは署名がないためSmartScreen
警告が出る場合があります（*詳細情報 → 実行*）。Linuxは展開して `./install.sh` を実行するか、
実行ファイルを直接起動します。Debian/Ubuntu 向けの `.deb` もビルドできます:

```bash
packaging/linux/build-deb.sh dist/LocArc 1.2.3 LocArc-linux-x64.deb
```

ビルド設定は `locarc.spec`（datas・windowed・UPXなし）にあります。CIは同じspecで
WindowsとLinuxを `v*` タグでビルドし、それぞれの起動確認後に全ファイルをGitHubリリースへ
添付します（`.github/workflows/build.yml`）。

## 画像生成

OpenVINO IRに書き出しされた拡散モデル（例:
[`OpenVINO/stable-diffusion-xl-base-1.0-int8-ov`](https://huggingface.co/OpenVINO/stable-diffusion-xl-base-1.0-int8-ov)
（SDXL系で `text_encoder*/`・`unet/`・`vae/` のサブフォルダ構成））は、検索・ダウンロード・
ロードして画像パネルから生成できます。実行はOpenVINO GenAIの`Text2ImagePipeline`です。

Arc B570（10GB）での確認では、SDXL int8モデルのロードに約20秒、512×512の生成に約6秒
かかります。1024×1024では10GB級GPUではVRAMに収まらず完了しないため、**実用解像度は
512×512**です。拡散モデルのNPUロードは拒否されます（GPU/CPUを使用）。
チャットモデルと画像モデルは同時ロードできないため、切り替え時はアンロードしてください。

トークナイザ変換の工程はなくなりました。エンジンはモデルフォルダのトークナイザ
（変換済みIRファイル、または元のHugging Faceトークナイザファイル）を直接読みます。

## テンプレートパラメータ

追加パラメータを取るチャットテンプレート（翻訳モデルが代表例）では、アプリがモデルの
テンプレート（`chat_template.jinja`、無ければ `tokenizer_config.json`）を解析し、参照されて
いるパラメータごとに入力欄を追加します。Transformers が渡す組み込み変数と、サイドバー自身の
「思考を抑制」コントロールは除外されます。値はリクエストと一緒にパラメータとして送られ、
JSON（`true`/`false`・数値・`[...]`・`{...}`）として解釈できるテキストはそのJSON値として
送信されます。パラメータ名・値・形式はすべてモデル自身から決まるため、LocArc側にモデル固有の
知識はありません。

例えば
[`pfnet/plamo-3-translate-0.8b`](https://huggingface.co/pfnet/plamo-3-translate-0.8b) では、
`target_lang`（必須・例: `ja`）、`source_lang`、`form`（`plain` / `polite`）、`context`、
`glossary`（JSONリスト・例: `[{"source": "owner", "target": "オーナー"}]`）の入力欄が表示
されます。各パラメータの意味はモデルカードを参照してください。systemメッセージを拒否する
テンプレート（翻訳モデルに多い）でも、systemプロンプトを空のままにすれば動作します。

## 他アプリからモデルAPIを利用する

推論はアプリ内で実行されるため、独立したモデルサーバーはありません。ローカル連携向けに、
UIサーバー自体がOpenAI互換のエンドポイントを同一ポート（既定8810）で提供します:

| インターフェース | エンドポイント |
| --- | --- |
| Chat completions（ストリーミングSSE） | `POST http://127.0.0.1:8810/proxy/v3/chat/completions` |
| 画像生成 | `POST http://127.0.0.1:8810/proxy/v3/images/generations` |

先にUIでモデルを1つロードしてください（チャットモデルと画像モデルは排他）。
リクエスト/レスポンスの形状はUI自身が使うものと同一です。APIキーはありません
（エンドポイントに到達できることがそのまま信頼の境界になります）。

## リモートAPIアクセス

UIサーバー（`/proxy/*` エンドポイントを含む）は常に `127.0.0.1` のみにバインドされ、
ネットワークには公開されません。別途公開するモデルAPIサーバー（REST/gRPCポート）は
なくなりました。UIポートを意図的にリバースプロキシ越しに公開する場合は、到達できる
相手がロード済みモデルを使い設定を変更できることを前提に、信頼できる範囲に留め、
localhost外ではプロキシ（Caddy / nginx 等）でTLS化してください。

## 設定とデータ保存先

- ソース実行: `<プロジェクト>/data/`
- 配布exe: `<exeのあるフォルダ>/data/`
- 環境変数 `LOCARC_DATA` で変更可能。

| パス | 内容 |
| --- | --- |
| `config.json` | UI設定、選択状態、シークレット（HFトークン） |
| `load_presets.json` | モデルごとのロード設定 |
| `models/` | ダウンロード済みモデル（1モデル1フォルダ） |
| `ov_cache/` | コンパイル済みモデルのキャッシュ（NPU/GPU等、設定でオフにできる） |
| `chats/` | チャット履歴（JSON） |
| `app.log` | windowedビルド用ログ |

> HFトークンは `config.json` に**平文**で保存されます。データフォルダの管理に
> 注意してください。

## セキュリティ上の注意

- UIサーバー（アプリ内 `/proxy/*` エンドポイント含む）は `127.0.0.1` にのみバインドされます。公開用のモデルAPIポートはありません。
- 自己更新はリリースの `SHA256SUMS.txt` で検証してから適用されます。アーカイブ展開（モデルDL・更新）はパストラバーサルを拒否します。
- HFトークンは `config.json` に保存され、バックエンドからHugging Faceへ送る用途でのみ使われます。設定APIと診断情報ではマスクされ、ブラウザへ渡ることはありません。
- モデル削除などのファイル操作はデータフォルダ内に限定されています。

## トラブルシューティング

- **モデルのロードに失敗する** — 「設定 → ログ」を確認（報告時は「設定 → ログ → 診断情報」
  のJSONを添付してください）。LLMのメモリ不足はKVキャッシュ縮小、`u8` KV精度、
  コンテキスト長短縮で改善することが多いです（ロードダイアログの「推奨値を自動入力」は
  空きRAMから算出します）。モデルによってはNPUでコンパイルできません
  （例: 線形Attention層がNPUのオンチップメモリを超えるハイブリッド系VLM）。その場合はGPUで
  ロードしてください。
- **`max_prompt_len` が無視される** — NPU専用オプションです。CPU/GPUではエラーになるため
  自動的に省略します。
- **1024×1024の画像生成が終わらない** — 10GB級GPUではSDXLのアクティベーションがVRAMを
  超え、実質完了しません。512×512を使用してください（確認済みで約6秒）。
  拡散モデルはNPUでロードできません。
- **OneDriveフォルダでビルドが失敗する** — `build.bat` は `%TEMP%` でビルドして `dist\` に
  コピーするため、OneDriveの同期ロックを回避します。
- **不具合を報告するとき** — 「設定 → ログ → 診断情報」でコピーできるJSON（アプリの
  バージョン、検出デバイス、直近のロードエラーを含み、シークレットはマスク済み）を
  Issueに貼り付けると切り分けが速くなります。

## プロジェクト構成

```
locarc.py             エントリポイント（PyInstallerでも使用）
locarc.spec           PyInstallerビルド設定（onedir・windowed）
build.bat / build.sh  ビルドスクリプト（Windows / Linux）
run.bat / run.sh      開発用ランチャー（Windows / Linux）
app/
  main.py             FastAPIルート、アプリ内GenAIエンドポイント、静的配信
  genai_engine.py     アプリ内 OpenVINO GenAI エンジン（ロード/生成/中止）
  models.py           Hugging Face / URLダウンロード・検索、モデル管理
  chats.py            チャット履歴の永続化
  config.py           パス・設定・パスワードハッシュ
  i18n.py             バックエンドメッセージカタログ（en/ja）
  tasks.py            バックグラウンドタスク管理
  fsutil.py           ファイル操作ヘルパー（安全な削除・パス検証）
  updater.py          自動更新の確認・適用処理（Windows / Linux）
  static/             SPA: index.html, app.js, i18n.js, style.css
scripts/              補助スクリプト（smoke-test.ps1 / smoke-test.sh、リリースノート）
packaging/linux/      Linux用 install.sh / uninstall.sh / .desktop テンプレート / .debビルド
tests/                バックエンドAPIテスト（pytest）
.github/              ワークフローとIssue/PRテンプレート
```

## 開発

```bash
pip install -r requirements-dev.txt
ruff check .
python -m compileall -q app locarc.py
```

プルリクエストではCIで同じチェックがWindowsとLinuxの両方で実行されます。Windows / Linux の
実行ファイルは *Build apps* ワークフロー（`v*` タグまたは手動実行）でビルドされます。

## アップデート

パッケージ版は起動時にGitHub Releasesを確認し（1日1回まで）、新しいバージョンがあれば
**設定**タブに通知ドットを表示します。**設定 → アップデート**から手動確認とワンクリック更新が
できます:

1. プラットフォーム別のアーカイブ（`LocArc-windows-x64.zip` /
   `LocArc-linux-x64.tar.gz`）をダウンロードし、リリースの `SHA256SUMS.txt` と照合して
   検証します。
2. 新ビルドをステージングし、アプリは終了。分離起動した小さなヘルパーがアプリ本体
   （`LocArc.exe` / `LocArc` と `_internal`）を入れ替えて再起動します。
   ヘルパーはWindowsではPowerShell + robocopy、LinuxではPOSIX `sh` スクリプトです。

`data` フォルダ（モデル・チャット・設定）は一切変更されません。起動時の確認は同じ
カードで無効化できます。ソース実行の場合は `git pull` で更新してください。Linux の `.deb` 版は
パッケージ管理下のため、設定タブには更新ボタンの代わりにダウンロードリンクが表示されます
（新しいパッケージをインストールして更新します）。

> **v1.4.0以前**のビルドでは自動更新の適用に失敗することがあります（ヘルパースクリプトの起動方式
> に問題があり、終了後に実行されませんでした）。更新後にアプリが再起動しない場合は、一度だけ
> 手動で最新リリースを導入してください。v1.4.1以降は自動更新が正常に動作します。

## Intel AI Studio からの移行

旧名向けの互換（リリースへの旧 `Intel-AI-Studio-*` アセット同梱、旧レイアウトの更新受容、
`AI_STUDIO_DATA` 環境変数エイリアス、Linux でのデータ自動引き継ぎ）は **26.11.1 で終了**しました。
v1.14.x 以前のビルドは自動更新できないため、最新リリースを手動で導入してください。

- データの配置は変わっていません。実行ファイルと同じフォルダの `data` を使用します。
- Windows: 旧環境をアンインストール → 最新のインストーラーを導入。旧フォルダの `data` は
  アンインストールでも削除されないため、新環境の `data` としてコピーすれば引き継げます。
- Linux: 旧 `~/.local/share/intel-ai-studio/data` を `~/.local/share/locarc/data` へコピーして
  から `install.sh` を実行してください（`.deb` 版も同様）。
- 設定の `update_repo` が旧リポジトリ名のままの場合、起動時に `Asahi-Prv/locarc` へ自動修正
  されます。
- 旧環境から更新して LocArc を使い続けている環境（旧exeや旧フォルダ名が残っている場合）では、
  再インストールを促す通知が表示されます。

## コントリビュート

コントリビュート歓迎です。開発環境・コーディング規約・ローカライズ・PRの流れは
[CONTRIBUTING.ja.md](CONTRIBUTING.ja.md)（英語版: [CONTRIBUTING.md](CONTRIBUTING.md)）を
参照してください。

- バグ報告・機能リクエストはIssueフォームからお願いします。
- セキュリティ問題は [SECURITY.md](SECURITY.md) の手順で非公開で報告してください。
- リリース履歴は [CHANGELOG.md](CHANGELOG.md) を参照してください。

## ライセンス

[MIT](LICENSE) © 2026 Asahi

Intel および OpenVINO は Intel Corporation の商標です。本プロジェクトは Intel Corporation
との提携・承認・スポンサー関係はありません。
