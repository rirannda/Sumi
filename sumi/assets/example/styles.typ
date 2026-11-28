#let folio(body) = text(font: "Libertinus Sans", size: 8pt, tracking: 1.6pt, fill: rgb("#597064"), body)
#let notebook(body) = {
  set page(paper: "a5", margin: (x: 16mm, y: 15mm), footer: context align(right, text(size: 8pt, fill: gray)[SUMI  /  #counter(page).display()] ))
  set text(lang: "ja", font: ("Libertinus Serif", "Noto Serif CJK JP", "Yu Mincho", "MS Mincho"), size: 10pt, fill: rgb("#293d35"))
  set par(leading: 0.85em)
  show heading.where(level: 1): set text(size: 25pt)
  show heading.where(level: 2): set text(size: 13pt)
  set table(stroke: 0.4pt + rgb("#b2beb5"), inset: 5pt)
  body
}
