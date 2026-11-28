# Sumi

Windows・Linux 用の日本語 Typst デスクトップエディターです。Qt 6 のウィンドウで、左のファイルツリー、中央の原稿、右の PDF プレビューを並べて編集できます。境界をドラッグして各ペインの幅を変更できます。

## 起動

配布用アーカイブを展開し、Windows は `Sumi/Sumi.exe`、Linux は `Sumi/Sumi` を起動します。実行ファイルと隣の `_internal` フォルダーは同じ場所に置いてください。アーカイブは GitHub Actions の **Desktop builds** が各 OS 上で作成します。

ソースから実行する場合は Python 3.11 以上の 64 ビット版を使用します。以下は Python 3.12 の例です。

**Windows（PowerShell）**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m sumi
```

**Linux**

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python -m sumi
```

引数にプロジェクトフォルダーまたは `.typ` ファイルを渡して起動できます。初回はアプリのデータディレクトリに、自由に編集できる「Field Notes」を作成します。次回は前回のプロジェクトを開きます。Linux の日本語組版には Noto CJK フォントを推奨します。Ubuntu 24.04 の最小構成では `libegl1 libxcb-cursor0 libxkbcommon-x11-0 fonts-noto-cjk` を追加してください。

## 編集

| 操作 | 使い方 |
| --- | --- |
| プロジェクトを開く | **ファイル → フォルダーを開く**。ツリーで原稿を選ぶと、そのファイルの組版結果を表示します。右クリックからファイル・フォルダーの作成、名前の変更ができます。 |
| ソースを編集 | Typst 構文を色分けし、組み込み関数・数式記号を入力補完します。`Ctrl+Space` で候補を表示します。アウトラインで見出しへ移動できます。 |
| 数式を作成 | **挿入 → 数式**（`Alt+M`）。構造を選び、分子・分母などの欄に入力します。記号ボタンや Typst 欄も使えます。「文書に反映」で通常の `$…$` を挿入します。 |
| 数式を再編集 | 数式を選択して右クリックし、**数式を GUI で編集**。分数・根号などは対応する入力欄に復元します。任意の式は Typst 欄で編集できます。ダイアログのプレビューは単独の式を組版するため、文書内で定義した変数は文書側のプレビューで確認してください。 |
| 表を作成 | **挿入 → 表**（`Alt+T`）で行列数を指定し、セルに入力すると `#table(...)` を生成します。 |
| 画像を貼り付け | 原稿内で `Ctrl+V`。クリップボードの画像を原稿と同じ階層の `assets/` に PNG として保存し、相対パスの `#image(...)` を挿入します。 |
| 保存とプレビュー | 入力後にバックグラウンドで組版します。フォーカスを外すか `Ctrl+S` で整形・保存・再コンパイルします。エラー時には診断と直前の正常なプレビューを表示します。`F5` でも更新できます。 |
| PDF 出力 | 右上の **PDF 書き出し**（`Ctrl+Shift+E`）で、現在の原稿から PDF を作成します。 |

**編集 → 環境設定**（`Ctrl+,`）でフォント、文字サイズ、行番号、折り返し、タブ幅、インデント、補完、配色、プレビューの待機時間と倍率、自動保存、保存時の整形・行幅・コンパイルを変更できます。

## typ-hl

新規ファイルのダイアログで **typ-hl を導入する** を選ぶと、プロジェクト直下にライブラリをコピーし、原稿に import と show ルールを追加します。既存のテーマはそのまま利用します。**文書 → typ-hl テーマ設定** から配色、コードフォント、文字サイズを変更できます。変更先はプロジェクトの `typ-hl/theme.typ` です。

同梱元は [rirannda/typ-hl](https://github.com/rirannda/typ-hl/tree/78a5eaa8ac2ad1a0fdb7dde3ede6fbfd46e99dd7) です。ライセンスはライブラリおよび構文定義とともに同梱しています。

## テストと配布ビルド

仮想環境で次を実行します。テストは Qt のオフスクリーンモードでも実行できます。

```sh
python -m unittest discover -s tests -v
python -m pip install pyinstaller==6.22.3
python -m PyInstaller --noconfirm Sumi.spec
```

実行ファイルは `dist/Sumi/` 以下に生成されます。Windows 用は Windows、Linux 用は Linux でビルドします。CI の対象はどちらも x64 です。

UI は PySide6 の Qt Widgets、PDF 表示は Qt PDF、コンパイルはネイティブ Typst バインディングを使用します。整形にはローカルに同梱した Typstyle の dprint プラグインを使います。エディターとサンプルの動作にネットワーク接続は不要です。原稿が Typst Universe の未取得パッケージを参照する場合は、Typst がそのパッケージを取得します。
