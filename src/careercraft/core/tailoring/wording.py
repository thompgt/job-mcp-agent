"""Which words can stand in for which, when a bullet is reworded.

A word in a rewrite is *explained* when the original has the same word, a form
of it, or one from the same group below. Anything else may be a new claim. The
groups are written by hand: a missing synonym costs a good rewrite, which the
user can live with, and a wrong one lets a false claim through.

Keep weaker and stronger words apart. "Tested" and "shipped" are both work on
software, and only one of them says it reached anybody.
"""

from __future__ import annotations

import re
from functools import lru_cache

#: Each line is one meaning. Any word may replace any other on its line.
_GROUPS = """
build create develop make construct implement code program craft assemble engineer
design create develop devise
write author compose draft
write code develop build create program
create produce generate make
rewrite refactor rework overhaul restructure reorganize rearrange redesign modernize revamp
fix resolve repair correct remedy debug troubleshoot
improve enhance refine strengthen optimize tune streamline
increase raise grow boost lift expand up growth rise gain
reduce cut lower decrease shrink trim drop minimize shorten reduction down decline
accelerate speed quicken hasten fast faster quick quicker rapid
move migrate transfer shift port convert relocate transition
deploy release ship launch rollout
test validate verify check qa
research investigate explore
investigate analyze examine inspect probe
group categorize classify sort cluster segment organize
unused dead obsolete redundant old
large monolithic
late delayed overdue behind
schedule time timely punctual
arrange get obtain organize
damaged broken faulty defective
balance payment debt amount
chase pursue follow
serious critical severe urgent
hazard risk danger
inspection check
shelf shelving rack aisle
cupboard closet
ingredient supply
supply material
client account
account ledger book
bank banking
legal law
finance financial
medical clinical health
treatment therapy care
symptom sign
injury wound
blood phlebotomy
operation surgery surgical
newborn baby infant
toddler child
reading literacy
writing composition
term semester
university college
syllabus curriculum
student class
roll shift
repairs maintenance
engine motor
electrical wiring
plumbing pipework pipe
paint decorate
truck lorry van vehicle
car vehicle
fleet vehicle
bin slot
barcode scanner
guest visitor customer
hotel lodging
bar pub
restaurant diner cafe
menu dish
booking reservation reserve book
table seating
cleanliness hygiene clean
audience reader follower viewer
brand branding
logo emblem
headline title
landing signup
lead prospect
pitch proposal
agenda schedule
minutes notes
note notes remark
archive backup
evaluate assess review appraise
analyze examine study inspect analysis interpret
compare benchmark
identify find discover detect spot catch flag pinpoint uncover determine diagnose surface
use utilize leverage apply employ
automate script automatic automated
brief concise short
configure setup establish install implement
fix resolution solution
start begin initiate introduce
maintain keep upkeep sustain
update refresh revise amend
monitor track watch log record
document record describe note
report summarize brief
present demonstrate show demo
explain clarify describe teach
teach deliver give
teach instruct train educate coach onboard lesson tutor tutoring
mentor guide coach advise
help assist support aid contribute participate part collaborate
collaborate partner cooperate jointly together alongside
plan organize arrange schedule coordinate
manage administer run operate oversee supervise
lead head direct
run perform conduct
run host hold conduct facilitate deliver
answer respond reply address handle resolve
question inquiry query request
process handle
prepare ready prep produce
collect gather compile
combine merge consolidate join unify integrate
extract pull retrieve fetch
load ingest import
clean cleanse tidy
calculate compute work
model forecast predict projection
count tally inventory stocktake
store save hold
remove delete eliminate discard strip
replace swap substitute
split divide separate break
sort order rank arrange
fill fulfil fulfill complete
pack package
sell sale
buy purchase procure
negotiate bargain agree
hire recruit
interview screen
reconcile match
approve authorize sign
serve wait
greet welcome
care treat tend
give administer provide supply offer deliver
send dispatch distribute issue
receive accept
restock replenish refill
promote advertise market publicize
post publish
translate localize
edit proofread
finish complete conclude
win earn secure obtain
require need
ensure guarantee
prevent avoid stop
leave abandon exit quit
lose loss lost missing
fail failure outage fault
error mistake fault defect bug issue problem
intermittent sporadic occasional flaky
slow sluggish
old legacy outdated former previous existing
new fresh
duplicate repeated redundant
late overdue delay
wait waiting queue
daily day
weekly week
monthly month
yearly annual annually year
quarterly quarter
hourly hour
morning am
night overnight nightly evening
customer client shopper buyer
patient resident
user visitor viewer
undergraduate student
student pupil learner
employee staff worker personnel team crew member hire colleague
team group department
company firm business organization
manager supervisor
developer engineer programmer
teacher instructor educator
nurse nursing
doctor physician
vendor supplier
carrier shipper courier
warehouse depot
shop store retail
school classroom class
hospital clinic ward
meeting session
class lesson session course
workshop session training
guide manual handbook documentation
document documentation paperwork file
dashboard chart graph visualization plot
application app
system platform
service microservice
website site web
page screen
database db
pipeline workflow
job task
tool utility
script program
feature functionality
form questionnaire
record entry file
data dataset information
result finding outcome conclusion
metric measure kpi indicator
cost expense spend spending
revenue sales income turnover
money funds
budget funding
invoice bill billing
payment pay paid
order purchase
product item good goods
stock inventory
shipment delivery consignment
route routing
price pricing rate
discount markdown
campaign promotion
newsletter mailing
email mail
phone telephone call
social media
test exam assessment
grade mark score
lab laboratory
sample specimen
experiment trial
machine equipment device
safety safe
security secure
access permission
server host machine
network networking
cloud hosted
backup restore
response reply
latency lag
time duration
accuracy accurate precision precise
quality
rule policy guideline
procedure process protocol routine practice
method approach technique
reason cause why
area region zone
location site place venue
country nation
local regional
building facility facilities
adult grown
child children kid
parent family
event function
gala fundraiser
donor contributor giver
donation gift contribution
book volume
article story piece
video clip film
photo image picture photograph
internal inhouse
external outside
manual manually hand
online web digital internet
paper print printed
main primary core key
small little minor
big large major
several multiple various many numerous
about approximately around roughly nearly almost circa
every each all
different distinct separate
other others another
busy peak
ad hoc adhoc
adjust alter change modify amend tweak
convert turn transform
show display
measure quantify gauge
ticket request issue case
backlog queue
schedule shift rota roster timetable
comment feedback
clean sanitize disinfect wash
stock shelve
payroll wage salary pay
cash till register
unit ward floor department
medication medicine drug
parcel package box
ad advert advertisement
copy text content
survey poll questionnaire
homework assignment
math mathematics maths
elementary primary
attendee participant guest
travel transport transportation journey
raise collect gather
shrink shave condense compress shorten reduce trim cut
technician specialist expert it
consistent uniform standard standardize
standardize normalize
inherit takeover
give enable let allow
visible visibility see view
downtime down offline outage
current uptodate
forge fake counterfeit fraudulent
discrepancy mismatch inconsistency difference gap variance
check inspect examine screen audit
show teach train demonstrate
coach teach train guide
visit attend tour
quote price estimate
return send give
response message reply answer
instead place rather
route pass direct forward refer
right appropriate correct suitable proper
escalate tell inform notify alert report
anomaly abnormality irregularity off unusual
newsletter email bulletin
match place pair
role position job
switch move change swap replace
interrupt interruption disruption disrupt downtime
partner work collaborate liaise team
look care watch
inform tell notify advise update
talk speak discuss
ask request enquire
choose select pick
decide decision choose
join enrol enroll register
enrol enroll recruit
aim goal target objective
need requirement
list catalog catalogue register
chart map plot
plan roadmap strategy
label tag mark
link connect integrate attach
watch supervise
fit install mount
refurbish renovate restore
assemble build fit
transcribe type
copy duplicate replicate
archive store file
file submit lodge
submit send
retire decommission sunset remove
wire connect
host serve
debt arrears
member subscriber
tenant resident renter
landlord owner
traveller traveler passenger
driver courier
chef cook
cook prepare
bake make
meal food dish
kitchen catering
plant crop
garden grounds
fundraise raise
volunteer helper
charity nonprofit
community neighborhood local
neighbor neighbour
senior older elderly
young youth junior
beginner novice new
problem difficulty challenge
complaint grievance concern
question ask
plain simple clear
simple easy straightforward
simplify streamline
confusing unclear
careful thorough detailed
frequent regular often
regular routine recurring
rare infrequent
quickly rapidly promptly
start launch open
close shut
end finish stop
again re
team crew squad
lessen reduce
slash cut reduce
halve cut
climb rise increase
double twice
show reveal indicate
prove demonstrate
spend invest
save cut
keep retain preserve
retain retention
hold store keep
pick choose
pick collect fulfil
unload offload
load fill
lift hoist
deliver bring transport
carry transport
call phone ring dial
text message sms
chat conversation
meet greet
settle resolve
reconcile balance
balance equalize
total sum
amount sum quantity volume
goods merchandise
merchandise product stock
display presentation layout
layout arrangement design
sign signage notice
leaflet flyer brochure pamphlet
slide presentation deck
picture illustration drawing
draw sketch illustrate
measurement reading
temperature heat
trend pattern
pattern template
forecast projection
spreadsheet workbook excel
query lookup
table sheet
column field
row record
filter screen
parse read extract
crash failure
alert alarm notification
bottleneck slowdown
legacy inherited
reusable shared
shared common
component module part
library package
endpoint api
interface ui
frontend client
backend server
repository repo
branch fork
release version
version edition
candidate applicant
timely prompt punctual
reach contact
join attend
observe shadow
recommend suggest propose proposal recommendation
prototype mockup
estimate estimated
self own personal personally
"""

