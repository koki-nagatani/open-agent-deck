# Host CLI・設定リファレンス

Open Agent Deck利用者向けの詳細リファレンスです。インストールと最短の利用手順は
[製品README](../README.ja.md)から始めてください。

[English](../README.md) | [日本語](../README.ja.md)

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](../LICENSE)

Open Agent Deckは、AIコーディングエージェントのための、オープンかつ
プロバイダー非依存の物理コントロールプレーンです。すべてのターミナルを
表示し続けなくても、プログラマブルキーボードやマクロパッドから複数の
Codex／Claude Codeセッションを監視・操作できます。

## Open Agent Deckが解決すること

コーディングエージェントは並列に動き、利用者が別の作業へ移った後も処理を
続けます。Open Agent Deckは、プロバイダー固有のライフサイクルを共通の
状態と操作へ変換します。

```text
Codex / Claude Code
        ↓ hooks
Open Agent Deck
        ↓ 共通の状態と操作
キーボード入力 + リアルタイムRGBデバイス出力
```

Agentを選択し、tmuxセッションへ移動し、diffを確認し、ターミナルを開き、
作業完了を音で知ることができます。プロバイダー固有処理はアダプターの内側に
閉じているため、コアモデルを変えずにエージェント、セッション管理方式、
物理デバイスを追加できます。

## 現在できること

- 公式hookによるCodexとClaude Codeのライフサイクル監視
- 共通状態を持つ、設定可能な5つのAgentスロット
- プログラマブルキーボード／マクロパッドからのmacOSグローバルキー入力
- tmuxのFocus、Diff、Terminal操作
- 設定可能なmacOS完了音
- 公開デフォルトYAMLと端末ごとのカスタム設定
- uvでインストールできる独立した`agent-console`コマンド
- プロバイダー非依存の[Raw HIDプロトコル草案](protocol/raw-hid-v1.md)
- Raw HIDプロトコルcodec、transport、デバイス診断コマンド
- 切断・再接続に対応する5スロットの継続RGB出力
- 安全なKeyboard HID／no-op fallbackを備えた、Host設定のsemantic Agent／UI操作
- 別途配布するHandyman v2向けQMK開発版ファームウェア

## 今後の計画

- 追加のデバイス／ホストアダプター

Shift付きのHost操作は引き続きmacOSグローバルキーイベントを使います。設定した
Agent選択とUI操作はHost lease中にsemantic Raw HID入力を使い、lifecycle状態、
control profile、feedbackは同じプロバイダー非依存プロトコルでデバイスへ送ります。
Remap/VIAとBridgeは同じRaw HID interfaceを同時に開けない場合があります。Remapを
開く前にBridgeを停止し、Bridgeを再起動する前にRemapを閉じてください。Bridge停止中
のKeyboard fallback入力は正常動作で、Firmware破損を示すものではありません。
通常のBridge終了時はRaw HIDを閉じる前にstandby表示を要求します。
Agent 1〜5とF18〜F20は他のキーと同じQMK RGB effect・Layer色へ戻り、古いAgent・承認状態は
残しません。Firmware起動直後から最初のBridge接続までも同じstandby表示です。
未対応の旧Firmwareでは全消灯snapshotへfallbackします。

## ホストとファームウェア

このリポジトリには、Apache-2.0で提供するプロバイダー非依存のPythonホスト
ブリッジを収録します。QMKとHandymanファームウェアを基にするHandyman v2
開発版ファームウェアは、別の`open-agent-deck-firmware`リポジトリから
GPL-3.0-or-laterで配布します。

両プロジェクトは、文書化された
[Raw HIDプロトコル](protocol/raw-hid-v1.md)で通信します。Pythonパッケージ
にはGPLファームウェアやQMKソースを同梱しません。そのため、他のキーボード、
マクロパッド、デバイス実装もホストを独立して利用できます。

### Raw HIDデバイス診断

開発版ファームウェアをテストする前に、任意のdevice依存を導入します。

```bash
uv sync --extra device
```

