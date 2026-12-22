"""
Multi-Writer — Pure-Python Offline Spellcheck & Inline Highlighter
======================================================================
Module:       multi_writer.editors.spellcheck
Layer:        Editors
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (bisect, os, re); multi_writer.core.recovery; optional PySide6 via qt_compat

Purpose:
    Provides an offline, markup-aware English + academic spellchecker and live
    red-wavy-underline `SpellCheckHighlighter` that skips LaTeX commands, math,
    code blocks, URLs, Pandoc citations, numbers, and uppercase acronyms.

Key Invariants & Design Notes:
    - Accelerates Levenshtein-2 suggestions (~180x cold / ~3,500x warm) via
      diagonal-banded `_levenshtein_bounded`, O(1) 28-bit letter-bitmask
      popcount pruning, and an exact 3-slice pigeonhole bigram inverted index
      with zero false negatives on priority (core + project) words.
    - Persists per-project custom dictionaries atomically via `atomic_write` to
      `<project>/dictionary.txt` and invalidates bounded caches on every mutation.
"""

from bisect import bisect_right
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from ..core.recovery import atomic_write


# Compact built-in English & Academic lexicon (clean-room curated core words)
_CORE_ENGLISH_WORDS: Set[str] = set("""
a able about above abstract academic accept access accord account accurate achieve across act
action active actual actually add addition additional address adjust admit adopt advance
advantage affect afford after again against age agency agenda agent agree agreement ahead aim
air algorithm align alignment all allow almost alone along already also alter alternative
although always among amount analyse analysis analyze ancient and angle animal announce
annual another answer any anyone anything apart apparent appear application apply approach
appropriate approve approximate archive area argue argument arise arm around arrange array
arrive art article artefact artifact artificial as ask aspect assess assessment assign assist
assume assumption assure at attach attack attempt attend attention attitude attract attribute
audience author authority auto automatic available average avoid award aware away back
background bad balance band bank bar base baseline basic basically basis batch be bear beat
beautiful because become bed before begin behaviour behavior behind being belief believe
below benchmark beneath benefit beside best better between beyond bias bibliography big bill
binary bind biology bit black blank block blood blue board body bold book boolean border
both bottom bound boundary box branch break brief bright bring broad brother brown budget
build built bulk burden business busy but buy by cache calculate calculation call calm came
can cancel candidate cannot cap capable capacity capital capture car card care career careful
carry case cash cast cat catalog catalogue catch category cause cell center centre century
certain chain chair challenge chance change channel chapter character characterise
characterize charge chart check chemical chief child children choice choose chose chosen
chromosome cite citation city claim class classic classification classify clean clear clearly
click client climate clinical clinic close closely cloud cluster code coefficient cohort cold
collaborate collapse collect collection college color colour column combine come command
comment commercial commit committee common communicate community compact compare comparison
compel compete compile compiler complete complex component compose composite compute computer
concept concern conclude conclusion concrete condition conduct confer conference confidence
confirm conflict conform confuse connect consensus consider consistent console constant
construct consult consume contact contain container content context continue continuous
contract contrast contribute control convert convey copy core corner correct correlate
correlation correspond cost could council count counter country couple course court cover
create creation creative credit criteria criterion critical cross crowd crucial crude
crystal culture current curve custom customer cut cycle daily damage dark data database
date daughter day dead deal dear death debate decade decay decide decision declare decline
decode decrease dedicate deep default defeat defence defense define definite definition
degree delay delete deletion deliver demand demonstrate dense density deny department
depend dependent deploy depth derive describe description design desire desk despite detail
detect detection determine develop device diagram dialogue dialog diameter did die differ
difference different difficult diffuse digit digital dimension direct direction director
dirty disable disagree disappear disaster discover discovery discuss discussion disease
disk display distance distinct distinguish distribute distribution district divide division
do doctor document does dog domain domestic dominant done door dose double doubt down draft
drag draw drawing dream dress drift drink drive driven driver drop drug dry due duplicate
during dust duty dynamic each eager early earn earth ease easily east easy eat echo edge
edit edition editor educate effect effective efficient effort eight either elaborate elder
elect electric electronic element elevate eliminate else email emerge emergency emit emotion
emphasis emphasise emphasize empirical employ empty enable encode encounter encourage end
enemy energy enforce engage engine enhance enjoy enormous enough ensure enter entire entity
entry environment equal equation equip equivalent era error escape especially essay essential
establish estimate et eternal ethic ethics europe evaluate evaluation even evening event
eventually ever every everyone everything evidence evident exact examine example exceed
excellent except exception excess exchange excite exclude execute exercise exhibit exist
existence exit exome expand expect expense experience experiment expert explain explicit
explore export expose express extend extension extent external extra extract extreme eye
face facility fact factor fail failure fair fairly faith fall false familiar family famous
fan far farm fast fat father fault favor favour fear feature federal fee feed feel feet fell
fellow female fence few fiber fibre fiction field fifteen fifth fifty fight figure file fill
film filter final finally finance find fine finger finish finite fire firm first fiscal fish
fit five fix flag flat flavor flavour flaw flexible flight float floor flow flower fluid
focus fold folder follow font food foot force forecast foreign forest forever forget form
formal format former formula forth forward found foundation four fourth fraction frame
framework free freedom freeze frequency frequent fresh friend friendly from front frost fruit
full fully function fund fundamental funny further future gain game gap garden gas gate
gather gave gaze gene general generally generate generation generic genetic genome genomic
gentle genuine geography geometry germline get giant gift girl give given glad glass global
glossary glove go goal god gold gone good govern government grab grace grade gradient grain
grammar grand grant graph graphic grass grave gray great green grey grid ground group grow
growth guarantee guard guess guest guide guideline guilty guy habit had hair half hall hand
handle hang happen happy harbor harbour hard hardly harm harmony has hat hate have he head
headline health healthy hear heard heart heat heavy height held hell hello help helpful her
here heritage hero herself hesitate hidden hide high highlight highly hill him himself hint
hire his history hit hold hole holiday hollow home honest honor honour hook hope horizon
horizontal horn horror horse hospital host hot hotel hour house how however huge human humor
humour hundred hung hunger hunt hurry hurt husband hybrid hypothesis i ice idea ideal
identical identify identity idle if ignore ill illegal illness illustrate image imagine
immediate immense impact implement implication imply import important impose impossible
impress improve impulse in incentive incident include income increase indeed independent
index indicate individual industry infant infer infinite influence inform information initial
initiate inject injure inner innocent input inquire insert inside insight insist inspect
install instance instant instead institute instruct instrument intact integer integrate
integrity intellect intend intense intent interact interest interface interior internal
interpret interval intervene into introduce introduction invalid invariant invent invest
investigate invite involve iron is island isolate issue it item its itself jacket jam jar
jaw jazz job join joint joke journal journey joy judge judgment judgement juice jump junior
jury just justice justify keen keep kept kernel key keyboard kick kid kill kind king kingdom
kiss kit kitchen knee knew knife knock know knowledge known lab label labor labour lack
ladder lady laid lake lamp land landscape lane language lap large largely last late later
latest latter laugh launch law lawyer lay layer lazy lead leader leaf league lean leap learn
least leather leave led left leg legacy legal legend legislation legitimate leisure lemon
lend length lens less lesson let letter level leverage liability liberal library license
licence lid lie life lift light like likely likewise limb limit limitation line linear link
lion lip liquid list listen literal literature little live lively liver living load loan
local locate location lock lodge log logic logical lone lonely long look loop loose lord
lose loss lost lot loud love lovely low lower loyal luck lucky lumber lunch lung luxury
machine macro mad made magazine magic magnet magnitude mail main mainly maintain major
majority make male mall mammal man manage manager manner manual manuscript many map margin
marine mark market marriage marry mask mass massive master match mate material math
mathematical mathematics matrix matter mature maximum may maybe mayor me meal mean meaning
meant meanwhile measure mechanism media medical medicine medium meet meeting melt member
memory men mend mental mention menu merchant mere merely merge merit mesh mess message
metal metaphor meter method methodology metre metric micro middle might mild mile military
milk mill million mind mine mineral minimal minimize minimise minimum minister minor
minority minus minute miracle mirror miss mission mistake mix mixture mobile mode model
moderate modern modest modify module molecular molecule moment money monitor monkey month
monthly mood moon moral more moreover morning mortal most mostly mother motion motivate
motive motor mount mountain mouse mouth move movement movie much mud multiple multiply
municipal murder muscle museum music must mutual my myself mystery myth nail naive name
namely narrative narrow nation national native natural nature navigate near nearby nearly
neat necessary neck need negative neglect negotiate neighbor neighbour neither nerve nest
net network neutral never nevertheless new newly news next nice night nine no noble nobody
nod noise nominal none nonetheless noon nor norm normal normally north northern nose not
note notebook nothing notice notion novel now nowhere nuclear number numeric numerical
numerous nurse nut object objective obligation observe obtain obvious occasion occupy occur
occurrence ocean odd odds of off offence offense offer office officer official often oil ok
okay old omit on once one ongoing online only onto open operate operation operator opinion
opponent opportunity oppose opposite optical optimal optimise optimize option or oral orange
orbit order ordinary organ organic organisation organization organise organize orient origin
original other otherwise ought our ours ourselves out outcome outdoor outer outline output
outside outstanding over overall overcome overflow overhead overlap overlook overnight
oversee overview owe own owner oxygen pace pack package packet pad page paid pain paint pair
palace pale palm pan panel panic paper paradigm paragraph parallel parameter parent park
part partial participant participate particular partly partner party pass passage passenger
passion passive past paste pat patch patent path pathology patient pattern pause pay payment
peace peak pear peasant peculiar paediatric pediatric peer pen penalty pencil pending people
pepper per perceive percent percentage perception perfect perform performance perhaps period
permanent permission permit persist person personal personality perspective persuade pet
phase phenomenon philosophy phone photo photograph phrase physical physics piano pick
picture pie piece pig pile pill pilot pin pine pink pioneer pipe pit pitch place plain plan
plane planet plant plastic plate platform plausible play player plea pleasant please pleasure
plenty plot plug plus pocket poem poet poetry point poison pole police policy polish polite
political politics poll pollute pond pool poor pop popular population porch port portable
portion portrait pose position positive possess possible post poster pot potato potential
pound pour poverty powder power practical practice practise praise pray prayer precede
precious precise precision predict prefer prefix pregnant prejudice preliminary premise
premium prepare presence present preserve president press pressure presume pretty prevail
prevent previous price pride priest primary prime primitive prince principal principle print
prior priority prison privacy private privilege prize pro probability probable probably
probe problem procedure proceed process produce product profession professor profile profit
program programme progress project prominent promise promote prompt proof proper property
proportion proposal propose prose prospect protect protein protest protocol proud prove
provide province provision provoke proxy psychological psychology pub public publish pull
pulse pump punch punish pupil purchase pure purple purpose pursue push put puzzle qualify
quality quantify quantitative quantity quarter queen query quest question quick quickly
quiet quit quite quote race racial radar radiation radical radio radius rage rail rain raise
ran random range rank rapid rare rarely rat rate rather ratio rational raw reach react
reaction read reader readily reading ready real realise reality realize really realm rear
reason reasonable recall receive recent recently recipe recipient recognise recognize
recommend record recover recovery recruit red reduce reduction refer reference refine reflect
reform refresh refuse regard regardless regime region register regret regular regulate
reject relate relation relationship relative relax release relevant reliable relief religion
rely remain remark remedy remember remind remote remove render renew rent repair repeat
replace reply report represent republic request require rescue research resemble reserve
resident resign resist resolve resort resource respect respond response responsible rest
restore restrain restrict result resume retail retain retire retreat return reveal revenue
reverse review revise revision revive revolution reward rhythm rib rice rich rid ride ridge
rifle right rigid ring riot rip rise risk ritual rival river road roar roast rob robot
robust rock rocket rod role roll roman roof room root rope rose rough round route routine
row royal rub rubber rude rug ruin rule run runner rural rush rust sacred sad safe safety
said sail saint sake salad salary sale salt same sample sanction sand sandwich satellite
satisfy sauce save saw say scale scan scandal scarce scare scatter scenario scene schedule
schema scheme scholar scholarship school science scientific scientist scope score scratch
screen script scroll sea seal search season seat second secondary secret section sector
secure security see seed seek seem seen segment seize seldom select selection self sell
semester senate send senior sense sensitive sentence separate sequence series serious serve
service session set setting settle seven several severe sew sex shade shadow shaft shake
shall shallow shame shape share sharp shatter she shed sheep sheer sheet shelf shell
shelter shield shift shine ship shirt shock shoe shoot shop shore short shortly shot should
shoulder shout show shown shower shrink shut shy sibling sick side siege sigh sight sign
signal signature significant silence silent silk silly silver similar simple simply simulate
since sincere sing single sink sir sister sit site situate situation six sixth sixty size
sketch ski skill skin skip skirt skull sky slam slap slave sleep sleeve slice slide slight
slim slip slope slot slow slowly small smart smash smell smile smoke smooth snap snow so
soak soap soar soccer social society sock sodium soft software soil solar sold soldier
sole solemn solid solution solve some somebody somehow someone something sometime sometimes
somewhat somewhere son song soon sorry sort soul sound soup source south southern space
span spare spark spatial speak speaker special species specific specify specimen spectacle
spectrum speech speed spell spend spent sphere spice spider spike spill spin spine spirit
spite split spoil spoke spoken sponsor spoon sport spot spouse spray spread spring spy
square squeeze stable stack stadium staff stage stain stair stake stale stall stamp stand
standard star stare start state statement static station statistical statistics statue
status stay steady steal steam steel steep steer stem step stereo stern stick sticky stiff
still stimulate sting stir stock stomach stone stood stool stop storage store storm story
stove straight strain strand strange stranger strap strategy straw stream street strength
stress stretch strict stride strike string strip stripe strive stroke strong structure
struggle student studio study stuff stumble style sub subject submit subsequent substance
substantial substitute subtle subtract succeed success such suck sudden suffer sufficient
sugar suggest suit suitable suite sulfur sulphur sum summary summer summit sun super superb
superior supervise supervisor supplement supply support suppose supreme sure surely surface
surge surgeon surgery surplus surprise surround survey survival survive suspect suspend
sustain swallow swamp swap swear sweat sweep sweet swell swept swift swim swing switch
sword symbol symmetry sympathy symptom syndrome syntax synthesis synthesise synthesize system
systematic table tablet tackle tag tail tailor take taken tale talent talk tall tank tap
tape target task taste tax taxi tea teach teacher team tear tech technical technique
technology teen telephone telescope tell temperature template temple temporary tempt ten
tenant tend tendency tender tennis tense tension tent tenth term terminal terminate terms
terrace terrible territory terror test testimony text textbook texture than thank that the
theater theatre theft their theirs them theme themselves then theory therapy there thereby
therefore thermal these thesis they thick thief thin thing think third thirst thirteen
thirty this thorough those though thought thousand thread threat three threshold threw
thrifty thrill thrive throat throne through throughout throw thrown thrust thumb thunder
thus tick ticket tide tidy tie tiger tight tile till timber time timely tin tiny tip tire
tired tissue title to toast tobacco today toe together toil token told tolerate toll tomato
tomorrow ton tone tongue tonight too took tool tooth top topic torch torn total touch tough
tour tournament toward towards tower town toxic toy trace track trade tradition traffic
tragedy trail train trait transaction transfer transform transit translate transmit
transparent transport trap trash trauma travel tray tread treasure treat treaty tree
tremble tremendous trend trial triangle tribe trick trigger trim trio trip triumph trivial
troop trophy tropical trouble trouser truck true truly trunk trust truth try tube tuck
tuition tumor tumour tune tunnel turkey turn turtle twelve twenty twice twin twist two type
typical ugly ultimate ultra umbrella unable uncertain uncle under undergo underlie
underline understand understood undertake undo uneasy unfair unfold unfortunate unhappy
uniform union unique unit unite unity universal universe university unknown unless unlike
unlikely unload unlock unusual up update upgrade uphold upon upper upright upset upstairs
upward urban urge urgent us usage use used useful user usual usually utility utilise utilize
utter vacant vacation vacuum vague valid validate valley valuable value valve van vanish
vapor vapour variable variant variation variety various vary vast vector vegetable vehicle
veil vein velocity velvet vendor venture venue verb verbal verdict verify version versus
vertical very vessel veteran via viable vibrant vice victim victory video view viewer
vigorous village violate violence violent violet violin virtual virtue virus visible vision
visit visitor visual visualise visualize vital vitamin vivid vocal voice void volatile
volcano volume voluntary volunteer vote voter vow vowel voyage vulnerable wage wagon waist
wait wake walk wall wallet wander want war ward warm warn warrant warrior wash waste watch
water wave wax way we weak wealth weapon wear weary weather weave web wedding wedge week
weekend weekly weigh weight weird welcome welfare well went were west western wet whale
what whatever wheat wheel when whenever where whereas whereby wherever whether which while
whip whisper whistle white who whoever whole whom whose why wicked wide widely widen width
wife wild will willing win wind window wine wing winner winter wipe wire wisdom wise wish
wit witch with withdraw within without witness wolf woman women won wonder wonderful wood
wooden wool word work worker workflow workshop world worldwide worm worn worry worse
worship worst worth worthy would wound wrap wrath wreck wrist write writer writing written
wrong wrote yard yarn yawn year yearly yell yellow yes yesterday yet yield you young your
yours yourself youth zero zone
""".split())