#: A general word may replace a particular one, and not the other way round.
_GENERAL: dict[str, str] = {
    "season": "spring summer autumn fall winter",
    "seasonal": "spring summer autumn fall winter",
    "media": "instagram facebook twitter tiktok linkedin",
    "colleague": "engineer designer manager analyst nurse teacher",
    "staff": "cashier nurse driver associate engineer teacher",
    "document": "report proposal contract guide",
    "team": "engineer designer analyst nurse developer",
    "stakeholder": "manager client customer director executive",
    "spreadsheet": "excel",
    "automated": "unit integration regression",
    "person": "attendee customer client employee visitor guest student patient member user",
    "issue": "printer vpn password outage bug",
    "tool": "app application script",
    "vehicle": "truck car van bus",
}

#: Phrases with a one-word equivalent, rewritten before anything is compared.
_PHRASES: list[tuple[str, str]] = [
    (r"(?:look|looked|looking) (?:at|into)", "analyzed"),
    (r"(?:work|worked|working|figure|figured|figuring|find|found) out", "identified"),
    (r"(?:write|wrote|writing) up", "documented"),
    (r"set(?:ting)?[ -]up", "configured"),
    (r"(?:make|made|making) sure(?: that)?", "ensured"),
    (r"(?:take|took|taking) part in", "participated in"),
    (r"(?:carry|carried|carrying) out", "performed"),
    (r"(?<!not )(?:was |were )?(?:in charge of|responsible for|tasked with)", "handled"),
    (r"(?:put|putting|pull|pulled|pulling) together", "assembled"),
    (r"(?:keep|kept|keeping) track of", "tracked"),
    (r"(?:get|got|getting) rid of", "removed"),
    (r"(?:speed|sped|speeding) up", "accelerated"),
    (r"(?:deal|dealt|dealing) with", "handled"),
    (r"(?:take|took|taking) care of", "handled"),
    (r"(?:come|came|coming) up with", "created"),
    (r"(?:roll|rolled|rolling) out", "deployed"),
    (r"(?:bring|brought|bringing) down", "reduced"),
    (r"(?:break|broke|breaking) down", "split"),
    (r"(?:go|went|going) through", "reviewed"),
    (r"(?:hand|handed|handing) over", "transferred"),
    (r"(?:get|got|getting) (?:\w+ )?ready", "prepared"),
    (r"(?:used|needed|designed|intended) (?:for|to)", "for"),
    (r"in order to|so as to", "to"),
    (r"as well as|along with|together with", "and"),
    (r"a (?:number|range|variety) of", "several"),
    (r"on time", "timely"),
    (r"up[ -]to[ -]date", "current"),
    (r"(?:take|took|taking) over", "inherited"),
    (r"(?:look|looked|looking) after", "cared for"),
    (r"(?:go|went|going) over", "explained"),
    (r"(?:go|went|going) out to", "visited"),
    (r"(?:kept|keep|keeping) an eye on", "monitored"),
    (r"(?:pass|passed|passing) (?:\w+ )?on", "forwarded"),
    (r"(?:get|got|getting) (?:\w+ )?set up", "configured"),
    (r"in place of|instead of", "replacing"),
    (r"by hand", "manually"),
]
_PHRASE_RES = [(re.compile(rf"\b(?:{rx})\b", re.I), to) for rx, to in _PHRASES]

