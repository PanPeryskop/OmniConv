GREEK = dict(zip(
    'alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega '
    'Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega'.split(),
    'αβγδϵεζηθϑικλμνξπϖρϱσςτυϕφχψωΓΔΘΛΞΠΣΥΦΨΩ',
))
LETTERS = {**GREEK, 'infty': '∞', 'partial': '∂', 'nabla': '∇', 'emptyset': '∅', 'varnothing': '∅', 'ell': 'ℓ', 'hbar': 'ℏ', 'Re': 'ℜ', 'Im': 'ℑ', 'imath': 'ı', 'jmath': 'ȷ', 'aleph': 'ℵ', 'angle': '∠'}
OPERATORS = {
    'cdot': '·', 'times': '×', 'div': '÷', 'pm': '±', 'mp': '∓', 'ast': '∗', 'star': '⋆', 'circ': '∘', 'bullet': '•', 'leq': '≤', 'le': '≤', 'leqslant': '≤', 'geq': '≥', 'ge': '≥', 'geqslant': '≥',
    'neq': '≠', 'ne': '≠', 'approx': '≈', 'equiv': '≡', 'sim': '∼', 'simeq': '≃', 'cong': '≅', 'propto': '∝', 'll': '≪', 'gg': '≫', 'in': '∈', 'notin': '∉', 'ni': '∋', 'subset': '⊂', 'supset': '⊃',
    'subseteq': '⊆', 'supseteq': '⊇', 'cup': '∪', 'cap': '∩', 'setminus': '∖', 'wedge': '∧', 'land': '∧', 'vee': '∨', 'lor': '∨', 'neg': '¬', 'lnot': '¬', 'forall': '∀', 'exists': '∃', 'to': '→',
    'rightarrow': '→', 'leftarrow': '←', 'gets': '←', 'leftrightarrow': '↔', 'Rightarrow': '⇒', 'implies': '⇒', 'Leftarrow': '⇐', 'Leftrightarrow': '⇔', 'iff': '⇔', 'mapsto': '↦', 'uparrow': '↑',
    'downarrow': '↓', 'ldots': '…', 'dots': '…', 'cdots': '⋯', 'vdots': '⋮', 'ddots': '⋱', 'mid': '|', 'vert': '|', 'parallel': '∥', 'perp': '⊥', 'oplus': '⊕', 'otimes': '⊗', 'therefore': '∴', 'because': '∵',
    'colon': ':', 'prime': '′', 'degree': '°', 'backslash': '\\', 'lbrace': '{', 'rbrace': '}', 'langle': '⟨', 'rangle': '⟩', 'lfloor': '⌊', 'rfloor': '⌋', 'lceil': '⌈', 'rceil': '⌉', 'lvert': '|', 'rvert': '|',
    'lVert': '‖', 'rVert': '‖', 'Vert': '‖', 'lbrack': '[', 'rbrack': ']',
}
BIG = {'sum': '∑', 'prod': '∏', 'coprod': '∐', 'int': '∫', 'iint': '∬', 'iiint': '∭', 'oint': '∮', 'bigcup': '⋃', 'bigcap': '⋂', 'bigvee': '⋁', 'bigwedge': '⋀', 'bigoplus': '⨁', 'bigotimes': '⨂'}
FUNCTIONS = {name: name for name in 'sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh coth log ln lg exp lim max min sup inf arg det dim ker gcd deg Pr'.split()} | {'argmax': 'argmax', 'argmin': 'argmin', 'tg': 'tg', 'ctg': 'ctg'}
UNDER = {'lim', 'max', 'min', 'sup', 'inf', 'argmax', 'argmin', 'gcd', 'det', 'Pr'}
ACCENTS = {'hat': '\u0302', 'widehat': '\u0302', 'tilde': '\u0303', 'widetilde': '\u0303', 'bar': '\u0305', 'overline': '\u0305', 'vec': '\u20d7', 'overrightarrow': '\u20d7', 'dot': '\u0307', 'ddot': '\u0308'}
TEXTS = {'text', 'textrm', 'textit', 'textbf', 'textnormal', 'textsf', 'texttt', 'mbox', 'hbox'}
STYLES = {'mathrm', 'mathit', 'mathbf', 'mathsf', 'mathtt', 'mathcal', 'mathbb', 'mathfrak', 'boldsymbol', 'bm', 'operatorname', 'rm', 'mathnormal'}
SPACES = {',': ' ', ';': ' ', ':': ' ', ' ': ' ', '!': '', 'quad': '  ', 'qquad': '    ', 'thinspace': ' ', 'medspace': ' ', 'thickspace': ' ', 'enspace': ' '}
IGNORED = {'displaystyle', 'textstyle', 'scriptstyle', 'limits', 'nolimits', 'nonumber', 'big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr', 'biggl', 'biggr', 'Biggl', 'Biggr', 'bigm', 'Bigm'}
FENCES = {'(': ')', '[': ']', '{': '}', '⟨': '⟩', '⌊': '⌋', '⌈': '⌉'}
MATRICES = {'matrix': ('', ''), 'pmatrix': ('(', ')'), 'bmatrix': ('[', ']'), 'vmatrix': ('|', '|'), 'Vmatrix': ('‖', '‖'), 'Bmatrix': ('{', '}'), 'cases': ('{', ''), 'aligned': ('', ''), 'align': ('', ''), 'align*': ('', ''), 'gathered': ('', ''), 'split': ('', ''), 'array': ('', '')}