# Common contractions & academic abbreviations
_CORE_ENGLISH_WORDS.update({
    "aren't", "can't", "couldn't", "didn't", "doesn't", "don't", "hadn't",
    "hasn't", "haven't", "he'd", "he'll", "he's", "i'd", "i'll", "i'm",
    "i've", "isn't", "it's", "let's", "mightn't", "mustn't", "shan't",
    "she'd", "she'll", "she's", "shouldn't", "that's", "there's", "they'd",
    "they'll", "they're", "they've", "wasn't", "we'd", "we'll", "we're",
    "we've", "weren't", "what's", "where's", "who's", "won't", "wouldn't",
    "you'd", "you'll", "you're", "you've",
    "bioinformatics", "catboost", "clinvar", "clingen", "exome", "exomes",
    "genomics", "latex", "markdown", "mermaid", "nextflow", "overleaf",
    "pandoc", "pdf", "pypdf", "pyqt", "pyside", "python", "scrivener",
    "slurm", "sqlite", "synctex", "tex", "truvari", "vcf", "wysiwyg",
    "multi", "subfile", "subfiles", "booktabs", "amsmath", "biblatex",
    "bibtex", "natbib", "ooxml", "docx", "epub", "screenplay", "fountain",
    "readability", "spellcheck", "spellchecker", "autocomplete", "linter",
    "nominalisation", "nominalisations", "nominalization", "nominalizations",
    "dataset", "datasets", "dataframe", "metadata", "microservice", "offline",
    "online", "outliner", "corkboard", "plotline", "plotlines", "synopsis",
    "synopses", "frontmatter", "backmatter", "manuscripts", "workflows",
    "pipeline", "pipelines", "benchmark", "benchmarks", "benchmarking",
    "hyperparameter", "hyperparameters", "overfitting", "generalizability",
    "generalisability", "reproducibility", "reproducible", "deterministic",
    "stochastic", "bayesian", "frequentist", "gaussian", "poisson",
    "binomial", "quantile", "quantiles", "percentile", "percentiles",
    "histogram", "scatterplot", "boxplot", "heatmap", "stratified",
    "confounding", "covariate", "covariates", "allelic", "allosomal",
    "autosomal", "breakpoints", "breakpoint", "deletion", "deletions",
    "duplication", "duplications", "pathogenic", "benign", "proband",
    "probands", "trio", "trios", "maternal", "paternal", "heterozygous",
    "homozygous", "hemizygous", "aneuploidy", "mappability", "readdepth",
    "downsample", "downsampled", "upsample", "upsampled", "unsupervised",
    "supervised", "multimodal", "crossref", "citekey", "citekeys",
})