Handyman v2開発版のUSB vendor ID `0x8884`、product ID `0x0908`は診断
コマンドのデフォルト値です。プロトコル情報を読み、5スロットの状態snapshotを
1回送信できます。

```bash
uv run agent-console device info
uv run agent-console device snapshot --selected 3 \
  off idle running needs_approval completed
```

snapshotコマンドは先にhandshakeを行い、ファームウェアが状態全体をACKした
場合だけ成功を表示します。別のUSB identityや同一デバイスが複数ある場合は
`--vendor-id`、`--product-id`、`--usage-page`、`--usage-id`、`--serial`を
指定してください。

### 継続的なRGB出力

物理デバイスや任意依存がなくてもBridgeを使えるよう、Raw HID出力はデフォルト
で無効です。`agents.yaml`で有効にします。

```yaml
device:
  raw_hid:
    enabled: true
    vendor_id: 0x8884
    product_id: 0x0908
    usage_page: 0xFF60
    usage_id: 0x0061
    serial_number: null
```

device依存を利用できる状態でBridgeを起動します。

```bash
uv sync --extra device --extra macos
uv run agent-console start --input keyboard --hook-port 8765
```

Agent選択とprovider lifecycle更新のたびに、5スロット全体のsnapshotをbackground
送信します。デバイス検出やI/Oの失敗でAgent更新は失敗しません。切断後は1秒
から最大30秒までexponential backoffで再接続し、復帰時に最新snapshotを送り
ます。一時的なaction feedbackは再接続後に再送しません。
`device.raw_hid`がない既存custom設定は従来のconsole LED診断を維持し、デバイス
検出を行いません。
`keymap.yaml`の`controls`は、Agent専用QMKキー、semantic action、LED設定を一つに
結びます。protocol 1.2ファームウェアではこれらの入力をRaw HIDで受け取り、
`--input keyboard`でもShift付きHost操作を同時に利用できます。短い更新式leaseが
切れると、各controlは設定した`keyboard`または`no_op`へ安全に戻ります。

## ツールとしてインストール

現在のチェックアウトをuv管理の独立環境へインストールします。

```bash
uv tool install .
agent-console setup
```

`setup`は編集可能なuser設定を初期化し、`open`で使うmacOS Terminal／WezTermと、
新規Agentの既定Codex／Claude Code providerを選択します。その後、接続されたcompatible
Open Agent Deck Raw HID deviceを名前とVID/PID付きで
検出して選択します。確認summary後にuser単位のlaunchd serviceをインストールまたは
更新します。device検出、service更新、診断中は対話terminalにspinnerを表示します。
Accessibilityが未許可なら対応するSystem Settingsを開き、許可対象のstandalone実行fileを
明示します。権限変更の前にBridge serviceを停止し、Handymanのcontrol leaseが切れるまで
待機します。macOSはCLI実行fileを
自動追加しないため、setup画面に`+`→`Command+Shift+G`→表示pathを貼り付ける手順を
その場で表示します。setupはserviceを停止したまま終了し、次の手順として
`agent-console service start`を表示します。そのfresh commandでAccessibilityが
利用できなければservice自身がRaw HID開始前に終了します。実行中のBridgeから
Accessibilityを外さず、必ず先にserviceを停止してください。DoctorにFAILがあれば、
修正手順を表示したままユーザーの調整を待ち、Enterで診断を再実行できます（今回は
`skip`も選べます）。最後に`open`、`agent create`、provider hookのTrustまで具体的な
次の手順を表示します。setupはAgentやhookを作らず、既定providerは`agent create`で
`--provider`を省略した場合だけ使います。

非対話setupではterminalを明示します。

```bash
agent-console setup --terminal terminal --default-provider codex \
  --raw-hid enabled --hook-port 8765
```

既存の`agents.yaml`と`keymap.yaml`は保持します。端末固有のterminalとRaw HIDの選択は
`setup.yaml`へ保存し、public／custom設定sourceを書き換えずにその2項目だけ上書きします。
symlink管理された設定はlinkを置換せず明示的に拒否します。通常directoryで
`config init`を使うか、symlink先を手動編集してください。設定ファイルだけが必要で
background serviceを入れない場合は、従来どおり
`agent-console config init`を直接使います。

