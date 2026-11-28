#import "parser.typ": parse-lang-string
#import "renderer.typ": render-hl-block, render-hl-inline

// 「コードブロックの中にいるか」を管理する状態を定義 (デフォルトは false)
#let _hl-in-block = state("hl-in-block", false)


#let hl-init(body) = {
  set raw(syntaxes: "syntaxes/PowerShell.sublime-syntax")
  // 1. --- インラインコード (block: false) に対する設定 ---
  show raw.where(block: false): it => context {
    // 状態をチェックする
    if not _hl-in-block.get() and not it.text.contains("\n") {
      // コードブロック外で、かつ1行のみなら、インライン背景を付ける
      render-hl-inline(it)
    } else {
      // コードブロック内、または改行がある場合は、そのまま Typst にレンダリングさせる
      it
    }
  }

  // block: true (```で囲まれたブロック) のみを対象にする
  show raw.where(block: true): it => {
    let lang-str = it.lang
    let raw-text = it.text

    // --- Typstパーサーの挙動を吸収する処理 ---
    // langが "js" で、本文の1行目が ":index.js" のように解釈されてしまう現象を修復する
    if lang-str != none {
      let lines = raw-text.split("\n")
      if lines.len() > 0 {
        let first-line = lines.first()
        // 1行目が ":" または "{" で始まる場合、言語指定の続きとみなして結合する
        if first-line.starts-with(":") or first-line.starts-with("{") {
          lang-str = lang-str + first-line
          raw-text = lines.slice(1).join("\n") // 1行目（メタデータ）を削除した本文
        }
      }
    }

    // 1. 修復した文字列でメタデータをパース
    let meta = parse-lang-string(lang-str)

    // 2. 状態を制御してレンダリング
    // 描画のスコープ内でのみ状態を true にし、終わったら false に戻す
    context (
      _hl-in-block.update(true) + render-hl-block(raw-text, meta) + _hl-in-block.update(false)
    )
  }

  body
}
