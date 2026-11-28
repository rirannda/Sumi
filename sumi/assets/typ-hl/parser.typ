// lang文字列を解析して辞書を返す
#let parse-lang-string(lang-str) = {
  // langが未指定の場合はデフォルト値を返す
  if lang-str == none {
    return (lang: none, filename: none, is-diff: false, line-numbers: true, highlights: none)
  }

  // 例: "diff_js:index.js {2,5-7}" にマッチする正規表現
  // 1: diff_の有無, 2: 言語名, 3: ファイル名, 4: ハイライト行
  // ブレースの手前のスペースを任意にし、柔軟にマッチングできるように修正
  let pattern = regex("^(diff_)?([a-zA-Z0-9_-]+)?(?:[:]([^ {]+))?(?:[ ]?[{](.+)[}])?$")
  let match = lang-str.match(pattern)

  if match == none {
    return (lang: lang-str, filename: none, is-diff: false, line-numbers: true, highlights: none)
  }

  let captures = match.captures
  let is-diff = captures.at(0) == "diff_"
  let lang = captures.at(1)
  let filename = captures.at(2)
  let brace-content = captures.at(3)

  // ブレース内のオプション解析
  let line-numbers = true
  let highlights = none

  if brace-content != none {
    // "noln" という文字列が含まれていれば行番号を判定フラグを false にする
    if brace-content.contains("noln") {
      line-numbers = false
    }
    highlights = brace-content // 将来の行ハイライト拡張用に残す
  }
  return (
    lang: lang,
    filename: filename,
    is-diff: is-diff,
    line-numbers: line-numbers,
    highlights: highlights,
  )
}
