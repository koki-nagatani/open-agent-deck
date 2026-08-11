# Open Agent Deck

[English](README.md) | [日本語](README.ja.md)

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![macOS](https://img.shields.io/badge/macOS-Apple%20silicon-black.svg)](#必要なもの)

複数のAIコーディングエージェントを、1台の物理デッキから操作します。

Open Agent Deckは、Codex／Claude Codeセッションの状態をRGBキーへ表示します。
Agentの選択、ターミナルへの移動、diff確認、モデル変更、画面に表示された
権限確認への応答を、ターミナルウィンドウを探し回らずに行えます。

```text
Codex / Claude Code  ──hooks──▶  agent-console  ──Raw HID──▶  Handyman v2
        ▲                              │                            │
        └──────────── tmux操作 ────────┴────────── 物理操作 ──────────┘
```

> [!IMPORTANT]
> v0.1は技術ユーザー向けの初期macOSリリースです。Standaloneバイナリは
> 未署名・未公証です。インストール前に「既知の制限」を確認してください。

## できること

- 5つのCodex／Claude Codeセッションを個別に監視
- `待機中`、`実行中`、`承認待ち`、`完了`、`エラー`をRGBで表示
- 選択中Agentのtmuxセッションへ移動し、Terminal／WezTermを前面化
- AgentのGit diffをtmux popupで表示
- provider標準のモデル／推論レベル選択画面を開く
- provider画面に**表示されている**権限確認を承認／拒否
- Agent完了時にmacOSの通知音を再生
- Deck用ターミナルを閉じてもAgentをbackgroundで継続

Open Agent Deckが見えないコマンドを自動承認することはありません。承認キーは、
選択したAgentの画面が表示され、承認待ちまたはナビゲーション中の場合だけ入力を
送ります。

## 必要なもの

初回リリースで検証している構成は次のとおりです。

- Apple silicon Mac
- [tmux](https://github.com/tmux/tmux)
- [Codex CLI](https://github.com/openai/codex)、
  [Claude Code](https://github.com/anthropics/claude-code)、または両方
- macOS Terminalまたは[WezTerm](https://wezterm.org/)
- 物理RGB／Raw HID操作を使う場合は、対応Firmwareを書き込んだHandyman v2

Hostだけでも動作確認できますが、物理操作とRGBには別配布のGPL Firmwareが必要です。

## インストール

### 1. Handymanを準備する

[Firmware release](https://github.com/koki-nagatani/open-agent-deck-firmware/releases/latest)
から対応UF2を取得し、Firmwareリポジトリの
[書き込み手順](https://github.com/koki-nagatani/open-agent-deck-firmware/blob/main/docs/FLASHING.ja.md)
に従って書き込みます。先にRemapのキーマップをバックアップしてください。

物理RGBなしでHostだけ評価する場合は、この手順を省略できます。

### 2. macOS Hostをインストールする

[最新のHost release](https://github.com/koki-nagatani/open-agent-deck/releases/latest)
から`open-agent-deck-0.1.0-macos-arm64.zip`と`.sha256`をダウンロードし、
検証してインストールします。

```bash
shasum -a 256 -c open-agent-deck-0.1.0-macos-arm64.zip.sha256
unzip open-agent-deck-0.1.0-macos-arm64.zip
cd open-agent-deck-0.1.0-macos-arm64
./install.sh
```

既存のsource版`agent-console`がある場合は、退避して置き換えます。

```bash
./install.sh --force-link
```

Runtimeは`~/Library/Application Support/Open Agent Deck/bin`へ入り、
`~/.local/bin/agent-console`が作られます。新しいターミナルでcommandが見つからない
場合は、`~/.local/bin`を`PATH`へ追加してください。

v0.1は未署名のため、macOSが初回起動を止める場合があります。
**システム設定 → プライバシーとセキュリティ**でダウンロードしたバイナリを許可し、
再実行してください。Global keyに必要な**アクセシビリティ**登録は、setupが
インストール済み実行ファイルの正確なpathとともに案内します。

### 3. Setupを実行する

```bash
agent-console setup
agent-console service start
agent-console doctor
```

Setupでは次を選びます。

- TerminalまたはWezTerm
- 新規Agentのdefault provider
- 接続中の対応Deck、またはdeviceなし
- macOS Accessibility登録

Setupはuser単位のbackground serviceをインストールしますが、安全に
Accessibilityを登録できるよう、`service start`までは停止したままにします。
`doctor`はインストール、依存command、service、device、hook routingを変更せずに
確認します。

### 4. 最初のAgentを作る

Agentに使わせたいproject directoryで実行します。

```bash
cd ~/work/my-project
agent-console agent create 1
```

Setupで選んだproviderを使ってtmuxの`agent-1`を作り、provider共通hookを
インストールするか確認します。Providerを再起動し、必要に応じて`/hooks`画面で
Deck commandをTrustしてください。

Deck用ターミナルを開きます。

```bash
agent-console open
```

HandymanでAgent 1を選び、Focusを押します。

Deck用ターミナルを先に開く必要はありません。tmux clientが接続されていない場合、
Focusを押すと、設定済みで停止中のAgentを必要に応じて起動し、Setupで選んだ
Terminal／WezTermを開いて、そのAgentへ直接attachします。Agentを選ぶ前に一度だけ
状態一覧を確認し、再利用可能なDeck shellを開きたい場合に`agent-console open`を
使います。

## 普段の使い方

Handyman v2のボタン配置、encoder方向、承認操作、物理deviceとしての一連の使い方は
Firmware側の
[キーマップ・利用ガイド](https://github.com/koki-nagatani/open-agent-deck-firmware/blob/main/docs/KEYMAP.ja.md)
へまとめています。

### Agentを管理する

```bash
agent-console agent list
agent-console agent create 2
agent-console agent start 2
agent-console agent focus 2
agent-console agent stop 2
agent-console agent remove 2
```

- `stop`はtmux sessionだけを終了し、projectとSlot設定は保持します。
- `remove`は停止済みSlotの設定を消します。project／Git worktreeは削除しません。
- Deck用ターミナルを閉じてもAgent sessionは停止しません。

### Serviceと診断

```bash
agent-console service status
agent-console service logs
agent-console service restart
agent-console doctor
```

Remap／VIAを開く前、またはAccessibilityを解除する前にserviceを停止してください。

```bash
agent-console service stop
```

BridgeとRemapが同じRaw HID interfaceを同時に開けない場合があります。Remapを閉じて
からserviceを再起動してください。

## 既知の制限

- v0.1のprebuilt版はApple silicon macOSのみです。
- Standaloneバイナリは未署名・未公証です。
- Installed `agent-console`をAccessibilityへ手動登録する必要があります。
- Codex／Claude Code自身がpermission／選択UIを管理します。Provider側UIの変更で
  自動キー操作が影響を受ける場合があります。
- Providerごとの`/hooks`画面でTrustと重複hook sourceの確認が必要です。
- Handyman FirmwareはGPL-3.0-or-laterで別配布します。

## ドキュメント

### 利用者向け

- [Host CLI・設定リファレンス](docs/HOST_REFERENCE.ja.md)
- [Provider hookと操作上の制限](docs/PROVIDER_HOOKS.ja.md)
- [Firmware書き込み手順](https://github.com/koki-nagatani/open-agent-deck-firmware/blob/main/docs/FLASHING.ja.md)
- [Firmwareキーマップ](https://github.com/koki-nagatani/open-agent-deck-firmware/blob/main/docs/KEYMAP.ja.md)
- [Raw HID protocol](docs/protocol/raw-hid-v1.md)

### Contributor／Maintainer向け

開発環境の導入は製品インストールと分離しています。

```bash
git clone https://github.com/koki-nagatani/open-agent-deck.git
cd open-agent-deck
uv sync --extra device --extra macos
uv run ruff check .
uv run python -m unittest discover -s tests
```

- [Architecture／design](docs/AGENT_DECK_DESIGN.md)
- [Dependency／license policy](docs/DEPENDENCY_LICENSE_POLICY.md)
- [Release手順](docs/RELEASING.ja.md)
- [Firmware source](https://github.com/koki-nagatani/open-agent-deck-firmware)

## Project status

Open Agent Deckは現在利用できますが、まだ初期段階のprojectです。Bug reportや
hardware検証結果をGitHub Issuesで歓迎します。追加device／host adapterは、初回
releaseを安定させた後に拡張する予定です。

## License

Hostは[Apache-2.0](LICENSE)です。別配布のQMK-derived Handyman Firmwareは
GPL-3.0-or-laterです。[NOTICE](NOTICE)と
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)も参照してください。