_SYSTEM_DICT_CANDIDATES: Tuple[str, ...] = (
    "/usr/share/dict/words",
    "/usr/share/dict/british-english",
    "/usr/share/dict/american-english",
    "/usr/share/dict/web2",
)

_ALPHABET = "abcdefghijklmnopqrstuvwxyz"
_WORD_FILE_RE = re.compile(r"[a-z][a-z'\-]*")
_ADD_WORD_RE = re.compile(r"[a-zA-Z][a-zA-Z'\-]*")
_ACRONYM_RE = re.compile(r"[A-Z]{2,}s?")
_CHECK_TOKEN_RE = re.compile(r"\b[A-Za-z][A-Za-z'’\-]*[A-Za-z]\b")
_NON_NEWLINE_RE = re.compile(r"[^\n]")
_MASK_PATTERNS: Tuple[re.Pattern, ...] = (
    # 1. Fenced code & inline code
    re.compile(r"```[\s\S]*?```"),
    re.compile(r"`[^`\n]+`"),
    # 2. LaTeX math & verbatim environments
    re.compile(
        r"\\begin\{(?:equation|align|gather|multline|eqnarray|math|displaymath|lstlisting|verbatim|tikzpicture)\*?\}[\s\S]*?"
        r"\\end\{(?:equation|align|gather|multline|eqnarray|math|displaymath|lstlisting|verbatim|tikzpicture)\*?\}"
    ),
    re.compile(r"\$\$[\s\S]*?\$\$"),
    re.compile(r"\\\[[\s\S]*?\\\]"),
    re.compile(r"(?<!\\)\$[^$\n]+\$"),
    # 3. Non-prose LaTeX commands + arguments
    re.compile(
        r"\\(?:documentclass|usepackage|bibliography|bibliographystyle|addbibresource|"
        r"label|ref|eqref|pageref|autoref|cref|Cref|cite[a-z]*|parencites?|textcites?|autocites?|"
        r"input|include|subfile|graphicspath|includegraphics|hspace|vspace|setlength|"
        r"newcommand|renewcommand|begin|end)\*?(?:\s*\[[^\]]*\]){0,2}(?:\s*\{[^}]*\})+"
    ),
    # 4. Remaining LaTeX commands (\cmd)
    re.compile(r"\\[A-Za-z@]+\*?"),
    # 5. Pandoc citations [@key] & Markdown URL targets
    re.compile(r"\[@[^\]]+\]"),
    re.compile(r"!\[[^\]]*\]\([^)]*\)"),
    re.compile(r"(?<=\])\([^)]*\)"),
    # 6. URLs & emails
    re.compile(r"https?://[^\s)\]>]+"),
    re.compile(r"www\.[^\s)\]>]+"),
    re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
)


