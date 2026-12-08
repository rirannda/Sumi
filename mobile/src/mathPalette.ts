export interface Formula {
  label: string;
  name: string;
  pattern: string;
}

const SLOT_RE = /«[^»]*»|‹[^›]*›/g;

export function formatExample(pattern: string): string {
  return pattern.replace(SLOT_RE, (m) => m.slice(1, -1));
}

export function computeInsertion(
  formula: Formula,
  selected = '',
  afterBase = false,
): { text: string; caretOffset: number } {
  let pattern = formula.pattern;
  let sel = selected;

  if (/^«[^»]*»[\^_!']/.test(pattern)) {
    if (sel) {
      sel = `(${sel})`;
    } else if (afterBase) {
      pattern = pattern.slice(pattern.indexOf('»') + 1);
    }
  }

  if (sel && pattern.startsWith('"')) {
    sel = JSON.stringify(sel).slice(1, -1);
  }

  const literals: string[] = [];
  const operands: string[] = [];
  let lastIndex = 0;

  for (const match of pattern.matchAll(SLOT_RE)) {
    const idx = match.index ?? 0;
    literals.push(pattern.slice(lastIndex, idx));
    operands.push(match[0].startsWith('«') ? sel : '');
    lastIndex = idx + match[0].length;
  }
  literals.push(pattern.slice(lastIndex));

  const pieces: string[] = [literals[0]];
  let length = literals[0].length;
  let caret: number | null = null;

  for (let i = 0; i < operands.length; i++) {
    const value = operands[i];
    const tail = literals[i + 1];
    if (!value && caret === null) {
      caret = length;
    }
    pieces.push(value, tail);
    length += value.length + tail.length;
  }

  return {
    text: pieces.join(''),
    caretOffset: caret === null ? length : caret,
  };
}

export function makeMatrixFormula(rows: number, cols: number): Formula {
  const r = Math.max(1, Math.min(8, rows));
  const c = Math.max(1, Math.min(8, cols));
  const row = Array.from({ length: c }, () => '‹x›').join(', ');
  const pattern = `mat(${Array.from({ length: r }, () => row).join('; ')})`.replace('‹x›', '«x»');
  return { label: `${r}×${c}`, name: `${r} 行 ${c} 列`, pattern };
}

function parseSymbols(rows: string): Formula[] {
  return rows
    .trim()
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [label, name, pattern] = line.split('|');
      return { label, name, pattern };
    });
}

const GREEK_LOWER = 'αβγδεζηθικλμνξοπρστυφχψω';
const GREEK_UPPER = 'ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ';
const GREEK_NAMES = [
  'alpha', 'beta', 'gamma', 'delta', 'epsilon', 'zeta', 'eta', 'theta',
  'iota', 'kappa', 'lambda', 'mu', 'nu', 'xi', 'omicron', 'pi',
  'rho', 'sigma', 'tau', 'upsilon', 'phi', 'chi', 'psi', 'omega',
];

const greekFormulas: Formula[] = [];
for (let i = 0; i < GREEK_NAMES.length; i++) {
  const name = GREEK_NAMES[i];
  greekFormulas.push(
    { label: GREEK_LOWER[i], name, pattern: name },
    { label: GREEK_UPPER[i], name: name.toUpperCase(), pattern: GREEK_UPPER[i] },
  );
}
const GREEK_VAR_CHARS = 'ϵϑϰϖϱςϕ';
const GREEK_VAR_NAMES = ['epsilon', 'theta', 'kappa', 'pi', 'rho', 'sigma', 'phi'];
for (let i = 0; i < GREEK_VAR_NAMES.length; i++) {
  greekFormulas.push({
    label: GREEK_VAR_CHARS[i],
    name: `${GREEK_VAR_NAMES[i]} 異体字`,
    pattern: GREEK_VAR_CHARS[i],
  });
}

const SET_CHARS = '∈∉⊂⊆⊃⊇∪∩∖∅ℕℤℚℝℂ∀∃¬∧∨⇒⇔∴∵';
const SET_NAMES = [
  '所属', '非所属', '真部分集合', '部分集合', '真上位集合', '上位集合',
  '和集合', '積集合', '差集合', '空集合', '自然数', '整数', '有理数',
  '実数', '複素数', '全称', '存在', '否定', '論理積', '論理和',
  '含意', '同値', 'ゆえに', 'なぜならば',
];