### 必須のprovider hook設定

ツールとFirmwareのインストールだけではCodex／Claude Codeのhookは設定されません。
`agent create`が選択したproviderのshared hookを設定するか確認します。hookがなくても
tmuxやキー操作は使えますが、lifecycle LED、
完了通知、判断が必要な状態の通知は動作しません。

設定したAgent slotごとに次を実施します。

1. `agent-console start --input keyboard --hook-port 8765`でlistenerを起動する。
2. Codexでは`~/.codex/hooks.json`に残る旧Deck `--slot N` relayをすべて削除し、
   dynamic commandへ置き換える。hookは注意状態だけを通知し、判断せず即座に終了する。
3. Codexを再起動して`/hooks`を開き、user、project、TOML、pluginの全sourceを確認する。
   重複する旧Deck relayを削除または無効化してから、意図したdynamic commandをTrustする。
4. Claude Codeでは固定slotのDeck HTTP hookを削除し、`~/.claude/settings.json`を
   dynamic command hookへ置き換える。`/hooks`でuser、project、local、managed、
   pluginの全sourceを確認し、重複する旧Deck relayを削除または無効化する。
5. providerを再起動し、prompt送信で対象LEDが`RUNNING`になることと、判断要求で
   provider本来の完全なUIが表示されることを確認する。