#: Words that carry no claim: grammar, and verbs too plain to overstate.
_PLAIN = frozenset(
    """
    a an the and or but if then than that this these those of in on at to for with by from as is
    are was were be been being has have had having do does did will would can could may might not
    no we you your our their his her its it they them he she i me my us who whom which what when
    where why how so such also both either per via through across throughout within into onto over
    under between among amid during while whilst after before once until since upon against toward
    towards there here just too very more most less least out off up down
    without never none nor cannot
    use handle perform complete provide work bring carry take get go do involve include consist
    follow base relate associate regard concern
    visit now one exclude upcoming give return place placed thing stuff
    way basis part set self percent others power enable allow ensure achieve result cover span
    prior ahead following support help assist
    """.split()  # noqa: SIM905 - readable as a block
)

_IRREGULAR = {
    form: base
    for base, forms in {
        "use": "used uses using",
        "build": "built",
        "write": "wrote written",
        "rewrite": "rewrote rewritten",
        "run": "ran",
        "make": "made",
        "drive": "drove driven",
        "grow": "grew grown",
        "win": "won",
        "sell": "sold",
        "buy": "bought",
        "teach": "taught",
        "hold": "held",
        "keep": "kept",
        "bring": "brought",
        "take": "took taken",
        "give": "gave given",
        "find": "found",
        "oversee": "oversaw overseen",
        "lead": "led",
        "speak": "spoke spoken",
        "draw": "drew drawn",
        "choose": "chose chosen",
        "lose": "lost",
        "pay": "paid",
        "send": "sent",
        "meet": "met",
        "leave": "left",
        "begin": "began begun",
        "speed": "sped",
        "show": "shown",
        "know": "knew known",
        "see": "saw seen",
        "shrink": "shrank shrunk",
        "tell": "told",
        "think": "thought",
        "catch": "caught",
        "spend": "spent",
        "rise": "rose risen",
        "wear": "wore",
        "bind": "bound",
        "stand": "stood",
        "sit": "sat",
        "sing": "sang sung",
        "fly": "flew flown",
        "lay": "laid",
        "go": "went gone",
        "get": "got gotten",
        "do": "did done",
        "deal": "dealt",
        "feed": "fed",
        "break": "broke broken",
        "child": "children",
        "person": "people",
        "analyze": "analysis analyses",
    }.items()
    for form in forms.split()
}
#: Past tenses that do not end in "ed", including those that never change.
PAST = frozenset(_IRREGULAR) - {"children", "people", "analysis", "analyses", "uses", "using"} | {
    "cut",
    "set",
    "put",
    "led",
    "ran",
    "split",
    "read",
}
_WORD_RE = re.compile(r"[a-z][a-z0-9+#]*")