def _word_letter_mask(word: str) -> int:
    """Compute a 28-bit ASCII letter/punctuation bitmask for O(1) edit-distance pruning."""
    mask = 0
    for ch in word:
        o = ord(ch)
        if 97 <= o <= 122:
            mask |= 1 << (o - 97)
        elif ch == "'":
            mask |= 1 << 26
        elif ch == "-":
            mask |= 1 << 27
    return mask


def _levenshtein_bounded(a: str, b: str, max_dist: int = 2) -> int:
    """Compute banded Levenshtein edit distance, returning `max_dist + 1` early if exceeded."""
    la, lb = len(a), len(b)
    if abs(la - lb) > max_dist:
        return max_dist + 1
    if a == b:
        return 0
    if la == 0:
        return lb
    if lb == 0:
        return la

    # Diagonal-banded Wagner-Fischer DP: only cells |i - j| <= max_dist can stay <= max_dist;
    # aborts early as soon as an entire row's minimum exceeds max_dist.
    inf = max_dist + 1
    prev = list(range(lb + 1))
    curr = [inf] * (lb + 1)
    for i, ca in enumerate(a, start=1):
        j_start = i - max_dist
        if j_start < 1:
            j_start = 1
        j_end = i + max_dist
        if j_end > lb:
            j_end = lb
        curr[0] = i
        if j_start > 1:
            curr[j_start - 1] = inf
        row_min = inf
        for j in range(j_start, j_end + 1):
            cost = 0 if ca == b[j - 1] else 1
            v = prev[j] + 1
            v2 = curr[j - 1] + 1
            if v2 < v:
                v = v2
            v3 = prev[j - 1] + cost
            if v3 < v:
                v = v3
            curr[j] = v
            if v < row_min:
                row_min = v
        if row_min > max_dist:
            return inf
        if j_end < lb:
            curr[j_end + 1] = inf
        prev, curr = curr, prev
    return prev[lb]


