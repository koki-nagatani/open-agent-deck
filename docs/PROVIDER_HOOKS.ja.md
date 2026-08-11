# プロバイダーHookと物理操作

この資料はOpen Agent Deckに関係するCodex／Claude Codeの公式Hookを整理したものです。
プロバイダー仕様は本プロジェクトとは独立して変わるため、アダプターを拡張する際は
リンク先の公式資料を再確認してください。

最終確認日: 2026-08-09

## Hookが得意なこと

Hookは、セッション開始、ツール実行前、権限要求、ターン終了といった意味のある
ライフサイクルイベントを通知します。ターミナルの表示やキーマップが変わっても意味が
変わらないため、Agent状態や判断を扱う第一候補です。

Open Agent Deckは現在、Hookを次の用途に使っています。

- ライフサイクル状態（`IDLE`、`RUNNING`、`COMPLETED`、`ERROR`、`OFF`）
- 注意が必要な状態（`NEEDS_INPUT`、`NEEDS_APPROVAL`）
- provider本来のUIを維持するattention-onlyな`PermissionRequest`状態

プロバイダー共通の複数選択肢入力はまだ実装していません。

## Codex

Codexは現在command lifecycle hookを提供します。`agent-console codex hook`はJSON
標準入力を読み、イベント名だけをDeckのlocal listenerへ中継します。tool inputなどの
session情報は意図的に転送しません。
Deckは設定済みproviderを`AGENT_DECK_SLOT`付きで起動します。1つのglobal Codex
command hookがこの環境変数を読み取るため、同じrepository内の複数Codex Agentでも
slot別hookを作らずeventを分離できます。Codexはuser、project、TOML、pluginの全設定
sourceで一致したhookを実行します。旧Deck `--slot N` relayはすべて削除または無効化し、
`/hooks`で意図したdynamic Deck relayだけが残っていることを確認してください。

| 分類 | 公式イベント | 現在のDeckでの利用 |
| --- | --- | --- |
| セッション | `SessionStart`, `SessionEnd` | `IDLE`、`OFF` |
| プロンプトとツール | `UserPromptSubmit`, `PreToolUse`, `PostToolUse` | `RUNNING` |
| 判断 | `PermissionRequest` | `NEEDS_APPROVAL`、hookでは判断しない |
| ターンとAgent | `Stop`, `SubagentStart`, `SubagentStop` | `Stop`を`COMPLETED`へ変換 |
| コンテキスト | `PreCompact`, `PostCompact` | 未使用 |

現時点で実行されるhandlerはcommand形式だけです。同じイベントに一致したcommandは
並行実行される場合があり、非managed HookはCodexの`/hooks`で内容を確認して信頼する
必要があります。

`PermissionRequest`はallow／denyを返せますが、物理device上ではcommand、理由、
provider本来の全選択肢を表示できません。そのためDeckは判断を返さず、Codexの
標準UIを表示させます。内容を読んだ後だけ明示的navigation modeで操作します。現在公開
されているCodex Hookには、Claude Codeの`Elicitation`に相当する汎用的な構造化選択
イベントはありません。そのため、任意の選択肢をHookだけで操作できるとは扱いません。

公式資料:

- [Codex hooks](https://learn.chatgpt.com/docs/hooks)
- [Codex advanced configuration](https://developers.openai.com/codex/config-advanced)
- [Codex configuration reference](https://developers.openai.com/codex/config-reference)

## Claude Code

Claude Codeはcommand、HTTP、MCP tool、prompt、agent形式のHook handlerを提供しますが、
利用可能な形式はイベントごとに異なります。Open Agent Deckはlocalhostへ最小限の
event metadataを送るcommand relayを使い、Deckが渡す`AGENT_DECK_SLOT`で振り分けます。
固定slotのHTTP Hookにも互換性がありますが、複数Claude Agentを設定する前に置換します。
Claudeはuser、project、local、managed、pluginのHook sourceをmergeするため、`/hooks`で
確認し、重複する旧Deck relayをすべて削除または無効化します。

次の表はDeckに特に関係する公式イベントを整理したもので、Claude Codeの全イベント一覧
ではありません。完全かつ最新の一覧は公式資料を参照してください。

| 分類 | 関連する公式イベント | 現在のDeckでの利用 |
| --- | --- | --- |
| セッションと準備 | `SessionStart`, `Setup`, `SessionEnd` | `SessionEnd`を`OFF`へ変換。現在の設定では`SessionStart`を利用しない |
| プロンプトとターン | `UserPromptSubmit`, `UserPromptExpansion`, `Stop`, `StopFailure` | `UserPromptSubmit` → `RUNNING`、`Stop` → `COMPLETED`、`StopFailure` → `ERROR`。`UserPromptExpansion`は未使用 |
| ツール | `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `PostToolBatch` | 最初の3イベントを`RUNNING`へ変換。`PostToolBatch`は未使用 |
| 権限 | `PermissionRequest`, `PermissionDenied` | `PermissionRequest`を`NEEDS_APPROVAL`へ変換するが判断は返さない。`PermissionDenied`は未使用 |
| ユーザー入力 | `Elicitation`, `ElicitationResult`, `Notification` | Notificationは注意状態に利用可能。Elicitationは未実装 |
| Agentとタスク | `SubagentStart`, `SubagentStop`, `TeammateIdle`, `TaskCreated`, `TaskCompleted` | 未使用 |
| コンテキストと設定 | `PreCompact`, `PostCompact`, `ConfigChange`, `InstructionsLoaded`, `CwdChanged`, `FileChanged` | 未使用 |
| worktree | `WorktreeCreate`, `WorktreeRemove` | 未使用 |

物理的な選択肢操作に最も近い公式機能は`Elicitation`です。MCP serverがユーザー入力を
要求した際に発火し、`accept`、`decline`、`cancel`とフォーム値を返せます。将来の
Claudeアダプターでは、小さなenum形式の選択肢を「次へ／前へ／決定／キャンセル」に
割り当てられる可能性があります。ただし、要求schema、elicitation IDとmode、選択値、
キャンセルの意味を保持する必要があり、単純な二択承認として扱うことはできません。

Claude Codeの画面に現れるすべての対話リストが`Elicitation`を発生させるわけでは
ありません。公式イベントだけを意味操作に使い、ターミナル内だけのダイアログはUI操作
として分離します。

公式資料:

- [Claude Code hooks reference](https://code.claude.com/docs/en/hooks)
- [Claude Code hooks guide](https://code.claude.com/docs/en/hooks-guide)

## 選択肢とスクロール

選択肢とスクロールは、次の2種類のアダプターへ分けます。

```text
provider hook -> 意味のある要求 -> 選択／承認application port
encoder/key    -> navigation action -> tmux／terminal UI adapter
```

- **意味のある選択:** プロバイダーが選択肢を公開し、構造化レスポンスを受け付ける場合
  だけ利用します。Claude CodeのMCP Elicitationは候補ですが、Codexの現行Hookには
  同等機能がありません。
- **UI上の選択:** 次へ、前へ、決定、キャンセルを既知のterminal UIへ送ることは可能
  ですが、プロバイダー、version、keymapに依存します。domain動作ではなく任意の
  adapterとして実装します。
- **スクロール:** 上下／ページ上下はlifecycle hookではなくterminal navigationです。
  選択中tmux pane、または専用popup／pager adapterで実装します。

tmux paneへの無条件なキー送信は危険です。同じキーが、一覧のスクロール、カーソル移動、
プロンプト文字入力のいずれにもなり得ます。最初はDeck自身が開いたdiff／log popupだけを
対象にするのが安全です。プロバイダーTUIの操作には明示的なnavigation modeを設け、
adapter単位で検証します。

## 推奨ロードマップ

1. 上下、ページ上下、決定、キャンセルをプロバイダー共通navigation actionとして追加
2. 文脈が確定しているDeck管理のtmux popupで先に実装
3. 小さなenum選択肢を対象にClaude Code `Elicitation`を試作
4. Codexは判断内容をDeck側で完全に提示できるまでattention-onlyとし、見えない操作を承認せず、terminal表示の
   文字やpixel解析では代用しない
5. プロバイダーTUIへのキー送信は別機能として評価し、未対応画面やversionでは通常の
   keyboard操作へ戻せるようにする