def plain_phrases(text: str) -> str:
    """Swap multi-word verbs for one word, so "looked at" can match "analyzed"."""
    for pattern, replacement in _PHRASE_RES:
        text = pattern.sub(replacement, text)
    return text


@lru_cache(maxsize=4096)
def root(word: str) -> str:
    """Enough to equate forms of a word, in either spelling of English."""
    w = word.lower()
    w = _IRREGULAR.get(w, w)
    w = re.sub(r"is(e|es|ed|ing|ation|ations)$", r"iz\1", w) if len(w) > 6 else w
    w = re.sub(r"yse(s|d)?$", r"yze\1", w)
    w = re.sub(r"ysing$", "yzing", w)
    w = re.sub(r"^enquir", "inquir", w)
    w = re.sub(r"our(s|ed|ing)?$", r"or\1", w) if len(w) > 5 else w
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("ied") and len(w) > 4:
        return w[:-3] + "y"
    w = re.sub(r"(ing)s$", r"\1", w)
    for suffix in ("ing", "ed", "es", "s", "ly"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3 and not w.endswith("ss"):
            w = w[: -len(suffix)]
            break
    if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "sl":
        w = w[:-1]
    if len(w) > 4 and w.endswith("ll"):
        w = w[:-1]
    return w.removesuffix("e") if len(w) > 3 else w


def _load() -> dict[str, frozenset[int]]:
    found: dict[str, set[int]] = {}
    for index, line in enumerate(_GROUPS.strip().splitlines()):
        for word in line.split():
            found.setdefault(root(word), set()).add(index)
    return {word: frozenset(groups) for word, groups in found.items()}


_MEANINGS = _load()
_COVERS = {
    root(general): frozenset(root(w) for w in particular.split())
    for general, particular in _GENERAL.items()
}
_PLAIN_ROOTS = frozenset(root(w) for w in _PLAIN)


def is_plain(word: str) -> bool:
    return word.lower() in _PLAIN or root(word) in _PLAIN_ROOTS


def same_meaning(a: str, b: str) -> bool:
    """Whether two words can replace each other. Takes words or roots."""
    a, b = root(a), root(b)
    if a == b or _MEANINGS.get(a, frozenset()) & _MEANINGS.get(b, frozenset()):
        return True
    shared = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        shared += 1
    # "compress" and "compression", "validate" and "validation".
    return shared >= 5 and shared >= 0.7 * min(len(a), len(b))


def words(text: str) -> list[str]:
    return _WORD_RE.findall(text.lower())


def unexplained(before: str, after: str) -> list[str]:
    """Words in ``after`` that nothing in ``before`` accounts for, in order."""
    had = set(words(before))
    had_roots = {root(w) for w in had}
    strange = []
    for word in words(after):
        if word in had or is_plain(word) or len(word) == 1:
            continue
        if _COVERS.get(root(word), frozenset()) & had_roots:
            continue
        if not any(same_meaning(word, other) for other in had):
            strange.append(word)
    return list(dict.fromkeys(strange))