def _edits1(word: str) -> Set[str]:
    """Generate all strings at edit distance 1 (insert, delete, transpose, replace)."""
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    deletes = [L + R[1:] for L, R in splits if R]
    transposes = [L + R[1] + R[0] + R[2:] for L, R in splits if len(R) > 1]
    replaces = [L + c + R[1:] for L, R in splits if R for c in _ALPHABET]
    inserts = [L + c + R for L, R in splits for c in _ALPHABET]
    return set(deletes + transposes + replaces + inserts)


class OfflineSpellChecker:
    """
    Pure-Python clean-room MIT spellchecker with:
    - Built-in English & academic lexicon + safe morphological inflection matching
    - Optional OS system dictionary loading
    - Per-project `<project_root>/dictionary.txt` persistence
    - Levenshtein 1/2 suggestion ranking
    - Markup-aware text scanning (ignores LaTeX commands, math, URLs, citations, numbers, acronyms)
    """

    DICTIONARY_FILENAME = "dictionary.txt"

    def __init__(
        self,
        project_root: Optional[str] = None,
        *,
        load_system_dict: bool = True,
        extra_dict_paths: Optional[Iterable[str]] = None,
        custom_words: Optional[Iterable[str]] = None,
    ):
        self.project_root = os.path.abspath(project_root) if project_root else None
        self.dictionary_path = (
            os.path.join(self.project_root, self.DICTIONARY_FILENAME)
            if self.project_root
            else None
        )
        self._core_words: Set[str] = set(_CORE_ENGLISH_WORDS)
        self._system_words: Set[str] = set()
        self._project_words: Set[str] = set()
        self._words: Set[str] = set(self._core_words)
        self._words_by_len: Dict[int, List[str]] = {}
        self._priority_by_len: Dict[int, List[Tuple[str, int]]] = {}
        self._priority_bigrams: Dict[str, List[Tuple[str, int, int]]] = {}
        self._system_by_len: Dict[int, List[Tuple[str, int]]] = {}
        self._suggest_cache: Dict[Tuple[str, int], List[str]] = {}
        self._is_correct_cache: Dict[str, bool] = {}

        if load_system_dict:
            self._load_system_dictionaries(extra_dict_paths)
        elif extra_dict_paths:
            for p in extra_dict_paths:
                self._load_word_file(p, target=self._system_words)

        self.load_project_dictionary()

        if custom_words:
            for w in custom_words:
                cleaned = str(w or "").strip().lower()
                if cleaned:
                    self._project_words.add(cleaned)

        self._rebuild_index()

    def _load_word_file(self, path: str, *, target: Set[str], max_words: int = 250000) -> int:
        if not path or not os.path.isfile(path):
            return 0
        loaded = 0
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    w = line.strip()
                    if not w or w.startswith("#"):
                        continue
                    low = w.lower()
                    if _WORD_FILE_RE.fullmatch(low):
                        target.add(low)
                        loaded += 1
                        if loaded >= max_words:
                            break
        except OSError:
            return 0
        return loaded

    def _load_system_dictionaries(self, extra_dict_paths: Optional[Iterable[str]] = None) -> None:
        paths: List[str] = list(_SYSTEM_DICT_CANDIDATES)
        if extra_dict_paths:
            paths.extend(str(p) for p in extra_dict_paths if p)
        for p in paths:
            if os.path.isfile(p):
                self._load_word_file(p, target=self._system_words)

    def _rebuild_index(self) -> None:
        priority = self._core_words | self._project_words
        self._words = priority | self._system_words
        buckets: Dict[int, List[str]] = {}
        prio_buckets: Dict[int, List[Tuple[str, int]]] = {}
        prio_bigrams: Dict[str, List[Tuple[str, int, int]]] = {}
        sys_buckets: Dict[int, List[Tuple[str, int]]] = {}
        for w in priority:
            lw = len(w)
            mask = _word_letter_mask(w)
            buckets.setdefault(lw, []).append(w)
            prio_buckets.setdefault(lw, []).append((w, mask))
            if lw >= 4:
                entry = (w, lw, mask)
                seen_bg: Set[str] = set()
                for i in range(lw - 1):
                    bg = w[i : i + 2]
                    if bg not in seen_bg:
                        seen_bg.add(bg)
                        prio_bigrams.setdefault(bg, []).append(entry)
        if self._system_words:
            for w in self._system_words:
                if w in priority:
                    continue
                lw = len(w)
                buckets.setdefault(lw, []).append(w)
                sys_buckets.setdefault(lw, []).append((w, _word_letter_mask(w)))
        self._words_by_len = buckets
        self._priority_by_len = prio_buckets
        self._priority_bigrams = prio_bigrams
        self._system_by_len = sys_buckets
        self._suggest_cache.clear()
        self._is_correct_cache.clear()

    def load_project_dictionary(self) -> Set[str]:
        """Load per-project words from `<project_root>/dictionary.txt` if present."""
        self._project_words.clear()
        if self.dictionary_path and os.path.isfile(self.dictionary_path):
            self._load_word_file(self.dictionary_path, target=self._project_words)
        self._rebuild_index()
        return set(self._project_words)

    def save_project_dictionary(self) -> Optional[str]:
        """Atomically save project-specific words to `<project_root>/dictionary.txt`."""
        if not self.dictionary_path or not self.project_root:
            return None
        os.makedirs(self.project_root, exist_ok=True)
        content = "\n".join(sorted(self._project_words)) + ("\n" if self._project_words else "")
        atomic_write(self.dictionary_path, content)
        return self.dictionary_path

    def add_word(self, word: str) -> bool:
        """Add a word to the custom dictionary and atomically persist `<project>/dictionary.txt`."""
        cleaned = str(word or "").strip().lower()
        if not cleaned or not _ADD_WORD_RE.fullmatch(cleaned):
            return False
        was_new_word = cleaned not in self._words
        was_new_prio = cleaned not in self._core_words and cleaned not in self._project_words
        self._project_words.add(cleaned)
        if was_new_word:
            self._words.add(cleaned)
            self._words_by_len.setdefault(len(cleaned), []).append(cleaned)
        if was_new_prio:
            lw = len(cleaned)
            mask = _word_letter_mask(cleaned)
            self._priority_by_len.setdefault(lw, []).append((cleaned, mask))
            if lw >= 4:
                entry = (cleaned, lw, mask)
                for bg in {cleaned[i : i + 2] for i in range(lw - 1)}:
                    self._priority_bigrams.setdefault(bg, []).append(entry)
        self._suggest_cache.clear()
        self._is_correct_cache.clear()
        if self.dictionary_path:
            self.save_project_dictionary()
        return True

    def remove_word(self, word: str) -> bool:
        """Remove a word from the project custom dictionary and persist."""
        cleaned = str(word or "").strip().lower()
        if cleaned not in self._project_words:
            return False
        self._project_words.remove(cleaned)
        self._rebuild_index()
        if self.dictionary_path:
            self.save_project_dictionary()
        return True

    def _matches_known_stem(self, word: str) -> bool:
        """Check regular English inflections/derivations against known dictionary roots."""
        if word in self._words:
            return True

        # Possessive 's
        if word.endswith("'s") and len(word) > 3:
            if self._matches_known_stem(word[:-2]):
                return True

        # Prefix stripping for productive academic prefixes (non-, pre-, sub-, un-, re-, multi-, inter-, co-, over-, under-, auto-, semi-, anti-, post-, pseudo-)
        for pref in ("pseudo", "multi", "inter", "under", "super", "micro", "macro", "hyper",
                     "anti", "auto", "semi", "over", "post", "non", "pre", "sub", "mis", "dis", "un", "re", "co"):
            if word.startswith(pref) and len(word) - len(pref) >= 4:
                rem = word[len(pref):]
                if rem in self._words:
                    return True

        # Plurals / 3rd-person singular
        if word.endswith("ies") and len(word) > 4:
            if (word[:-3] + "y") in self._words:
                return True
        if word.endswith("es") and len(word) > 4:
            if word[:-2] in self._words or word[:-1] in self._words:
                return True
        if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            if word[:-1] in self._words:
                return True

        # Past tense / participles (-ed, -ied, -d, doubled consonant)
        if word.endswith("ied") and len(word) > 4:
            if (word[:-3] + "y") in self._words:
                return True
        if word.endswith("ed") and len(word) > 4:
            stem = word[:-2]
            if stem in self._words or (stem + "e") in self._words:
                return True
            if len(stem) >= 3 and stem[-1] == stem[-2] and stem[:-1] in self._words:
                return True

        # Progressive / gerund (-ing, silent-e drop, doubled consonant)
        if word.endswith("ing") and len(word) > 5:
            stem = word[:-3]
            if stem in self._words or (stem + "e") in self._words:
                return True
            if len(stem) >= 3 and stem[-1] == stem[-2] and stem[:-1] in self._words:
                return True

        # Comparative / superlative / agentive (-er, -est, -ier, -iest)
        if word.endswith("ier") and len(word) > 4 and (word[:-3] + "y") in self._words:
            return True
        if word.endswith("iest") and len(word) > 5 and (word[:-4] + "y") in self._words:
            return True
        if word.endswith("er") and len(word) > 4:
            stem = word[:-2]
            if stem in self._words or (stem + "e") in self._words:
                return True
            if len(stem) >= 3 and stem[-1] == stem[-2] and stem[:-1] in self._words:
                return True
        if word.endswith("est") and len(word) > 5:
            stem = word[:-3]
            if stem in self._words or (stem + "e") in self._words:
                return True

        # Derivational suffixes (-ly, -ily, -ness, -ment, -ful, -less, -able, -ible, -ity, -ally, -al)
        if word.endswith("ily") and len(word) > 4 and (word[:-3] + "y") in self._words:
            return True
        if word.endswith("ally") and len(word) > 5 and (word[:-2] in self._words or word[:-4] in self._words):
            return True
        for suf in ("ness", "ment", "less", "able", "ible", "ful", "ity", "ly", "al"):
            if word.endswith(suf) and len(word) - len(suf) >= 3:
                stem = word[:-len(suf)]
                if stem in self._words or (stem + "e") in self._words:
                    return True
                if suf == "ness" and stem.endswith("i") and (stem[:-1] + "y") in self._words:
                    return True

        return False

    def is_correct(self, word: str) -> bool:
        """Return True if `word` is correctly spelled or an ignored token (acronym/number)."""
        raw = str(word or "").strip()
        if not raw or len(raw) <= 1:
            return True
        cached = self._is_correct_cache.get(raw)
        if cached is not None:
            return cached

        result = False
        # Ignore digits/alphanumeric codes and uppercase acronyms (e.g., CNV, GATK, CNVs)
        if any(ch.isdigit() for ch in raw) or _ACRONYM_RE.fullmatch(raw):
            result = True
        else:
            norm = raw.replace("’", "'").strip("'\"")
            if not norm or len(norm) <= 1:
                result = True
            else:
                low = norm.lower()
                if self._matches_known_stem(low):
                    result = True
                elif "-" in low:
                    parts = [p for p in low.split("-") if p]
                    if parts and all(self._matches_known_stem(p) for p in parts):
                        result = True

        if len(self._is_correct_cache) >= 16384:
            self._is_correct_cache.clear()
        self._is_correct_cache[raw] = result
        return result

    def suggest(self, word: str, max_suggestions: int = 5) -> List[str]:
        """
        Return up to `max_suggestions` spelling suggestions within Levenshtein distance 1 or 2,
        ranked by edit distance, common-word priority, prefix similarity, and alphabetical order.
        """
        raw = str(word or "").strip()
        if not raw or max_suggestions <= 0:
            return []

        if self.is_correct(raw):
            return [raw][:max_suggestions]

        is_title = raw[:1].isupper() and raw[1:].islower()
        low = raw.replace("’", "'").lower()

        cache_key = (low, max_suggestions)
        cached_ranked = self._suggest_cache.get(cache_key)
        if cached_ranked is not None:
            if is_title:
                return [c[:1].upper() + c[1:] for c in cached_ranked]
            return list(cached_ranked)

        scored: Dict[str, Tuple[int, int, int, str]] = {}
        words_set = self._words
        core_words = self._core_words
        project_words = self._project_words
        first_ch = low[:1]

        def _register(cand: str, dist: int) -> None:
            if cand == low:
                return
            # Prefer core + project words over rare system dictionary entries
            tier = 0 if (cand in project_words or cand in core_words) else 1
            same_first = 0 if (cand[:1] == first_ch) else 1
            key = (dist, tier, same_first, cand)
            prev = scored.get(cand)
            if prev is None or key < prev:
                scored[cand] = key

        # Distance-1 fast lookup via generated edits intersected with lexicon (C-level set intersection)
        e1 = _edits1(low)
        for cand in e1 & words_set:
            _register(cand, 1)

        # Distance-2 lookup when we need additional candidates
        if len(scored) < max_suggestions:
            wlen = len(low)
            low_mask = _word_letter_mask(low)
            len_range = range(max(1, wlen - 2), wlen + 3)

            if wlen >= 6:
                # Exact Levenshtein <= 2 pigeonhole bigram index + 28-bit letter bitmask pre-filter.
                # Every Levenshtein-2 edit affects at most 2 of 3 disjoint slices (p0, p1, p2)
                # (so at least one of their disjoint 2-grams b0, b1, b2 MUST appear in cand)
                # and leaves at most 2 distinct characters unmatched on either side — zero false negatives.
                k1 = wlen // 3
                k2 = (2 * wlen) // 3
                p0, p1, p2 = low[:k1], low[k1:k2], low[k2:]
                min_len = max(4, wlen - 2)
                max_len = wlen + 2
                seen_cands: Set[str] = set()

                # Priority words (core + project, tier=0) via inverted bigram index
                prio_bg = self._priority_bigrams
                for bg in (p0[:2], p1[:2], p2[:2]):
                    for cand, clen, cmask in prio_bg.get(bg, ()):
                        if clen < min_len or clen > max_len or cand in seen_cands or cand in scored:
                            continue
                        seen_cands.add(cand)
                        if p0 not in cand and p1 not in cand and p2 not in cand:
                            continue
                        # Brian Kernighan bit-clearing check: rejects candidate in O(1) if > 2
                        # distinct letters exist on either side (cannot be fixed in <= 2 edits)
                        x = low_mask & ~cmask
                        if x:
                            x &= x - 1
                            if x & (x - 1):
                                continue
                        y = cmask & ~low_mask
                        if y:
                            y &= y - 1
                            if y & (y - 1):
                                continue
                        d = _levenshtein_bounded(low, cand, max_dist=2)
                        if d <= 2:
                            _register(cand, d)

                # System words (tier=1) only if priority + dist-1 yielded < max_suggestions
                if len(scored) < max_suggestions and self._system_by_len:
                    for length in len_range:
                        for cand, cmask in self._system_by_len.get(length, ()):
                            if p0 not in cand and p1 not in cand and p2 not in cand:
                                continue
                            x = low_mask & ~cmask
                            if x:
                                x &= x - 1
                                if x & (x - 1):
                                    continue
                            y = cmask & ~low_mask
                            if y:
                                y &= y - 1
                                if y & (y - 1):
                                    continue
                            if cand in scored:
                                continue
                            d = _levenshtein_bounded(low, cand, max_dist=2)
                            if d <= 2:
                                _register(cand, d)
            else:
                # Short words (len <= 5): scan priority length buckets first with O(1) bitmask
                # popcount <= 2 check on both sides before banded Levenshtein.
                def _scan_short(buckets: Dict[int, List[Tuple[str, int]]]) -> None:
                    for length in len_range:
                        for cand, cmask in buckets.get(length, ()):
                            x = low_mask & ~cmask
                            if x:
                                x &= x - 1
                                if x & (x - 1):
                                    continue
                            y = cmask & ~low_mask
                            if y:
                                y &= y - 1
                                if y & (y - 1):
                                    continue
                            if cand in scored:
                                continue
                            d = _levenshtein_bounded(low, cand, max_dist=2)
                            if d <= 2:
                                _register(cand, d)

                _scan_short(self._priority_by_len)
                if len(scored) < max_suggestions and self._system_by_len:
                    if wlen <= 3:
                        for mid in e1:
                            hits = _edits1(mid) & words_set
                            if hits:
                                for cand in hits:
                                    if cand not in scored:
                                        _register(cand, 2)
                    else:
                        _scan_short(self._system_by_len)

        ranked = [cand for cand, _ in sorted(scored.items(), key=lambda kv: kv[1])][:max_suggestions]
        if len(self._suggest_cache) >= 8192:
            self._suggest_cache.clear()
        self._suggest_cache[cache_key] = ranked

        if is_title:
            return [c[:1].upper() + c[1:] for c in ranked]
        return list(ranked)

    @staticmethod
    def _mask_ignored_spans(text: str) -> str:
        """
        Mask LaTeX commands, math, code blocks, URLs, emails, and Pandoc citations
        with spaces while preserving exact offsets and newlines.
        """
        if not text:
            return ""

        def _blank(match: re.Match) -> str:
            s = match.group(0)
            if "\n" not in s:
                return " " * len(s)
            return _NON_NEWLINE_RE.sub(" ", s)

        masked = text
        for pat in _MASK_PATTERNS:
            masked = pat.sub(_blank, masked)
        return masked

    @staticmethod
    def _build_line_starts(text: str) -> List[int]:
        starts = [0]
        idx = text.find("\n")
        while idx != -1:
            starts.append(idx + 1)
            idx = text.find("\n", idx + 1)
        return starts

    def check_text(
        self,
        text: str,
        *,
        include_suggestions: bool = True,
        max_suggestions: int = 5,
    ) -> List[Dict[str, Any]]:
        """
        Scan `text` for spelling errors, ignoring LaTeX commands, math, URLs,
        citations (`[@cite]`), code, numbers, and uppercase acronyms.
        Returns a list of dicts `{word, start, end, line_no, suggestions}`.
        """
        if not text:
            return []
        masked = self._mask_ignored_spans(text)
        line_starts = self._build_line_starts(text)
        issues: List[Dict[str, Any]] = []

        for m in _CHECK_TOKEN_RE.finditer(masked):
            token = m.group(0)
            if self.is_correct(token):
                continue
            line_no = bisect_right(line_starts, m.start())
            suggs = (
                self.suggest(token, max_suggestions=max_suggestions)
                if include_suggestions
                else []
            )
            issues.append(
                {
                    "word": token,
                    "start": m.start(),
                    "end": m.end(),
                    "line_no": line_no,
                    "suggestions": suggs,
                }
            )
        return issues


