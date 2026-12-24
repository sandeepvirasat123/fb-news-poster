"""
Search keywords + dynamic hashtags for CricketFeverZone posts.

Facebook search and the feed use the words in a post. Good practice (and Meta's rules):
  * use the REAL names in the story (players, teams, series) - in the first line too
  * 3-5 relevant hashtags, never unrelated "trending" tags (that gets posts demoted)
  * tags trending TODAY (trends.py) are put first - but only when the story is about them
Every hashtag here is only added if that name/topic is actually in the story.
"""

import re

BRAND = "#CricketFeverZone"

# (words to look for in the story, hashtag). Hindi spellings included.
STARS = [
    (("virat", "kohli", "कोहली", "विराट"), "#ViratKohli"),
    (("rohit sharma", "रोहित शर्मा", "hitman"), "#RohitSharma"),
    (("bumrah", "बुमराह"), "#JaspritBumrah"),
    (("shubman", "gill", "गिल"), "#ShubmanGill"),
    (("dhoni", "धोनी"), "#MSDhoni"),
    (("hardik", "हार्दिक"), "#HardikPandya"),
    (("rishabh pant", "pant", "पंत"), "#RishabhPant"),
    (("kl rahul", "केएल राहुल"), "#KLRahul"),
    (("suryakumar", "surya", "सूर्यकुमार"), "#SuryakumarYadav"),
    (("jadeja", "जडेजा"), "#RavindraJadeja"),
    (("jaiswal", "जायसवाल"), "#YashasviJaiswal"),
    (("shami", "शमी"), "#MohammedShami"),
    (("siraj", "सिराज"), "#MohammedSiraj"),
    (("sanju samson", "samson", "संजू"), "#SanjuSamson"),
    (("abhishek sharma", "अभिषेक शर्मा"), "#AbhishekSharma"),
    (("tilak varma", "तिलक"), "#TilakVarma"),
    (("rinku", "रिंकू"), "#RinkuSingh"),
    (("kuldeep", "कुलदीप"), "#KuldeepYadav"),
    (("axar", "अक्षर"), "#AxarPatel"),
    (("shreyas iyer", "श्रेयस"), "#ShreyasIyer"),
    (("arshdeep", "अर्शदीप"), "#ArshdeepSingh"),
    (("varun chakravarthy", "वरुण चक्रवर्ती"), "#VarunChakravarthy"),
    (("ashwin", "अश्विन"), "#Ashwin"),
    (("sachin", "tendulkar", "सचिन"), "#SachinTendulkar"),
    (("smriti", "mandhana", "स्मृति"), "#SmritiMandhana"),
    (("harmanpreet", "हरमनप्रीत"), "#HarmanpreetKaur"),
    (("gambhir", "गंभीर"), "#GautamGambhir"),
    (("vaibhav suryavanshi", "suryavanshi", "sooryavanshi", "सूर्यवंशी"), "#VaibhavSuryavanshi"),
    # --- more India men
    (("nitish kumar reddy", "nitish reddy", "नीतीश कुमार रेड्डी", "नीतीश रेड्डी"), "#NitishKumarReddy"),
    (("washington sundar", "वॉशिंगटन सुंदर"), "#WashingtonSundar"),
    (("prasidh", "प्रसिद्ध कृष्णा"), "#PrasidhKrishna"),
    (("akash deep", "आकाश दीप"), "#AkashDeep"),
    (("harshit rana", "हर्षित राणा"), "#HarshitRana"),
    (("dhruv jurel", "jurel", "जुरेल"), "#DhruvJurel"),
    (("sai sudharsan", "साई सुदर्शन"), "#SaiSudharsan"),
    (("ruturaj", "gaikwad", "गायकवाड़", "ऋतुराज"), "#RuturajGaikwad"),
    (("ishan kishan", "ईशान किशन"), "#IshanKishan"),
    (("shivam dube", "शिवम दुबे"), "#ShivamDube"),
    (("bishnoi", "बिश्नोई"), "#RaviBishnoi"),
    (("chahal", "चहल"), "#YuzvendraChahal"),
    (("bhuvneshwar", "भुवनेश्वर"), "#BhuvneshwarKumar"),
    (("padikkal", "पडिक्कल"), "#DevduttPadikkal"),
    (("sarfaraz", "सरफराज"), "#SarfarazKhan"),
    (("karun nair", "करुण नायर"), "#KarunNair"),
    (("mayank yadav", "मयंक यादव"), "#MayankYadav"),
    (("riyan parag", "रियान पराग"), "#RiyanParag"),
    (("venkatesh iyer", "वेंकटेश अय्यर"), "#VenkateshIyer"),
    (("prabhsimran", "प्रभसिमरन"), "#PrabhsimranSingh"),
    (("shashank singh", "शशांक सिंह"), "#ShashankSingh"),
    (("nitish rana", "नीतीश राणा"), "#NitishRana"),
    (("mukesh kumar", "मुकेश कुमार"), "#MukeshKumar"),
    (("avesh", "आवेश"), "#AveshKhan"),
    (("rahane", "रहाणे"), "#AjinkyaRahane"),
    (("pujara", "पुजारा"), "#CheteshwarPujara"),
    (("umesh yadav", "उमेश यादव"), "#UmeshYadav"),
    (("ishant", "इशांत"), "#IshantSharma"),
    (("shardul", "शार्दुल"), "#ShardulThakur"),
    (("deepak chahar", "दीपक चाहर"), "#DeepakChahar"),
    (("ayush mhatre", "आयुष म्हात्रे"), "#AyushMhatre"),
    (("priyansh arya", "प्रियांश आर्य"), "#PriyanshArya"),
    # --- legends, coaches, selectors
    (("dravid", "द्रविड़"), "#RahulDravid"),
    (("ravi shastri", "रवि शास्त्री"), "#RaviShastri"),
    (("yuvraj", "युवराज"), "#YuvrajSingh"),
    (("sehwag", "सहवाग"), "#VirenderSehwag"),
    (("ganguly", "गांगुली"), "#SouravGanguly"),
    (("kapil dev", "कपिल देव"), "#KapilDev"),
    (("kumble", "कुंबले"), "#AnilKumble"),
    (("harbhajan", "हरभजन"), "#HarbhajanSingh"),
    (("zaheer", "जहीर"), "#ZaheerKhan"),
    (("irfan pathan", "इरफान पठान"), "#IrfanPathan"),
    (("suresh raina", "raina", "रैना"), "#SureshRaina"),
    (("agarkar", "अगरकर"), "#AjitAgarkar"),
    # --- India women
    (("shafali", "शेफाली"), "#ShafaliVerma"),
    (("jemimah", "जेमिमा"), "#JemimahRodrigues"),
    (("richa ghosh", "ऋचा घोष"), "#RichaGhosh"),
    (("deepti sharma", "दीप्ति शर्मा"), "#DeeptiSharma"),
    (("renuka", "रेणुका"), "#RenukaSingh"),
    (("pratika rawal", "प्रतिका रावल"), "#PratikaRawal"),
    (("sneh rana", "sneha rana", "स्नेह राणा"), "#SnehRana"),
    (("yastika", "यास्तिका"), "#YastikaBhatia"),
    (("radha yadav", "राधा यादव"), "#RadhaYadav"),
    (("amanjot", "अमनजोत"), "#AmanjotKaur"),
    (("kranti goud", "क्रांति गौड़"), "#KrantiGoud"),
    (("arundhati reddy", "अरुंधति रेड्डी"), "#ArundhatiReddy"),
    (("shree charani", "श्री चरणी"), "#ShreeCharani"),
    # --- overseas stars (after India list)
    (("babar", "बाबर"), "#BabarAzam"),
    (("cummins", "कमिंस"), "#PatCummins"),
    (("travis head", "ट्रेविस हेड"), "#TravisHead"),
    (("steve smith", "स्टीव स्मिथ"), "#SteveSmith"),
    (("joe root", "जो रूट"), "#JoeRoot"),
    (("stokes", "स्टोक्स"), "#BenStokes"),
    (("starc", "स्टार्क"), "#MitchellStarc"),
    (("rashid khan", "राशिद खान"), "#RashidKhan"),
]
TOPICS = [
    (("ipl", "indian premier league", "आईपीएल"), "#IPL"),
    (("vijay hazare", "विजय हजारे"), "#VijayHazareTrophy"),
    (("syed mushtaq ali", "मुश्ताक अली"), "#SMAT"),
    (("duleep trophy", "दलीप ट्रॉफी"), "#DuleepTrophy"),
    (("under-19", "under 19", "u19", "अंडर-19", "अंडर 19"), "#U19"),
    (("india women", "भारतीय महिला", "women's team india", "team india women"), "#WomenInBlue"),
    (("wpl", "women's premier league"), "#WPL"),
    (("world cup", "वर्ल्ड कप", "विश्व कप"), "#WorldCup"),
    (("champions trophy", "चैंपियंस ट्रॉफी"), "#ChampionsTrophy"),
    (("border-gavaskar", "border gavaskar", "बॉर्डर-गावस्कर", "bgt"), "#BGT"),
    (("asia cup", "एशिया कप"), "#AsiaCup"),
    (("ranji", "रणजी"), "#RanjiTrophy"),
    (("bcci", "बीसीसीआई"), "#BCCI"),
    (("ashes", "एशेज"), "#Ashes"),
    (("auction", "नीलामी"), "#IPLAuction"),
]
TEAMS = [  # country -> code (for #INDvAUS style tags)
    (("india", "भारत", "टीम इंडिया", "team india"), "IND"), (("australia", "ऑस्ट्रेलिया"), "AUS"),
    (("england", "इंग्लैंड"), "ENG"), (("pakistan", "पाकिस्तान"), "PAK"), (("south africa", "दक्षिण अफ्रीका"), "SA"),
    (("new zealand", "न्यूजीलैंड", "न्यूज़ीलैंड"), "NZ"), (("sri lanka", "श्रीलंका"), "SL"),
    (("bangladesh", "बांग्लादेश"), "BAN"), (("afghanistan", "अफगानिस्तान"), "AFG"),
    (("west indies", "वेस्टइंडीज"), "WI"),
]