完全なJSON例は英語リファレンスの
[Claude Code state hooks](HOST_REFERENCE.md#claude-code-state-hooks)および
[Codex state hooks](HOST_REFERENCE.md#codex-state-hooks)を参照してください。

### local setupを診断する

install後や、入力・LED・session・provider状態更新が動かない場合は、read-onlyの
doctorを実行します。

```bash
agent-console doctor
```

macOSと実行中binary、YAML設定、Accessibility、tmux、設定済みCodex／Claude CLI、
選択terminal、launchd、Raw HID interface、provider JSON内のslot別hook参照を確認します。
`PASS`は前提を確認済み、`WARN`はoptional／無効な機能、`FAIL`は終了status 1と修正案を
示します。doctorはprovider設定、YAML、launchd、権限、device状態を書き換えません。
hook診断は対応slotの参照が存在することだけを確認します。provider側のTrustとlive eventは
上記のmanual validationが別途必要です。
hook設定は端末固有であり、`setup`や`config init`では書き込みません。

### Agent sessionを作成する

空きSlotへ既存project directoryを割り当て、providerをdetached tmux sessionで
起動します。setupは既定providerを保存します。`--provider`と`--project`を省略すると、
そのproviderと`create`実行時のcurrent working directory（絶対path）を使います。

```bash
cd ~/work/my-project
agent-console agent create 2
```

両方とも従来どおり明示できます。

```bash
agent-console agent create 2 \
  --provider claude \
  --project ~/work/my-project
```

既定session名は`agent-<slot>`、最初のwindow名は`agent`です。
providerの最初のAgentを作る際、`create`はshared dynamic hookの未設定を検出し、
確認後にインストールします。既存JSONは`*.before-open-agent-deck`へbackupし、無関係な
設定とhookは保持します。2体目以降は同じprovider hookを再利用し、再確認しません。
非対話環境では`--hook-setup install`、hookなしで作る場合は`--hook-setup skip`を使います。
`agent start`はhookを書き換えません。既存worktreeで起動する場合は
作成成功後、CLIはlocal BridgeへSlot再読込を通知するため、通常はservice restart不要です。
Bridge停止中でも作成は成功し、明示的なrestart警告を表示します。
`--worktree <path>`、session名を変える場合は`--session <name>`を
指定します。占有Slot、存在しないdirectory、見つからないprovider executable、
既存tmux sessionは拒否します。project/worktreeの作成・削除や既存Agentの置換は
行いません。
provider sessionがtmux起動直後の確認まで生存することを検証します。それより後の
provider終了は作成transaction失敗ではなく、通常のlifecycleとして扱います。

割り当てと同時に新しいbranchとworktreeを作る場合は、両方のoptionを指定します。

```bash
agent-console agent create 4 \
  --provider codex \
  --project ~/work/my-project \
  --new-worktree ~/worktrees/my-project-agent-4 \
  --branch agent/slot-4
```

`--worktree`と`--new-worktree`は同時指定できません。新規worktreeでは必ず新しい
branchを作り、既存pathや既存branchはGitが拒否します。Hostがworktreeを自動削除
することはありません。Git作成後にprovider/session起動または設定保存が失敗した
場合もworktreeを保持し、原因を直した後に`--worktree`で再利用できます。

`agents.yaml`が引き続きsource of truthです。同時設定変更をlockし、tmux sessionを
作成してから割り当てを保存します。保存失敗時は今回作ったsessionだけを削除して
巻き戻します。先に`agent-console config init`で編集可能な設定を初期化して
ください。

割り当てを変更せず、設定済みsessionを確認・操作できます。

```bash
agent-console agent list
agent-console agent start 2
agent-console agent focus 2
agent-console agent show 2
agent-console agent stop 2
agent-console agent remove 2
```

`list`は5つのSlotを`empty`、`stopped`、`running`で表示します。`start`は設定済みで
停止中のAgentを現在のterminalへ移動せず起動し、実行中なら拒否します。`focus`は
設定済みAgentが停止中なら必要に応じて起動してから移動し、空Slotは拒否します。
`show`は既存sessionの`agent` windowへ切り替え、sessionがなければ起動しません。
`stop`はAgentのtmux sessionだけを終了し、Slot割り当て、project、worktree、branch、
fileを保持するため、あとから`start`で再起動できます。`remove`は停止済みAgentの
YAML割り当てを空にします。実行中Agentは先に`stop`するまで拒否し、projectや
worktreeのdataは削除しません。成功時はBridgeも再読込し、物理Slotへ即時反映します。

自動起動には初期化済みユーザー設定と、絶対pathの`project_path`または
`worktree_path`が必要です。これによりBridgeをどのdirectoryから実行しても起動先が
変わりません。以前の手動設定にある相対pathは実行中sessionへのFocusには使えます
が、`start`または自動起動の前に絶対pathへ変更してください。同梱defaultsはread-only
のままで、既存sessionへのFocusはできますがlock作成や自動起動は行いません。

同じrun-loop周期に集まった場合、Agent専用Raw HID eventをQuartz keyboard action
より決定的に優先します。これによりAgent選択直後のFocusは新しく選んだAgentを
対象にします。`--show-keycodes`診断中はsemantic profileを有効化せず、semantic
actionも実行しません。直前のleaseが切れるまで（既定で最大3秒）待つとcontrolは
Keyboard HIDへfallbackし、keycodeとして表示されます。

macOSでグローバルファンクションキーを監視する場合：

```bash
uv tool install --force '.[macos]'
agent-console start --input keyboard
```

macOSでは、コマンドを起動するTerminal、iTerm2、Visual Studio Codeなどに
「システム設定 → プライバシーとセキュリティ → アクセシビリティ」の許可が
必要です。許可後も入力を取得できない場合は、起動元アプリを再起動してください。

Focus、Diff、Terminalを実際のtmuxへ接続する場合：

```bash
agent-console start --input keyboard --session-output tmux
```

tmux内で起動した場合はそのclientを維持します。tmux外で起動した場合は、最後に
操作されたattached clientを対象にします。attached clientがない時だけFocus、
Diff、Agent、Terminal操作を拒否し、hookやLED監視は継続します。

### launchdでログイン時に自動起動する

編集可能な設定を初期化し、ユーザー単位のmacOS serviceを一度だけinstallします。

```bash
agent-console config init
agent-console service install
```

以後はログイン時にBridgeが起動し、異常終了時も再起動します。`bridge-test` tmux
sessionや開いたterminalは不要です。install前に手動起動中のBridgeを停止し、hook
portとRaw HID interfaceを複数processで取り合わないようにしてください。

表示用の`deck` tmux sessionへ接続したmacOS Terminalは、次のコマンドだけで開けます。

```bash
agent-console open
```

`deck` sessionがなければ作成し、存在すれば同じsessionへ新しいclientとして接続します。
openのたびに予約名`status` windowを更新し、`agent-console agent list`を1回だけ実行して
snapshotを表示した後、login shellを残します。既存`status`は同じwindow identityのまま
respawnするため、表示中clientを別windowへ移動しません。
設定済みの`agent-N` sessionを作成・置換・停止することはありません。terminal起動後、
表示sessionと管理対象status shellは常に現在userのhome directoryから開始するため、
呼出元directoryが削除・移動されても引き継ぎません。
`open`はGUI終了を待たずに終了し、local Bridgeへ選択Agent表示の解除を依頼します。
provider lifecycle状態は維持され、Bridge停止中でもterminal起動は成功します。接続後、
Agentを選んでFocusを押してください。表示用session名を変える場合だけ
`agent-console open --session <name>`を使います。製品デフォルトはmacOS標準Terminal
です。WezTermを使う場合は`agents.yaml`へ`terminal.application: wezterm`を設定するか、
`agent-console open --terminal wezterm`で一時指定します。対話式setupはこの設定を保存します。

background Bridgeはattached tmux clientを監視します。最後の表示clientを閉じるか
detachすると、選択Agentとnavigation表示だけを解除します。設定済みAgentのtmux
session、provider process、lifecycle状態色は、明示的に停止するまでbackgroundで
継続します。

```bash
agent-console service status
agent-console service restart
agent-console service stop
agent-console service start
agent-console service logs
agent-console service uninstall
```

`stop`は定義を残し、`uninstall`はplistだけを削除して設定とlogを保持します。
plistは`~/Library/LaunchAgents/com.openagentdeck.bridge.plist`、logは
`~/Library/Logs/Open Agent Deck/`です。CLIのinstall path、設定directory、PATH、
hook portを変えた場合は`service install --force`を再実行してください。

launchd processはTerminalのアクセシビリティ許可を引き継ぎません。background
起動後に`service logs`を確認し、global keyboard監視が拒否された場合はmacOSが
示すbackground executableへアクセシビリティ許可を与えてください。上記のsource
installでは、その対象はinstallに使ったPython executableです。この許可は
`agent-console` scriptだけに限定されません。

### 配布形態

Open Agent Deckは、同じlaunchd常駐serviceを当初は次の2形態で提供します。

1. **OSS developer向けsource配布：** `uv tool`でinstallします。Python 3.13が必要で、
   background keyboard監視には、そのinstallが使うPython executableへの
   アクセシビリティ許可が必要です。
2. **未署名standalone binary：** Pythonを同梱するため、利用者のMacへPythonを
   installする必要はありません。アクセシビリティ許可の対象は専用の
   `agent-console` binaryになりますが、初回はmacOSのGatekeeperを手動で許可する
   必要が生じる場合があります。

署名・公証済みのmenu bar `.app`は将来対応です。これは権限設定と起動体験を最も
自然にしますが、Python依存をなくすための必須条件ではありません。standalone buildは
native libraryやpackage resourceの不足を発見しやすくするため、最初に展開形式で検証し、
その後one-file artifactへ進めます。

maintainerは、対象architectureのMac上で最初のstandalone prototypeをbuildし、
ユーザー単位の安定したpathへinstallできます。

```bash
./scripts/build-macos-binary.sh
./dist/macos/agent-console/agent-console --help
./scripts/package-macos-release.sh
./scripts/install-macos-binary.sh --force-link
agent-console --help
```

scriptはPSF由来のpermissive licenseであるcx_Freezeをversion固定し、一時的な`uv`
環境で利用します。cx_Freezeはapplicationのruntime dependencyにはなりません。出力は
未署名の開発用artifactであり、まだ公開releaseではありません。native extensionの
architectureはbuild環境に一致します。launcherが複数architectureを含んでいても、
cross-build済みまたはuniversal releaseとしては扱いません。
`package-macos-release.sh`は同梱native HID extensionからarchitectureを判定し、
`dist/releases`へversion付きZIPとSHA-256 checksumを生成します。Hostまたはfirmwareを
公開する前に[リリース手順](RELEASING.ja.md)を確認してください。

installerはruntime一式を
`~/Library/Application Support/Open Agent Deck/bin`へcopyし、
`~/.local/bin/agent-console`を作ります。`dist`をPATHへ追加しません。source installが
同じCLI pathを使っている場合だけ`--force-link`が必要で、以前のentryは
`~/.local/bin/agent-console.before-standalone`へ保存します。設定、log、Agent session、
project、worktreeは変更しません。配布形態を切り替えた後は
`agent-console service install --force`を再実行し、launchdへ安定pathを保存します。

デフォルトのホスト操作キーは次のとおりです。

| キー | 操作 |
| --- | --- |
| `F13`〜`F17` | Agent 1〜5を選択 |
| `Shift+F13` | 選択中AgentのDiffを表示 |
| `Shift+F14` | 選択中AgentのtmuxセッションへFocus |
| `Shift+F15` | セッション内のAgent画面へ戻る |
| `Shift+F16` | 選択中AgentのTerminalを開く／再利用 |
| `Ctrl+F17` | provider標準のモデル選択UIを開く |
| `Ctrl+F18` | provider標準の推論レベル選択UIを開く |
| `F20` | 権限注意時は承認、navigation mode中は選択中UI項目をEnterで確定 |
| `F19` | 権限注意時は拒否、navigation mode中はEscapeで戻る |
| `F18` | 明示的なナビゲーションモードを開始／終了 |

モデル／推論操作は隠れた設定を直接書き換えず、選択中providerの標準TUIを開きます。
wheelまたは矢印で移動し、F20で確定、F19で戻ります。Codexは`/model`を使い、
推論操作では現在のモデルを自動選択して推論レベル一覧へ進みます。Claude Codeは
`/model`と`/effort`を使います。選択中Agentのpaneが画面に見えている場合だけ
実行され、成功するとnavigation modeが自動的に有効になります。
同時に設定済みのTerminalまたはWezTermを前面へ移動するため、通常のwheel、矢印、
物理Escapeも表示中の選択UIへ届きます。

Focusはtmuxセッションへ移動して設定済みTerminal／WezTermを前面化しますが、
そのセッション内のウィンドウは変更しません。attached tmux clientが無い場合は、
設定済みterminalを自動で開いて選択AgentのAgent画面へ直接attachするため、先に
`agent-console open`を実行する必要はありません。
AgentはAgentを起動した先頭ウィンドウへ戻り、Terminalは固定名`terminal`の
ウィンドウを開くか再利用します。Escapeは割り当てず、Diffポップアップを閉じる
キーとしてそのまま通過させます。
Permission hookは注意状態だけを通知し、見えていないcommandを承認しません。
hookは即座に判断なしで終了するため、provider本来の完全な選択肢が表示されます。
選択中Agentが`NEEDS_APPROVAL`なら、F20は見えているUIへprovider固有の承認キー
（Codexは`y`、Claude CodeはEnter）、F19は拒否／キャンセルのEscapeを送ります。
複数選択肢ではF18でnavigation modeへ入り、wheel／矢印で移動し、F20でEnter、
F19でEscapeを送れます。F18をもう一度押すと終了します。権限注意状態でも
navigation modeでもなければF19/F20はterminal入力を送りません。カスタム設定では
`decision.confirm`、`decision.back`、`decision.mode.toggle`を任意のキーへ
割り当てられます。権限注意状態ではF20が緑、F19が赤、navigation modeではさらに
F18がアンバーです。

明示したtmuxセッションへ現在のターミナルを接続する診断コマンドもあります。

```bash
agent-console tmux attach agent-3
```

## 設定

パッケージには公開デフォルト設定が含まれます。編集可能な端末固有設定は次の
コマンドで作成・確認できます。

```bash
agent-console config init
agent-console config path
```

macOSでは、デフォルトで次の場所へ作成されます。

```text
~/Library/Application Support/Open Agent Deck/
├── agents.yaml
└── keymap.yaml
```

設定は次の優先順位で解決されます。

1. `--config-dir`
2. `AGENT_DECK_CONFIG_DIR`
3. 初期化済みの`Open Agent Deck`ユーザー設定
4. インストール済みツールに同梱されたデフォルト

`agent-console`というCLI名は変更しません。新しい`config init`は
`Open Agent Deck`directoryへ作成します。

既存のユーザー設定は同梱デフォルトへ自動マージされません。F18の判断モードを
利用するには、既存`keymap.yaml`の`controls:`へ次を追加してください。

```yaml
  decision_mode:
    key: F18
    action: decision.mode.toggle
    disconnected_behavior: no_op
    led:
      index: 19
      available_color: "#ffaa00"
      feedback_color: "#ffaa00"
      feedback_duration_ms: 300
```

`config init --force`は他の個人キーマップを上書きするため、移行には使わないで
ください。

macOSではF21〜F24が独立したファンクションキーではなく、通常のナビゲーション
キーへ変換される場合があります。実際の入力は次のコマンドで確認できます。

```bash
agent-console start --input keyboard --show-keycodes
```

## プロバイダーhook

ブリッジはlocalhostで公式hookを受信し、CodexとClaude Codeのイベントを共通の
Agent状態へ変換します。

```bash
agent-console start --input keyboard --hook-port 8765
```

Claude Codeは`agent-console claude hook --port 8765`、Codexは
`agent-console codex hook --port 8765`をglobal command hookとして
実行します。どちらもDeckがprovider起動時に渡す`AGENT_DECK_SLOT`から対象slotを決めます。
Codexは全設定sourceで一致したhookを実行するため、旧`--slot N` relayを残さず、
`/hooks`でuser、project、TOML、pluginの重複を確認してください。意図したdynamic
relayだけが有効なら、同じrepositoryの複数Codex Agentでもeventを分離できます。具体的な
`settings.json`／`hooks.json`設定例、
イベント対応表、PermissionRequestの安全なattention-only設計、セキュリティ上の制約は
[英語リファレンス](HOST_REFERENCE.md#claude-code-state-hooks)を参照してください。Hookは判断を
返さず、provider本来のUIを表示したままにします。

共通状態は`IDLE`、`RUNNING`、`COMPLETED`、`NEEDS_INPUT`、
`NEEDS_APPROVAL`、`ERROR`、`OFF`です。macOSでは別の状態から
`COMPLETED`へ遷移すると、デフォルトでシステムのGlass音を非同期再生します。

利用可能なCodex／Claude Code Hookの比較、構造化された選択肢、tmux上のスクロールを
分離する設計方針は[プロバイダーHook資料](PROVIDER_HOOKS.ja.md)を参照してください。

## アーキテクチャ

ホストブリッジには軽量なヘキサゴナルアーキテクチャを採用しています。
ドメインとアプリケーションコードは、キーボード、HID、tmux、Codex、Claudeの
実装に依存せず、それぞれの連携を交換可能なアダプターの内側に閉じています。
境界とロードマップの詳細は[設計書](AGENT_DECK_DESIGN.md)を参照してください。

## 開発

Python 3.13.9をpyenvで選択し、uvで環境を管理します。

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run python -m unittest discover -s tests
uv run agent-console simulate F15 Shift+F14
```

詳しい設計は[設計書](AGENT_DECK_DESIGN.md)、依存ライセンスの方針は
[依存ライセンスポリシー](DEPENDENCY_LICENSE_POLICY.md)を参照してください。

## ライセンス

このリポジトリのプロバイダー非依存Pythonホスト、同梱設定、プロトコル関連成果は
[Apache License 2.0](../LICENSE)で提供します。

QMK派生ファームウェアは、上流の著作権表示とライセンス表示を維持し、別の
`open-agent-deck-firmware`リポジトリでGPL-3.0-or-laterとして開発しています。
release artifactは同リポジトリから公開し、このPythonパッケージには同梱しません。