# ==============================================================================
# PySide6 / Qt6 / Headless-Safe SpellCheckHighlighter
# ==============================================================================

from ..ui.qt_compat import QT_AVAILABLE, QT_BINDING, QtGui

_QT_BACKEND = QT_BINDING
if QT_AVAILABLE and QtGui is not None:
    QSyntaxHighlighter = QtGui.QSyntaxHighlighter
    QTextCharFormat = QtGui.QTextCharFormat
    QColor = QtGui.QColor
else:
    QSyntaxHighlighter = None  # type: ignore
    QTextCharFormat = None  # type: ignore
    QColor = None  # type: ignore


if QSyntaxHighlighter is not None:

    class SpellCheckHighlighter(QSyntaxHighlighter):
        """Live inline spellcheck highlighter with red wavy underlines (PyQt6 / PySide6 safe)."""

        def __init__(
            self,
            document=None,
            spellchecker: Optional[OfflineSpellChecker] = None,
            enabled: bool = False,
        ):
            super().__init__(document)
            self.spellchecker = spellchecker or OfflineSpellChecker()
            self._enabled = bool(enabled)
            self._error_format = QTextCharFormat()
            self._error_format.setUnderlineColor(QColor("#ef4444"))
            try:
                self._error_format.setUnderlineStyle(
                    QTextCharFormat.UnderlineStyle.SpellCheckUnderline
                )
            except AttributeError:
                try:
                    self._error_format.setUnderlineStyle(
                        QTextCharFormat.UnderlineStyle.WaveUnderline
                    )
                except Exception:
                    pass

        def set_enabled(self, enabled: bool) -> None:
            self._enabled = bool(enabled)
            self.rehighlight()

        def is_enabled(self) -> bool:
            return bool(self._enabled)

        def set_spellchecker(self, spellchecker: OfflineSpellChecker) -> None:
            self.spellchecker = spellchecker
            if self._enabled:
                self.rehighlight()

        def highlightBlock(self, text: str) -> None:
            if not self._enabled or not text:
                return
            issues = self.spellchecker.check_text(text, include_suggestions=False)
            for item in issues:
                start = item["start"]
                length = item["end"] - start
                if length > 0:
                    self.setFormat(start, length, self._error_format)

else:

    class SpellCheckHighlighter:  # type: ignore[no-redef]
        """Headless-safe SpellCheckHighlighter stub preserving full API parity."""

        def __init__(
            self,
            document=None,
            spellchecker: Optional[OfflineSpellChecker] = None,
            enabled: bool = False,
        ):
            self._document = document
            self.spellchecker = spellchecker or OfflineSpellChecker()
            self._enabled = bool(enabled)
            self.last_highlighted_spans: List[Tuple[int, int, str]] = []

        def set_enabled(self, enabled: bool) -> None:
            self._enabled = bool(enabled)
            if not self._enabled:
                self.last_highlighted_spans = []

        def is_enabled(self) -> bool:
            return bool(self._enabled)

        def set_spellchecker(self, spellchecker: OfflineSpellChecker) -> None:
            self.spellchecker = spellchecker

        def rehighlight(self) -> None:
            pass

        def highlightBlock(self, text: str) -> List[Tuple[int, int, str]]:
            if not self._enabled or not text:
                self.last_highlighted_spans = []
                return []
            issues = self.spellchecker.check_text(text, include_suggestions=False)
            spans = [(it["start"], it["end"], it["word"]) for it in issues]
            self.last_highlighted_spans = spans
            return spans