def _pos(low, w):
    if w.isascii():  # whole words only ("pant" must not match "participant")
        m = re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low)
        return m.start() if m else -1
    return low.find(w)


def _find(text, table):
    low = text.lower()
    hits = []
    for words, tag in table:
        pos = [p for p in (_pos(low, w) for w in words) if p >= 0]
        if pos:
            hits.append((min(pos), tag))
    return [t for _, t in sorted(hits)]


def match_tag(text):
    """#INDvAUS when two national teams appear (India first if present)."""
    if re.search(r"(?<![a-z])(india a|england lions|under-19|under 19|u19)(?![a-z])|अंडर-19|इंडिया ए", text.lower()):
        return None  # #INDvENG etc. are for the senior teams
    codes = _find(text, TEAMS)
    codes = list(dict.fromkeys(codes))
    if len(codes) >= 2:
        if "IND" in codes:
            other = next(c for c in codes if c != "IND")
            return f"#IND{'v'}{other}"
        return f"#{codes[0]}v{codes[1]}"
    if codes == ["IND"]:
        return "#TeamIndia"
    return None


TRENDING = {"google": [], "buzz": []}


def set_trending(google, buzz):
    """google: [(search term, tag, traffic)], buzz: [tag] - filled by trends.refresh() each run."""
    TRENDING["google"] = [tuple(g) for g in google or []]
    TRENDING["buzz"] = list(buzz or [])