export const MATH_CATEGORIES: Record<string, Formula[]> = {
  '基本': parseSymbols(`
+|加算|+
−|減算|-
×|乗算|times
÷|除算|div
±|正負|plus.minus
∓|負正|minus.plus
=|等しい|=
≠|等しくない|!=
<|小なり|<
>|大なり|>
≤|以下|<=
≥|以上|>=
≈|近似|approx
≡|合同|equiv
∝|比例|prop
( )|丸括弧|(«x»)
[ ]|角括弧|[«x»]
{ }|波括弧|{«x»}
π|円周率|pi
∞|無限大|infinity
x!|階乗|«x»!
`),
  '数式構造': parseSymbols(`
ᵃ⁄ᵦ|分数|frac(«a», ‹b›)
aᵇ|累乗・上付き|«a»^(‹b›)
aᵢ|下付き|«a»_(‹i›)
√x|平方根|sqrt(«x»)
ⁿ√x|n 乗根|root(‹n›, «x»)
│x│|絶対値|abs(«x»)
‖x‖|ノルム|norm(«x»)
⌊x⌋|床関数|floor(«x»)
⌈x⌉|天井関数|ceil(«x»)
ⁿCₖ|二項係数|binom(«n», ‹k›)
{ f, g|場合分け|cases(«x» "if" ‹x >= 0›, ‹-x› "otherwise")
a = b ↵|複数行|‹a› &= «b» \\ ‹c› &= ‹d›
{ x + y|連立方程式|cases(‹x + y› &= «a», ‹x - y› &= ‹b›)
`),
  '関数': [
    ...'sin cos tan arcsin arccos arctan sinh cosh tanh ln exp max min gcd lcm'
      .split(' ')
      .map((name) => ({ label: name, name, pattern: `${name}(«x»)` })),
    ...['arsinh', 'arcosh', 'artanh'].map((name) => ({
      label: name,
      name,
      pattern: `op("${name}")(«x»)`,
    })),
    ...parseSymbols(`
log₁₀|常用対数|log_10(«x»)
logₐ|任意の底の対数|log_(‹a›)(«x»)
mod|剰余|«a» mod ‹b›
`),
  ],
  '微分・積分': parseSymbols(`
dy/dx|微分|frac(dif «y», dif ‹x›)
dⁿy/dxⁿ|高階微分|frac(dif^(‹n›) «y», dif ‹x›^(‹n›))
∂y/∂x|偏微分|frac(partial «y», partial ‹x›)
∂ⁿy/∂xⁿ|高階偏微分|frac(partial^(‹n›) «y», partial ‹x›^(‹n›))
f′|プライム|«f»'
∫|不定積分|integral «f(x)» dif ‹x›
∫ₐᵇ|定積分|integral_(‹a›)^(‹b›) «f(x)» dif ‹x›
∬|二重積分|∬ «f» dif ‹x› dif ‹y›
∭|三重積分|∭ «f» dif ‹x› dif ‹y› dif ‹z›
∮|周回積分|∮ «f» dif ‹z›
lim|極限|lim_(‹x› -> ‹a›) «f(x)»
lim⁺|右極限|lim_(‹x› -> ‹a›^+) «f(x)»
lim⁻|左極限|lim_(‹x› -> ‹a›^-) «f(x)»
∑|総和|sum_(‹i=1›)^(‹n›) «a_i»
∏|総乗|product_(‹i=1›)^(‹n›) «a_i»
∇|ナブラ|nabla
d|微分記号|dif
`),
  'ベクトル・行列': parseSymbols(`
(a b)|行ベクトル|mat(«a», ‹b›)
(a, b)ᵀ|列ベクトル|vec(«a», ‹b›)
2 × 2|2 行 2 列|mat(«a», ‹b›; ‹c›, ‹d›)
3 × 3|3 行 3 列|mat(«a», ‹b›, ‹c›; ‹d›, ‹e›, ‹f›; ‹g›, ‹h›, ‹i›)
det A|行列式|det(«A»)
a · b|内積|«a» dot ‹b›
a × b|外積|«a» times ‹b›
‖v‖|ノルム|norm(«v»)
Aᵀ|転置|«A»^top
A⁻¹|逆行列|«A»^(-1)
⊕|直和|⊕
⊗|テンソル積|⊗
tr A|トレース|op("tr")(«A»)
`),
  '集合・論理': Array.from(SET_CHARS).map((ch, i) => ({
    label: ch,
    name: SET_NAMES[i],
    pattern: ch,
  })),
  'ギリシャ文字': greekFormulas,
  '装飾・その他': parseSymbols(`
x̅|上線|overline(«x»)
x̲|下線|underline(«x»)
v⃗|ベクトル矢印|arrow(«v»)
x̂|ハット|hat(«x»)
x̃|チルダ|tilde(«x»)
ẋ|ドット|dot(«x»)
ẍ|二重ドット|dot.double(«x»)
⏞|上括弧|overbrace(«a + b», ‹n›)
⏟|下括弧|underbrace(«a + b», ‹n›)
→|右矢印|->
←|左矢印|<-
↔|両矢印|<->
↦|写像|↦
∥|平行|∥
⊥|垂直|⊥
∠|角度|∠
°|度|°
⋯|水平省略|dots.h
⋮|垂直省略|dots.v
⋱|斜め省略|dots.down
“abc”|テキスト|"«text»"
𝐀|太字|bold(«A»)
𝔸|黒板太字|bb(«A»)
𝒜|カリグラフィー|cal(«A»)
`),
};
