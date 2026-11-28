#import "theme.typ": code-font, code-size, colors

#let render-hl-block(raw-text, meta) = {
  // 1. Diffマーカーの事前除去と状態記録
  let raw-lines = raw-text.split("\n")
  let diff-states = ()
  let clean-lines = ()

  for line in raw-lines {
    if meta.is-diff {
      if line.starts-with("+") {
        diff-states.push("+")
        clean-lines.push(line.slice(1))
      } else if line.starts-with("-") {
        diff-states.push("-")
        clean-lines.push(line.slice(1))
      } else if line.starts-with(" ") {
        diff-states.push(" ")
        clean-lines.push(line.slice(1))
      } else {
        diff-states.push(none)
        clean-lines.push(line)
      }
    } else {
      diff-states.push(none)
      clean-lines.push(line)
    }
  }

  // 2. マーカーを除去した純粋なコードでraw要素を生成（ハイライトが完璧に効く）
  // block: false にすることで、lib.typのフック対象から外れ、無限ループを回避します
  let code-content = raw(
    clean-lines.join("\n"),
    block: false,
    lang: meta.lang,
  )

  // 行ごとのスタイル定義
  show raw.line: it => {
    let bg-color = none
    let marker = diff-states.at(it.number - 1, default: none)

    if meta.is-diff {
      if marker == "+" { bg-color = colors.diff-add } else if marker == "-" { bg-color = colors.diff-remove }
    }

    // 3. 行番号とDiffマーカーの自前描画
    let number-box = if meta.line-numbers {
      box(
        width: 1.5em,
        inset: (right: 6pt),
        align(right)[#text(fill: luma(150), size: 1em, str(it.number))],
      )
    }

    let marker-box = if meta.is-diff {
      box(width: 1.2em, align(center)[
        #if marker == "+" { text(fill: green.darken(20%), "+") } else if marker == "-" {
          text(fill: red.darken(20%), "-")
        }
      ])
    }

    // 行の描画（上下の隙間を消す代わりに、内側の余白(y)で自然な行高を確保）
    block(
      width: 100%,
      fill: bg-color,
      inset: (x: 10pt, y: 3pt), // 外側の余白を消す分、内側の左右余白(x)を広げる
      // it.body (コード本体) を text() で直接包み込んで、強制的にフォントを適用する
      stack(dir: ltr, number-box, marker-box, text(font: code-font, size: code-size, it.body)),
    )
  }

  // 全体の外枠とヘッダーの描画
  block(
    width: 100%,
    clip: true,
    radius: 6pt,
    stroke: 1pt + colors.border,
    fill: colors.background,
    {
      // ヘッダーの描画
      if meta.filename != none {
        block(
          width: 100%,
          fill: colors.header-bg,
          inset: (x: 10pt, y: 8pt),
          stroke: (bottom: 1pt + colors.border),
          [#text(font: "Hack Nerd Font", size: 10pt, "") #strong(meta.filename)],
        )
      }

      // コード部分の描画
      block(
        width: 100%,
        inset: (top: 8pt, bottom: 8pt, x: 0pt), // Diffの背景色を端まで届かせるため x: 0pt に変更
        {
          set par(spacing: 0pt)
          set block(spacing: 0pt)
          // 1. 行番号やDiff記号（通常のテキスト要素）への適用
          set text(font: code-font, size: code-size)
          code-content
          // 2. raw要素（コード本体）に対する強制上書き
          show raw: set text(font: code-font, size: code-size)
        },
      )
    },
  )
}
// インラインコード用のレンダリング関数
#let render-hl-inline(raw-inline) = {
  // インラインコードを box で囲んで背景色と角丸を付ける
  box(
    fill: colors.inline-bg,
    radius: 3pt,
    inset: (x: 3pt, top: 2pt, bottom: 5pt), // 左右に少し余白を持たせる
    // コードブロック同様、text() で包んでフォントを強制（日本語対応）
    text(font: code-font, size: code-size, raw-inline),
  )
}
