"""Math palette examples and cursor-aware insertion templates."""
import json
import re
from dataclasses import dataclass


# «…» accepts a selection; ‹…› denotes another editable operand.
# The text between markers is used only in the tooltip example.
SLOT = re.compile(r"«[^»]*»|‹[^›]*›")


def fill_operands(literals, operands):
    """Join the template and locate the first empty operand in Python characters."""
    pieces = [literals[0]]
    length = len(literals[0])
    caret = None
    for value, tail in zip(operands, literals[1:], strict=True):
        if not value and caret is None:
            caret = length
        pieces.extend((value, tail))
        length += len(value) + len(tail)
    return "".join(pieces), length if caret is None else caret


@dataclass(frozen=True)
class Formula:
    label: str
    name: str
    pattern: str

    def example(self):
        return SLOT.sub(lambda match: match[0][1:-1], self.pattern)

    def insertion(self, selected="", *, after_base=False):
        pattern = self.pattern
        if re.match(r"«[^»]*»[\^_!']", pattern):
            if selected:
                selected = "(" + selected + ")"
            elif after_base:
                pattern = pattern[pattern.index("»") + 1:]
        if selected and pattern.startswith('"'):
            selected = json.dumps(selected, ensure_ascii=False)[1:-1]
        values = [selected if m[0].startswith("«") else "" for m in SLOT.finditer(pattern)]
        return fill_operands(SLOT.split(pattern), values)

    @property
    def tooltip(self):
        return f"{self.name}\n{self.example()}"


def symbols(rows):
    return [Formula(*row.split("|")) for row in rows.strip().splitlines()]


def matrix(rows, cols):
    row = ", ".join(["‹x›"] * cols)
    pattern = "mat(" + "; ".join([row] * rows) + ")"
    return Formula("行列", "行列", pattern.replace("‹x›", "«x»", 1))


CATEGORIES = {
    "基本": symbols("""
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
"""),
    "数式構造": symbols(r"""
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
a = b ↵|複数行|‹a› &= «b» \ ‹c› &= ‹d›
{ x + y|連立方程式|cases(‹x + y› &= «a», ‹x - y› &= ‹b›)
"""),
    "関数": [Formula(name, name, f"{name}(«x»)") for name in
             "sin cos tan arcsin arccos arctan sinh cosh tanh ln exp max min gcd lcm".split()]
            + [Formula(name, name, f'op("{name}")(«x»)') for name in ("arsinh", "arcosh", "artanh")]
            + symbols("""
log₁₀|常用対数|log_10(«x»)
logₐ|任意の底の対数|log_(‹a›)(«x»)
mod|剰余|«a» mod ‹b›
"""),
    "微分・積分": symbols("""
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
"""),
    "ベクトル・行列": symbols("""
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
"""),
    "集合・論理": [Formula(ch, name, ch) for ch, name in zip(
        "∈∉⊂⊆⊃⊇∪∩∖∅ℕℤℚℝℂ∀∃¬∧∨⇒⇔∴∵",
        "所属 非所属 真部分集合 部分集合 真上位集合 上位集合 和集合 積集合 差集合 空集合 自然数 整数 有理数 実数 複素数 全称 存在 否定 論理積 論理和 含意 同値 ゆえに なぜならば".split(), strict=True)],
    "ギリシャ文字": [],
    "装飾・その他": symbols("""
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
"""),
}

for lower, upper, name in zip("αβγδεζηθικλμνξοπρστυφχψω", "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ",
        "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega".split(), strict=True):
    CATEGORIES["ギリシャ文字"].extend((Formula(lower, name, name), Formula(upper, name.upper(), upper)))
for ch, name in zip("ϵϑϰϖϱςϕ", "epsilon theta kappa pi rho sigma phi".split(), strict=True):
    CATEGORIES["ギリシャ文字"].append(Formula(ch, name + " 異体字", ch))