def trending_for(text):
    """Trending tags that this story is really about (search term words all in the story)."""
    low = text.lower()
    out = []
    for term, tag, _ in TRENDING["google"]:
        words = [w for w in re.findall(r"[a-z0-9]+", term) if w != "vs"]
        if words and all(_pos(low, w) >= 0 for w in words):
            out.append(tag)
    return out


def hashtags(text, extra=(), hindi=False, limit=5):
    """Brand + the most relevant tags in the story; tags trending today go first. Max `limit`."""
    tags = [BRAND]
    mt = match_tag(text)
    stars, topics = _find(text, STARS), _find(text, TOPICS)
    hot = set(TRENDING["buzz"]) | {g[1] for g in TRENDING["google"]}
    trend = trending_for(text) + [t for t in stars + topics + ([mt] if mt else []) if t in hot]
    base = stars[:2] + ([mt] if mt else []) + topics[:1]
    for t in trend[:2] + base + list(extra):
        if t and t not in tags:
            tags.append(t)
    for filler in (("#क्रिकेट" if hindi else "#Cricket"), "#CricketNews"):
        if len(tags) < 4 and filler not in tags:
            tags.append(filler)
    return tags[:limit]


def valid_ai_tags(tags, facts):
    """Keep AI-suggested hashtags only if the name is really in the story."""
    norm = re.sub(r"[\s\-'’.]", "", facts.lower())
    out = []
    for t in tags or []:
        t = "#" + re.sub(r"[^\w]", "", str(t).lstrip("#"))
        if 3 < len(t) < 30 and t[1:].lower() in norm:
            out.append(t)
    return out[:2]


def viral_score(text):
    """Higher = more likely to be searched/shared (stars, India, big events)."""
    low = text.lower()
    s = 3 * len(_find(low, STARS)) + 2 * len(_find(low, TOPICS))
    if _pos(low, "india") >= 0 or any(w in low for w in ("भारत", "टीम इंडिया")):
        s += 2
    if re.search(r"record|century|शतक|रिकॉर्ड|retire|संन्यास|ruled out|captain|कप्तान|final|फाइनल", low):
        s += 1
    # stories about what India is searching / what every site is writing about right now go first
    if trending_for(text):
        s += 4
    elif set(_find(text, STARS) + _find(text, TOPICS)) & set(TRENDING["buzz"]):
        s += 2
    return s
