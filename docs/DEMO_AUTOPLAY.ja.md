# Agentコンソール・オートプレイデモ

インストール・Setup済みのOpen Agent Deckで、CodexとClaude Codeを並べて操作する
デモです。GitHub連携やremote repositoryは使用しません。

## デモ内容

1. `~/agent-deck-demo/codex`でCodexをAgent 1として作成
2. Codex標準のモデル選択画面を開き、モデルと推論レベルを順に決定
3. Desktopへのmarker作成承認を要求し、`NEEDS_APPROVAL`表示後にDeckの承認操作を送信
4. `~/agent-deck-demo/claude`でClaude CodeをAgent 2として作成
5. Claude標準のモデル選択画面を操作し、簡単なPythonタスクを実行
6. Agent 1とAgent 2を切り替え

最初に操作用WezTerm windowを開き、そこで`cd`と`agent-console agent create`を1文字
ずつ入力します。文字はWezTerm paneへ直接送るため、日本語IMEが選択中でも英字として
入力されます。`cd`の完了後に短く停止してから`agent create`を入力します。その完了後
にF13／F14とShift+F14の実キーイベントを送り、操作用windowとは別のAgent windowを
開きます。Agentへの依頼文もAgent window上で1文字ずつ入力されます。

`agent create`はSlot登録とproviderのtmux起動を同時に行うCLIです。このため、デモでは
続けて`agent start`を実行せず、作成後のAgentをDeckのFocus操作で別windowへ表示します。
CodexはSetup済みのdefault provider、projectは現在directoryを使うため、最初の作成
commandは`agent-console agent create 1`だけです。Claude側だけ
`--provider claude`を指定します。

Codexのモデル選択は二段階です。モデルをF20で決定した後、続いて表示される推論レベル
でもカーソルを上下してF20で決定し、それからF18でnavigation modeを解除します。
固定時間では進めず、tmux画面に`Select Model and Effort`、続いて
`Select Reasoning Level`が実際に表示されたことを確認します。両方の表示が消えるまで
Agentへの依頼文は入力しないため、選択UIと通常プロンプトの操作がずれません。
インストール済みHostが`› /model`の補完候補で止まった場合は、その表示を検出してEnter
を送り、モデル選択画面を開いてから続行します。

操作用windowは、現在表示中のWezTerm workspaceへ作成します。非表示workspaceには
作成しません。Focus後はWezTermアプリだけでなく、Agentを表示する`tmux` windowへ
`AXRaise`を実行するため、操作用windowではなくAgent windowが手前に出ます。既存の
window位置は変更しません。

承認対象は、次の空marker fileの作成だけです。末尾のprocess IDは実行ごとに変わり
ます。

```text
/usr/bin/touch "$HOME/Desktop/open-agent-deck-approved-<PID>.txt"
```

## 事前条件

- `agent-console setup`が完了している
- background serviceが起動している
- Accessibilityが許可されている
- `agent-console`、`tmux`、`codex`、`claude`が`PATH`にある
- Agent Slot 1と2が空である
- providerのhookを`/hooks`画面でTrustできる
- 実行元とWezTermにmacOS Accessibilityが許可されている

スクリプトはprovider共通hookをインストールまたは再利用します。既存のAgent Slotを
停止・削除・上書きすることはありません。Slot 1または2が使用中なら、変更せずに終了
します。

デモ前にCodexとClaude Codeを一度ずつ起動し、認証と初回案内を完了しておくと安定
します。

## 実行

repository rootで実行します。

```bash
chmod +x scripts/demo-autoplay.sh
scripts/demo-autoplay.sh
```

providerの起動が遅い環境では、待機時間を延ばせます。

```bash
scripts/demo-autoplay.sh --startup-wait 10
```

Agentへの依頼文は、terminal上で入力過程が見えるように1文字ずつ送ります。撮影時に
さらにゆっくり見せる場合：

```bash
scripts/demo-autoplay.sh --typing-delay 0.01
```

デモ用directoryを変える場合：

```bash
scripts/demo-autoplay.sh --root "$HOME/Desktop/agent-deck-demo"
```

スクリプトはSystem Eventsから実際のF13〜F20キーイベントを発生させ、起動中のBridge
へ入力します。`agent-console simulate`はlocal診断用で、background serviceやtmuxを
操作しないため使用しません。依頼文の送信後はprovider hookからBridgeへ状態が届き、
物理デバイスのAgent LEDが実行中、承認待ち、完了などへ変化します。

Codexの承認待ちは5秒間表示した後、最大15秒間F20を再送します。最初の5秒間は承認
操作を送らないため、provider UIと物理デバイスの`NEEDS_APPROVAL`表示を撮影できます。
Bridgeは選択中Agentが`NEEDS_APPROVAL`、またはnavigation modeのときだけF20を
terminalへ送るため、通常の
プロンプトへF20が入力されることはありません。providerの応答が15秒を超えた場合は
承認操作を行わず、次のデモへ進みます。承認markerが作成された場合は15秒を待ち切らず、
検出後すぐClaude Agentの作成へ進みます。

Claude taskでは、ファイル作成とshell実行などでpermission requestが複数回続く場合が
あります。task送信後の最大15秒間は0.5秒ごとにF20を試し、Bridgeが
`NEEDS_APPROVAL`としている確認だけを順番に承認します。Claude画面にtask完了表示が
出た場合は15秒を待ち切らず、検出後すぐAgent切り替えへ進みます。

## デモ後

Agentは比較や再操作のため、起動したまま残します。確認後に明示的に停止・解除します。

```bash
agent-console agent stop 1
agent-console agent remove 1
agent-console agent stop 2
agent-console agent remove 2
```

`agent remove`はデモ用directoryを削除しません。不要になったファイルは内容を確認して
から別途削除してください。Desktopに作成した`open-agent-deck-approved-<PID>.txt`も
自動削除しません。
