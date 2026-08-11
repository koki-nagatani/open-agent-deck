# リリース手順

Open Agent Deckは、Host（Apache-2.0、現在`0.1.0`）とHandyman v2
firmware（GPL-3.0-or-later、現在`0.3.5`）を別々にversion管理します。
`-dev` repositoryからは公開せず、公開用Host／firmware repositoryへreview済みcommitを
反映し、cleanなtagからreleaseしてください。

## Host

1. Ruff、format、全unit test、`git diff --check`、wheel buildを実行します。
2. 対象architectureのMacで次を実行します。

   ```bash
   ./scripts/build-macos-binary.sh
   ./scripts/package-macos-release.sh
   cd dist/releases
   shasum -a 256 -c open-agent-deck-0.1.0-macos-arm64.zip.sha256
   ```

   package scriptはnative HID extensionからarchitectureを判定し、既存archiveを
   上書きせず、license一式を検査してversion付きZIPとchecksumを生成します。

3. ZIPを別directoryへ展開し、配布された状態の`./install.sh --force-link`から
   `setup`、`service start`、`doctor`、`open`まで確認します。
4. 可能なら新規macOS userでGatekeeper、Accessibility、launchd、Raw HID、tmux、
   Codex、Claude Code、再install／uninstallを確認します。
5. Host commitへ（例：`v0.1.0`）tagを付け、ZIPとchecksumを添付します。未署名・
   未公証であることをrelease noteへ明記します。

## Firmware

1. `./scripts/test.sh`と、`docs/BUILDING.md`記載の固定QMK/container buildを実行します。
2. 候補UF2を実機へflashし、protocol `1.5`、firmware `0.3.5`、capabilities
   `0x001f`、全key／encoder、Remap、Agent状態、承認／拒否、navigation LED、再接続、
   shutdown standbyを確認します。
3. UF2のsizeとSHA-256を記録し、firmware commitへ（例：`v0.3.5`）tagを付けて
   UF2とchecksumを添付します。対応するHost releaseを相互にlinkします。
4. GPL firmware sourceとbuild手順をbinaryと同時に利用可能にします。

## 公開直前

- 両worktreeがcleanで、remoteが公開用の非`-dev` repositoryを向いていること。
- READMEのlink、code、docs、artifact間でversion／protocolが一致すること。
- private path、credential、一時file、test artifact、旧製品名が残っていないこと。
- Host／firmwareそれぞれのLICENSEとNOTICEが配布物へ含まれること。
