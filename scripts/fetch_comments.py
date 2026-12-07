#!/usr/bin/env python3
"""Module 2: YouTube Data API v3 + Instagram Graph API comment ingestor for Comment Civilization.

Reads the last 3 published videos from `state/world_state.json`, fetches & filters comments,
deduplicates (max 1 qualifying comment per user per video across runs), spawns/updates citizens,
parses `invited by @Name` referrals (+25 gold to inviter, +0 to newcomer, capped at 2/day & 10/season),
tallies `active_vote` hashtags, updates `state/world_state.json` atomically, and emits `tmp/daily_events.json`
for `sim_engine.py`.

Supports `--mock` to inject 15 realistic mock comments without any live API calls.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

try:
    import requests
except ImportError:
    requests = None  # type: ignore[assignment]

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STATE_PATH = ROOT_DIR / "state" / "world_state.json"
DEFAULT_EVENTS_PATH = ROOT_DIR / "tmp" / "daily_events.json"

WORLD_SIZE = 2400
PLAZA_X = 1200
PLAZA_Y = 1200
MIN_PLOT_SPACING = 134

REFERRAL_INVITER_GOLD = 25
REFERRAL_INVITEE_GOLD = 0
MAX_REFERRALS_PER_DAY = 2
MAX_REFERRALS_PER_SEASON = 10
REVIVAL_BONUS_GOLD = 15

IG_GRAPH_BASE = "https://graph.facebook.com/v27.0"
HTTP_TIMEOUT_S = 25

JOBS_BY_ERA = {
    "Cave Era": ["Forager", "Builder", "Guard", "Farmer"],
    "Stone Age": ["Forager", "Builder", "Guard", "Farmer"],
    "Bronze Age": ["Farmer", "Builder", "Guard", "Scholar"],
    "Bronze & Iron Age": ["Farmer", "Builder", "Guard", "Scholar"],
    "Classical Age": ["Scholar", "Builder", "Guard", "Farmer"],
    "Medieval Age": ["Farmer", "Builder", "Guard", "Scholar"],
    "Renaissance": ["Scholar", "Builder", "Guard", "Farmer"],
    "Medieval & Renaissance": ["Farmer", "Builder", "Guard", "Scholar"],
    "Industrial Age": ["Engineer", "Builder", "Scholar", "Guard", "Farmer"],
    "Industrial & Modern": ["Engineer", "Builder", "Scholar", "Guard", "Farmer"],
    "Modern Age": ["Engineer", "Scholar", "Builder", "Guard"],
    "Cyber Age": ["Engineer", "Scholar", "Guard", "Builder"],
    "Solarpunk Age": ["Farmer", "Engineer", "Scholar", "Builder"],
    "Space Age": ["Engineer", "Scholar", "Builder", "Guard"],
}

BUILDING_TITLES = {
    1: "Hut",
    2: "House",
    3: "Manor",
    4: "Tower",
}

_SAFE_YT_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
_SAFE_IG_ID = re.compile(r"^[0-9]{5,32}$")
_REFERRAL_RE = re.compile(r"\binvited\s+by\s+@?([A-Za-z0-9_.-]{2,30})\b", re.IGNORECASE)
_URL_SPAM_RE = re.compile(
    r"(?:https?://|www\.|\b[a-z0-9-]+\.(?:com|net|org|io|gg|xyz|ru|ly|me|tv|co|app|link|site)\b|"
    r"\b(?:t\.me|wa\.me|telegram|whatsapp|crypto\s+profit|free\s+robux|subscribe\s+back|check\s+my\s+profile)\b)",
    re.IGNORECASE,
)
_REPEAT_CHAR_RE = re.compile(r"(.)\1{9,}")
_TOKEN_REDACT_RE = re.compile(
    r"(?:AIza[0-9A-Za-z_\-]{12,}|EAA[0-9A-Za-z_\-]{16,}|IGAA[0-9A-Za-z_\-]{16,}|"
    r"ya29\.[0-9A-Za-z_\-\.]{16,}|1//[0-9A-Za-z_\-]{16,}|gh[pousr]_[0-9A-Za-z_]{16,})"
)


def _redact(text: Any) -> str:
    return _TOKEN_REDACT_RE.sub("[REDACTED]", str(text or ""))[:300]


def _safe_path(path: Path) -> Path:
    resolved = path.resolve()
    root_str = str(ROOT_DIR.resolve()) + os.sep
    if str(resolved) == str(ROOT_DIR.resolve()) or str(resolved).startswith(root_str):
        return resolved
    # Allow system temp directories during isolated unit tests.
    import tempfile
    tmp_root = str(Path(tempfile.gettempdir()).resolve()) + os.sep
    if str(resolved).startswith(tmp_root):
        return resolved
    raise ValueError(f"Refusing path outside repository boundary: {path}")


def load_json(path: Path) -> dict[str, Any]:
    safe = _safe_path(path)
    with safe.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {safe}")
    return data


def save_json_atomic(path: Path, data: dict[str, Any]) -> None:
    safe = _safe_path(path)
    safe.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = safe.with_suffix(safe.suffix + ".tmp")
    with tmp_file.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp_file, safe)


_FEMALE_NAME_STEMS: frozenset[str] = frozenset({
    # South Asian / Indian / Muslim / Arabic female names & common handle stems
    "farhin", "farheen", "fariha", "farah", "farhana", "aisha", "ayesha", "fatima", "fatema",
    "zoya", "zara", "sara", "sarah", "sana", "sania", "saniya", "samira", "sameera", "salma",
    "nadia", "nadiya", "nazia", "naziya", "nida", "noor", "afreen", "afrin", "amna", "amina",
    "anam", "anjum", "arshi", "asma", "bushra", "hina", "hira", "humaira", "ifra", "iqra",
    "iram", "jannat", "kainat", "laiba", "mahira", "mariam", "maryam", "mehak", "mehwish",
    "muskan", "naaz", "neha", "nisha", "nimra", "nuzhat", "rabia", "rabiya", "rahima",
    "razia", "reshma", "rida", "rimsha", "rubina", "ruksar", "rukhsar", "saba", "sadia",
    "sadiya", "safa", "safia", "saima", "sakeena", "sakina", "shabana", "shafia", "shahana",
    "shaista", "shamim", "shazia", "shifa", "simran", "sonia", "sumaiya", "sumayya", "tabassum",
    "tahira", "tania", "tanya", "tasnim", "tasneem", "uzma", "yasmin", "yasmine", "zainab",
    "zoya", "zulekha", "priya", "ananya", "anushka", "aanya", "aaradhya", "aditi", "aishwarya",
    "akanksha", "amrita", "anjali", "ankita", "aparna", "archana", "arpita", "arti", "asha",
    "avani", "bhavna", "chitra", "deepa", "deepika", "devika", "disha", "divya", "diya",
    "esha", "garima", "gauri", "geeta", "harini", "harshita", "hema", "indira", "isha",
    "ishita", "jahnvi", "janhvi", "jaya", "jyoti", "kajal", "kalpana", "kamini", "kanika",
    "kashish", "kavita", "kavya", "keerti", "khushi", "kiara", "kiran", "kirti", "komal",
    "kriti", "kritika", "lakshmi", "lata", "lavanya", "madhu", "madhuri", "mahima", "mala",
    "mamta", "manasi", "manisha", "manya", "maya", "meena", "meera", "megha", "minal",
    "mona", "monika", "monica", "mridula", "myrah", "nandini", "navya", "neelam", "neetu",
    "nidhi", "nikita", "nilam", "nirmala", "nitya", "pallavi", "parul", "payal", "pooja",
    "poonam", "pragya", "pranjal", "pratibha", "preeti", "prerna", "priyanka", "puja",
    "radha", "radhika", "ragini", "rajni", "rakhi", "rashmi", "rekha", "renu", "rhea",
    "richa", "riddhi", "rinki", "rintu", "ritika", "ritu", "riya", "rohini", "roshni",
    "ruchi", "ruchika", "rupa", "rupali", "saanvi", "sakshi", "sandhya", "sangeeta", "sanjana",
    "sapna", "sarika", "sarita", "seema", "shalini", "shreya", "shruti", "shubhi", "shweta",
    "siddhi", "smriti", "sneha", "sonal", "sonali", "sonam", "srishti", "stuti", "sudha",
    "suhani", "sukanya", "suman", "sunidhi", "sunita", "supriya", "surbhi", "sushma", "swati",
    "tanisha", "tanvi", "tara", "trisha", "tulsi", "uma", "upasana", "urvashi", "usha",
    "vaishnavi", "vandana", "vanya", "varsha", "vasudha", "vedika", "vibha", "vidya", "vinita",
    "vrinda", "yamini", "yashika", "yukti",
    # Western / global female names
    "emma", "olivia", "sophia", "sofia", "isabella", "mia", "amelia", "harper", "evelyn",
    "abigail", "emily", "elizabeth", "chloe", "ella", "grace", "victoria", "hannah", "lily",
    "natalie", "zoe", "zoey", "luna", "layla", "aria", "scarlett", "stella", "aurora",
    "violet", "claire", "lucy", "anna", "elena", "alice", "eva", "rachel", "laura", "jessica",
    "ashley", "amanda", "sarah", "jennifer", "nicole", "megan", "katie", "kate", "karen",
    "maria", "carmen", "paula", "julia", "clara", "nina", "rosa", "yuki", "sakura", "hana",
    "yuna", "mina", "jiwoo", "girl", "queen", "princess", "lady", "miss", "mrs", "mama", "mom",
})

_MALE_NAME_STEMS: frozenset[str] = frozenset({
    # South Asian / Indian / Muslim / Arabic male names & common handle stems
    "izaz", "ijju", "ejaz", "ijaz", "aamir", "amir", "aaron", "aarav", "abdul", "abdullah",
    "abhay", "abhi", "abhishek", "aditya", "adnan", "aftab", "ahmad", "ahmed", "ajay", "akash",
    "akhil", "akshay", "ali", "alok", "aman", "amar", "amit", "amjad", "anand", "anil",
    "anirudh", "ankit", "ankur", "anshul", "anuj", "anurag", "arafat", "arbaaz", "arif",
    "arjun", "armaan", "arman", "arnav", "arshad", "arun", "arvind", "aryan", "ashish",
    "ashok", "ashwin", "asif", "aslam", "atharv", "atif", "atul", "avinash", "ayaan", "ayan",
    "ayush", "azhar", "aziz", "babu", "balaji", "bharat", "bhaskar", "bilal", "chandan",
    "chetan", "chirag", "danish", "darshan", "deepak", "dev", "devansh", "dhruv", "dinesh",
    "divyansh", "faiz", "faizan", "faisal", "farhan", "farooq", "firoz", "ganesh", "gaurav",
    "gautam", "girish", "gopal", "govind", "gulshan", "hamza", "hanif", "hari", "harish",
    "harsh", "harsha", "harshad", "harshal", "hasan", "hassan", "hemant", "himanshu", "hitesh",
    "hrithik", "husain", "hussain", "ibrahim", "imran", "iqbal", "irfan", "ishaan", "ishan",
    "ismail", "jafar", "jagdish", "jai", "jatin", "javed", "jay", "jayant", "jayesh", "jitu",
    "junaid", "kabir", "kailash", "kamal", "kamran", "kapil", "karan", "karim", "kartik",
    "karthik", "kashif", "kaushik", "keshav", "khalid", "kishan", "kishore", "krishna",
    "kshitij", "kuldeep", "kunal", "laksh", "lakshay", "lalit", "lokesh", "madhav", "mahesh",
    "mahmood", "manav", "manish", "manoj", "mansoor", "mayank", "mazhar", "mehul", "mihir",
    "milan", "mohammad", "mohammed", "mohan", "mohd", "mohit", "mohsin", "mubarak", "mudassir",
    "mukesh", "mukul", "munna", "mustafa", "nadeem", "naeem", "nagesh", "naman", "narendra",
    "naresh", "nasir", "naveen", "navin", "nawaz", "neeraj", "nihal", "nikhil", "nilesh",
    "niraj", "nishant", "nitin", "nitish", "noman", "omar", "omkar", "osama", "pankaj",
    "paras", "paresh", "parth", "parvez", "pavan", "pawan", "piyush", "pradeep", "prakash",
    "pranav", "prasad", "prashant", "prateek", "pratik", "praveen", "pravin", "prem", "prince",
    "pulkit", "puneet", "punit", "qasim", "rafiq", "raghav", "rahil", "rahim", "rahman",
    "rahul", "raja", "rajan", "rajat", "rajeev", "rajesh", "rajiv", "raju", "rakesh", "raman",
    "ramesh", "ramiz", "ranbir", "ranjan", "ranjeet", "ranjit", "ranveer", "rashid", "ravi",
    "ravindra", "raza", "rehan", "reyansh", "rishi", "rishabh", "ritesh", "ritik", "rizwan",
    "rohan", "rohit", "ronak", "roshan", "rudra", "rupesh", "saad", "sachin", "saddam",
    "sagar", "sahil", "saif", "sajid", "salim", "salman", "samar", "samarth", "sameer",
    "samir", "sandeep", "sandip", "sanjay", "sanjeev", "sanket", "santosh", "saqib", "sarfaraz",
    "sarthak", "satish", "satyam", "saurabh", "saurav", "shabbir", "shadab", "shafiq", "shahbaz",
    "shahid", "shahnawaz", "shahrukh", "shaikh", "shakeel", "shakir", "shankar", "shantanu",
    "sharad", "shashank", "shekhar", "shiva", "shivam", "shivansh", "shoaib", "shreyas",
    "shrikant", "shubham", "siddharth", "siddhant", "sohail", "sohel", "soham", "somesh",
    "sonu", "sourabh", "sourav", "srijan", "subham", "subhash", "sudhanshu", "sudhir", "suhail",
    "sujal", "sujit", "sumit", "sunder", "sunil", "sunny", "suraj", "surendra", "suresh",
    "surya", "sushant", "sushil", "swapnil", "syed", "tabrez", "taha", "tahir", "tanmay",
    "tanveer", "tariq", "tarun", "taufiq", "tejas", "tushar", "uday", "umair", "umar", "umesh",
    "usman", "utkarsh", "vaibhav", "varun", "vasant", "vedant", "vicky", "vidit", "vijay",
    "vikas", "vikash", "vikram", "vikrant", "vimal", "vinay", "vineet", "vinod", "vipin",
    "vipul", "viraj", "virat", "vishal", "vishnu", "vivek", "waqar", "wasim", "waseem",
    "yash", "yashwant", "yasir", "yogesh", "yusuf", "yusuff", "yuvraj", "zaid", "zain",
    "zafar", "zahid", "zakir", "zeeshan", "zubair",
    # Western / global male names
    "liam", "noah", "oliver", "elijah", "james", "william", "benjamin", "lucas", "henry",
    "alexander", "mason", "michael", "ethan", "daniel", "jacob", "logan", "jackson", "levi",
    "sebastian", "mateo", "jack", "owen", "theodore", "aiden", "samuel", "joseph", "john",
    "david", "wyatt", "matthew", "luke", "asher", "carter", "julian", "grayson", "leo",
    "gabriel", "isaac", "lincoln", "anthony", "hudson", "dylan", "ezra", "thomas", "charles",
    "christopher", "jaxon", "maverick", "josiah", "andrew", "joshua", "nathan", "caleb",
    "ryan", "adrian", "miles", "eli", "nolan", "christian", "aaron", "cameron", "connor",
    "hunter", "jordan", "adam", "kevin", "jason", "brian", "eric", "mark", "paul", "steve",
    "peter", "george", "edward", "frank", "scott", "brandon", "justin", "tyler", "kyle",
    "max", "jake", "sam", "ben", "nick", "matt", "chris", "alex", "carlos", "diego", "miguel",
    "luis", "juan", "pedro", "marco", "luca", "kenji", "haruto", "ren", "kai", "boy", "king",
    "mr", "bro", "bhai", "dad", "papa",
})

_BRAND_NEUTRAL_WORDS: frozenset[str] = frozenset({
    "baking", "brain", "kitchen", "studio", "studios", "official", "gaming", "gamer",
    "games", "channel", "media", "news", "memes", "meme", "daily", "world", "club",
    "hub", "tv", "tech", "code", "dev", "ai", "bot", "art", "arts", "craft", "crafts",
    "food", "foodie", "recipes", "music", "beats", "films", "cinema", "vlogs", "vlog",
    "fitness", "travel", "clips", "shorts", "edits", "editz", "store", "shop", "brand",
    "team", "squad", "crew", "nation", "planet", "factory", "lab", "labs", "cafe",
    "bakery", "design", "designs", "photo", "photography", "pixel", "pixels", "chronicles",
    "citizen", "user", "viewer", "player", "account", "page",
})


def spoken_citizen_name(display_name: Any) -> str:
    """Strips numbers/digits from a username for natural voiceover callouts (`'ijju246' -> 'ijju'`).

    Falls back to the original cleaned name if removing digits leaves fewer than 2 letters.
    """
    raw = str(display_name or "").strip().lstrip("@")
    if not raw:
        return "founder"
    no_digits = re.sub(r"\d+", "", raw)
    cleaned = re.sub(r"[_\-\.\s]+", " ", no_digits).strip()
    letters_only = re.sub(r"[^A-Za-z]", "", cleaned)
    if len(letters_only) < 2:
        return raw
    return cleaned


def infer_gender_from_name(name: Any) -> str:
    """Offline heuristic returning `'female'`, `'male'`, or `'neutral'` from a public username/display name.

    Handles both spaced names (`'Priya Sharma'`) and concatenated IG/YT handles (`'mirfarhin02'`, `'ijju246'`).
    Brand/topic handles (e.g. `'thebakingbrain'`) return `'neutral'` so they render with balanced unisex styling.
    """
    raw = re.sub(r"\d+", " ", str(name or "").lower())
    tokens = [t for t in re.split(r"[^a-z]+", raw) if t]
    if not tokens:
        return "neutral"
    joined = "".join(tokens)

    # 1. Exact token match first (strongest signal: e.g. 'Priya', 'Rahul', 'ijju').
    for tok in tokens:
        if tok in _FEMALE_NAME_STEMS:
            return "female"
        if tok in _MALE_NAME_STEMS:
            return "male"

    # 2. Brand / topic page guard (e.g. 'thebakingbrain', 'pixelstudio') -> neutral unless an explicit name matched above.
    if any(bw in joined for bw in _BRAND_NEUTRAL_WORDS):
        return "neutral"

    # 3. Longest-stem substring match for concatenated handles (e.g. 'mirfarhin' -> 'farhin' [female], 'rinturehan' -> 'rintu'/'rehan').
    #    Prefer the earliest-appearing / longest personal name stem (`len >= 4`).
    best_fem = (0, 999)   # (length, start_index)
    for stem in _FEMALE_NAME_STEMS:
        if len(stem) >= 4:
            pos = joined.find(stem)
            if pos >= 0 and (len(stem) > best_fem[0] or (len(stem) == best_fem[0] and pos < best_fem[1])):
                best_fem = (len(stem), pos)
    best_male = (0, 999)
    for stem in _MALE_NAME_STEMS:
        if len(stem) >= 4:
            pos = joined.find(stem)
            if pos >= 0 and (len(stem) > best_male[0] or (len(stem) == best_male[0] and pos < best_male[1])):
                best_male = (len(stem), pos)

    if best_fem[0] > 0 or best_male[0] > 0:
        if best_fem[0] > best_male[0]:
            return "female"
        if best_male[0] > best_fem[0]:
            return "male"
        # Tie on stem length (e.g., 'rintu'[5]@0 vs 'rehan'[5]@5) -> first name wins!
        return "female" if best_fem[1] <= best_male[1] else "male"

    return "neutral"


def river_center_y(x: float) -> float:
    """Shared deterministic curve for the southern river so plots stay safely on dry land."""
    return 1965.0 - 0.095 * (x - PLAZA_X) + 88.0 * math.sin(x / 340.0)


def sanitize_display_name(raw_name: str, fallback_id: int = 0) -> str:
    """Sanitizes untrusted usernames to max 14 ASCII alphanumeric/space characters."""
    normalized = unicodedata.normalize("NFKD", str(raw_name or ""))
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    ascii_only = ascii_only.lstrip("@")
    alnum = re.sub(r"[^A-Za-z0-9 ]+", "", ascii_only)
    collapsed = re.sub(r"\s+", " ", alnum).strip()
    cleaned = collapsed[:14].strip()
    if len(re.sub(r"\s+", "", cleaned)) < 2:
        return f"Citizen{fallback_id}" if fallback_id > 0 else "Citizen"
    return cleaned


def is_spam_or_empty(text: str) -> bool:
    """Filters empty comments, URLs/links, scam solicitations, and repetitive character spam."""
    cleaned = re.sub(r"[\u200b-\u200f\ufeff\x00-\x1f\x7f]+", " ", str(text or "")).strip()
    if not cleaned:
        return True
    if not re.search(r"[A-Za-z0-9]", cleaned):
        return True
    if _URL_SPAM_RE.search(cleaned):
        return True
    if _REPEAT_CHAR_RE.search(cleaned):
        return True
    if len(cleaned) > 1200:
        return True
    return False


def _normalize_handle(value: str) -> str:
    ascii_only = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", ascii_only.lower())


def parse_referral(text: str) -> str:
    """Extracts the referred handle from `invited by @Name` (case-insensitive), or empty string."""
    match = _REFERRAL_RE.search(str(text or ""))
    if not match:
        return ""
    return _normalize_handle(match.group(1))


def parse_vote(text: str, option_a: str, option_b: str) -> str:
    """Returns 'a', 'b', or '' based on whichever active_vote hashtag appears first."""
    low = str(text or "").lower()
    opt_a = str(option_a or "").strip().lower()
    opt_b = str(option_b or "").strip().lower()
    pos_a = -1
    pos_b = -1
    if opt_a:
        m_a = re.search(rf"(?<!\w){re.escape(opt_a)}\b", low)
        if m_a:
            pos_a = m_a.start()
    if opt_b:
        m_b = re.search(rf"(?<!\w){re.escape(opt_b)}\b", low)
        if m_b:
            pos_b = m_b.start()
    if pos_a >= 0 and pos_b >= 0:
        return "a" if pos_a <= pos_b else "b"
    if pos_a >= 0:
        return "a"
    if pos_b >= 0:
        return "b"
    return ""


def compute_building_level(gold: int) -> int:
    """Every 30 gold upgrades building_level from 1 (Hut) up to 4 (Tower)."""
    return max(1, min(4, 1 + max(0, int(gold)) // 30))


def format_building_name(display_name: str, level: int) -> str:
    title = BUILDING_TITLES.get(max(1, min(4, int(level))), "Hut")
    return f"{display_name}'s {title}"


def _find_open_plot(state: dict[str, Any]) -> tuple[int, int]:
    """Finds a deterministic non-overlapping (x, y) plot spiraling outward from the town square."""
    occupied: list[tuple[float, float]] = []
    for c in (state.get("citizens") or {}).values():
        if isinstance(c, dict) and "x" in c and "y" in c:
            occupied.append((float(c["x"]), float(c["y"])))
    for m in state.get("monuments") or []:
        if isinstance(m, dict) and "x" in m and "y" in m:
            occupied.append((float(m["x"]), float(m["y"])))
    for d in state.get("districts") or []:
        if isinstance(d, dict) and "x" in d and "y" in d:
            occupied.append((float(d["x"]), float(d["y"])))
    for cr in state.get("custom_resources") or []:
        if isinstance(cr, dict) and "x" in cr and "y" in cr:
            occupied.append((float(cr["x"]), float(cr["y"])))

    # Keep central monument anchor points and quadrant district slots reserved even before unlocked.
    cave_x, cave_y = PLAZA_X, PLAZA_Y - 125
    reserved = [
        (PLAZA_X, PLAZA_Y),
        (cave_x, cave_y),
        (PLAZA_X, PLAZA_Y - 400),
        (PLAZA_X + 235, PLAZA_Y + 10),
        (PLAZA_X + 245, PLAZA_Y - 220),
        (PLAZA_X - 235, PLAZA_Y + 10),
        (PLAZA_X, PLAZA_Y + 210),
    ]
    occupied.extend(reserved)
    district_anchors = [
        (660, 920),
        (1740, 920),
        (660, 1480),
        (1740, 1480),
        (560, 620),
        (1840, 620),
    ]

    golden_angle = 2.399963229728653
    # Preserve early-day spiral aesthetics first; step down spacing smoothly for 500-4,500+ megacities.
    n_occ = len(occupied)
    spacings = (MIN_PLOT_SPACING, 108, 86, 64, 48, 36, 28, 22) if n_occ < 260 else (86, 64, 48, 36, 28, 22, 16)
    for spacing in spacings:
        cell = float(spacing)
        spacing_sq = cell * cell
        cave_clear_sq = (188.0 if spacing >= 48 else 168.0) ** 2
        grid: dict[tuple[int, int], list[tuple[float, float]]] = {}
        for ox, oy in occupied:
            key = (int(ox // cell), int(oy // cell))
            grid.setdefault(key, []).append((ox, oy))
        margin_x = 230 if spacing >= 64 else 95
        margin_y = 250 if spacing >= 64 else 110
        max_idx = 2200 if spacing >= 64 else 4800
        step_r = 36.5 if spacing >= 64 else (22.0 if spacing >= 36 else 15.5)
        for idx in range(1, max_idx):
            radius = 278.0 + step_r * math.sqrt(idx)
            angle = idx * golden_angle + 0.42
            x = int(round(PLAZA_X + radius * math.cos(angle)))
            y = int(round(PLAZA_Y + radius * math.sin(angle)))
            if x < margin_x or x > WORLD_SIZE - margin_x or y < margin_y or y > WORLD_SIZE - 260:
                continue
            # Keep clear of the central plaza, the preserved Day 1 rock cave, and the 4 main avenues.
            if math.hypot(x - PLAZA_X, y - PLAZA_Y) < 270:
                continue
            if (x - cave_x) ** 2 + (y - cave_y) ** 2 < cave_clear_sq:
                continue
            if abs(x - PLAZA_X) < 82 or abs(y - PLAZA_Y) < 82:
                continue
            # Keep clear of scenic quadrant vote district pads.
            if any((x - dx) ** 2 + (y - dy) ** 2 < 170 * 170 for dx, dy in district_anchors):
                continue
            # Keep safely north of the meandering southern river.
            if y > river_center_y(x) - 165:
                continue
            gx, gy = int(x // cell), int(y // cell)
            hit = False
            for nx in (gx - 1, gx, gx + 1):
                for ny in (gy - 1, gy, gy + 1):
                    bucket = grid.get((nx, ny))
                    if bucket and any((x - ox) ** 2 + (y - oy) ** 2 < spacing_sq for ox, oy in bucket):
                        hit = True
                        break
                if hit:
                    break
            if not hit:
                return x, y
    # Deterministic spread fallback if map is completely saturated (>5,000 plots).
    idx_fb = n_occ + 1
    ang_fb = idx_fb * golden_angle
    rad_fb = 310.0 + ((idx_fb * 47) % 680)
    fx = int(max(120, min(WORLD_SIZE - 120, PLAZA_X + rad_fb * math.cos(ang_fb))))
    fy = int(max(130, min(int(river_center_y(fx) - 175), PLAZA_Y + rad_fb * math.sin(ang_fb))))
    return fx, fy


def _assign_job(citizen_id: int, era: str) -> str:
    pool = JOBS_BY_ERA.get(era) or JOBS_BY_ERA["Stone Age"]
    return pool[(max(1, citizen_id) - 1) % len(pool)]


def _lookup_inviter(citizens: dict[str, dict[str, Any]], ref_norm: str, exclude_key: str) -> str | None:
    if not ref_norm:
        return None
    for key, c in citizens.items():
        if key == exclude_key or not isinstance(c, dict):
            continue
        if _normalize_handle(c.get("display_name", "")) == ref_norm:
            return key
        raw_handle = key.split(":", 1)[1] if ":" in key else key
        if _normalize_handle(raw_handle) == ref_norm:
            return key
    return None


def fetch_youtube_comments(video_ids: list[str]) -> list[dict[str, str]]:
    """Fetches top-level comments from YouTube Data API v3 using OAuth refresh credentials."""
    client_id = (os.environ.get("YT_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("YT_CLIENT_SECRET") or "").strip()
    refresh_token = (os.environ.get("YT_REFRESH_TOKEN") or "").strip()
    clean_ids = [v.strip() for v in video_ids if _SAFE_YT_VIDEO_ID.match(str(v or "").strip())]
    if not clean_ids:
        return []
    if not (client_id and client_secret and refresh_token):
        print("[WARN] YouTube OAuth env vars (YT_CLIENT_ID/YT_CLIENT_SECRET/YT_REFRESH_TOKEN) missing; skipping YouTube fetch.")
        return []

    try:
        from google.auth.transport.requests import Request as GoogleAuthRequest
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
    except ImportError as exc:
        print(f"[WARN] Google API client libraries unavailable ({exc}); skipping YouTube fetch.")
        return []

    try:
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
        )
        creds.refresh(GoogleAuthRequest())
        youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    except Exception as exc:
        print(f"[WARN] YouTube OAuth initialization failed: {_redact(exc)}")
        return []

    results: list[dict[str, str]] = []
    for vid in clean_ids:
        page_token = None
        fetched_for_video = 0
        while fetched_for_video < 300:
            try:
                req = youtube.commentThreads().list(
                    part="snippet",
                    videoId=vid,
                    maxResults=100,
                    textFormat="plainText",
                    order="time",
                    pageToken=page_token,
                )
                resp = req.execute()
            except Exception as exc:
                print(f"[WARN] Failed fetching YouTube comments for {vid}: {_redact(exc)}")
                break
            items = resp.get("items") or []
            for item in items:
                top = (item.get("snippet") or {}).get("topLevelComment") or {}
                snip = top.get("snippet") or {}
                author_ch = ((snip.get("authorChannelId") or {}).get("value") or "").strip()
                author_name = str(snip.get("authorDisplayName") or "").strip()
                text = str(snip.get("textDisplay") or "").strip()
                if not author_ch:
                    author_ch = _normalize_handle(author_name)
                if not author_ch:
                    continue
                results.append({
                    "platform": "yt",
                    "user_id": author_ch,
                    "display_name": author_name,
                    "video_key": f"yt:{vid}",
                    "text": text,
                    "like_count": max(0, int(snip.get("likeCount") or 0)),
                })
                fetched_for_video += 1
            page_token = resp.get("nextPageToken")
            if not page_token or not items:
                break
    print(f"[INFO] Fetched {len(results)} raw YouTube comment(s) from {len(clean_ids)} video(s).")
    return results


def fetch_instagram_comments(media_ids: list[str]) -> list[dict[str, str]]:
    """Fetches comments from Instagram Graph API; logs warning and continues cleanly on any error."""
    token = (os.environ.get("IG_ACCESS_TOKEN") or "").strip()
    ig_user_id = (os.environ.get("IG_USER_ID") or "").strip()
    if not (token and ig_user_id):
        print("[INFO] IG_ACCESS_TOKEN or IG_USER_ID not configured; continuing with YouTube comments only.")
        return []
    if not _SAFE_IG_ID.match(ig_user_id):
        print("[WARN] IG_USER_ID has invalid format; skipping Instagram comment fetch.")
        return []
    if requests is None:
        print("[WARN] requests package unavailable; skipping Instagram comment fetch.")
        return []

    clean_ids = [m.strip() for m in media_ids if _SAFE_IG_ID.match(str(m or "").strip())]
    headers = {"Authorization": f"Bearer {token}"}

    # If published_videos had no explicit IG IDs yet, inspect up to 3 recent Reels gracefully.
    if not clean_ids:
        try:
            r = requests.get(
                f"{IG_GRAPH_BASE}/{ig_user_id}/media",
                headers=headers,
                params={"fields": "id,media_type", "limit": 3},
                timeout=HTTP_TIMEOUT_S,
            )
            if r.status_code == 200:
                for entry in (r.json().get("data") or []):
                    mid = str(entry.get("id") or "").strip()
                    if _SAFE_IG_ID.match(mid):
                        clean_ids.append(mid)
            else:
                print(f"[WARN] Instagram recent media lookup returned HTTP {r.status_code}; continuing with YouTube only.")
                return []
        except Exception as exc:
            print(f"[WARN] Instagram media lookup failed ({_redact(exc)}); continuing with YouTube only.")
            return []

    results: list[dict[str, str]] = []
    for mid in clean_ids[:3]:
        try:
            r = requests.get(
                f"{IG_GRAPH_BASE}/{mid}/comments",
                headers=headers,
                params={"fields": "id,username,text,timestamp,like_count", "limit": 100},
                timeout=HTTP_TIMEOUT_S,
            )
            if r.status_code != 200:
                print(f"[WARN] Instagram comments for {mid} returned HTTP {r.status_code} (token expired or restricted); continuing gracefully.")
                continue
            payload = r.json()
            for entry in (payload.get("data") or []):
                username = str(entry.get("username") or "").strip()
                text = str(entry.get("text") or "").strip()
                norm_u = _normalize_handle(username)
                if not norm_u:
                    continue
                results.append({
                    "platform": "ig",
                    "user_id": norm_u,
                    "display_name": username,
                    "video_key": f"ig:{mid}",
                    "text": text,
                    "like_count": max(0, int(entry.get("like_count") or 0)),
                })
        except Exception as exc:
            print(f"[WARN] Instagram comments fetch failed for {mid} ({_redact(exc)}); continuing gracefully.")
    print(f"[INFO] Fetched {len(results)} raw Instagram comment(s) from {len(clean_ids[:3])} reel(s).")
    return results


def build_mock_comments(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Generates 15 realistic mock comments including returning users, referrals, tech votes, and map requests."""
    vote = state.get("active_vote") or {}
    opt_a = str(vote.get("option_a") or "#FARM")
    opt_b = str(vote.get("option_b") or "#FORT")
    season_tag = int(state.get("season", 1))
    day_tag = int(state.get("day", 0)) + 1
    vid_a = f"yt:mock_s{season_tag}_ep_{day_tag}_a"
    vid_b = f"yt:mock_s{season_tag}_ep_{day_tag}_b"
    ig_a = f"ig:mock_s{season_tag}_reel_{day_tag}"
    return [
        {"platform": "yt", "user_id": "UC_rahul_01", "display_name": "Rahul", "video_key": vid_a, "text": f"First citizen reporting for duty! {opt_a}", "like_count": 18},
        {"platform": "yt", "user_id": "UC_maya_02", "display_name": "Maya", "video_key": vid_a, "text": f"Build defenses fast! {opt_b}", "like_count": 14},
        {"platform": "ig", "user_id": "kaito_dev", "display_name": "Kaito", "video_key": ig_a, "text": f"Joining the village! invited by @Rahul {opt_a}", "like_count": 9},
        {"platform": "yt", "user_id": "UC_sofia_04", "display_name": "Sofia", "video_key": vid_a, "text": f"Let us feed the city and plant a berry grove! {opt_a}", "like_count": 22},
        {"platform": "ig", "user_id": "liam_builds", "display_name": "Liam", "video_key": ig_a, "text": f"invited by @Maya protect the walls! {opt_b}", "like_count": 7},
        {"platform": "yt", "user_id": "UC_aisha_06", "display_name": "Aisha", "video_key": vid_a, "text": f"Claiming my hut right by the plaza {opt_a}", "like_count": 5},
        {"platform": "yt", "user_id": "UC_diego_07", "display_name": "Diego", "video_key": vid_a, "text": f"Stone walls save lives {opt_b}", "like_count": 6},
        {"platform": "ig", "user_id": "priya_art", "display_name": "Priya", "video_key": ig_a, "text": f"So cool! invited by @Rahul {opt_a}", "like_count": 11},
        {"platform": "yt", "user_id": "UC_noah_09", "display_name": "Noah", "video_key": vid_a, "text": f"Count me in, please add a tranquil pond! {opt_a}", "like_count": 16},
        {"platform": "yt", "user_id": "UC_zara_10", "display_name": "Zara", "video_key": vid_a, "text": f"Hold the line! {opt_b}", "like_count": 4},
        {"platform": "ig", "user_id": "lucas_xp", "display_name": "Lucas", "video_key": ig_a, "text": f"Excited for Day {day_tag}! invited by @Sofia {opt_a}", "like_count": 8},
        {"platform": "yt", "user_id": "UC_hana_12", "display_name": "Hana", "video_key": vid_a, "text": f"Watching every day, build solar panels please! {opt_b}", "like_count": 19},
        # Returning comments on a second video (streak +1, +10 gold, upgrades triggered)
        {"platform": "yt", "user_id": "UC_rahul_01", "display_name": "Rahul", "video_key": vid_b, "text": f"Back again to expand my empire! {opt_a}", "like_count": 10},
        {"platform": "yt", "user_id": "UC_maya_02", "display_name": "Maya", "video_key": vid_b, "text": f"Checking on my fortress {opt_b}", "like_count": 8},
        {"platform": "yt", "user_id": "UC_arjun_15", "display_name": "Arjun", "video_key": vid_b, "text": f"invited by @Kaito let us grow fast {opt_a}", "like_count": 5},
    ]


def process_comments(state: dict[str, Any], raw_comments: list[dict[str, str]]) -> dict[str, Any]:
    """Applies comment parsing, deduplication, spawns, upgrades, referrals, and vote counting."""
    upcoming_day = int(state.get("day", 0)) + 1
    era = str(state.get("era") or "Stone Age")
    citizens: dict[str, dict[str, Any]] = state.setdefault("citizens", {})
    seen_map: dict[str, list[str]] = state.setdefault("seen_video_users", {})
    vote = state.setdefault("active_vote", {
        "prompt": "Comment #FARM or #FORT",
        "option_a": "#FARM",
        "option_b": "#FORT",
        "votes_a": 0,
        "votes_b": 0,
    })

    new_citizens: list[dict[str, Any]] = []
    returning_citizens: list[dict[str, Any]] = []
    upgrades: list[dict[str, Any]] = []
    referrals: list[dict[str, Any]] = []
    daily_referrals_awarded: dict[str, int] = {}
    restored: list[str] = []
    revived: list[dict[str, Any]] = []
    commenters_today: set[str] = set()
    voted_users: set[str] = set()
    votes_added_a = 0
    votes_added_b = 0
    skipped_spam = 0
    skipped_duplicate = 0
    candidate_comments: list[dict[str, Any]] = []

    for raw in raw_comments:
        platform = str(raw.get("platform") or "").strip().lower()
        if platform not in ("yt", "ig"):
            continue
        uid = str(raw.get("user_id") or "").strip()
        video_key = str(raw.get("video_key") or "unknown").strip()
        text = str(raw.get("text") or "")
        if not uid:
            continue
        if is_spam_or_empty(text):
            skipped_spam += 1
            continue

        norm_uid = re.sub(r"[^A-Za-z0-9_.-]", "", uid)[:64]
        if not norm_uid:
            continue
        user_key = f"{platform}:{norm_uid}"

        # Enforce max 1 qualifying comment per user per video.
        video_seen = seen_map.setdefault(video_key, [])
        if user_key in video_seen:
            skipped_duplicate += 1
            continue
        video_seen.append(user_key)
        commenters_today.add(user_key)
        raw_likes = raw.get("like_count", 0)
        try:
            like_count = max(0, int(raw_likes or 0))
        except (TypeError, ValueError):
            like_count = 0

        is_new = user_key not in citizens
        if is_new:
            raw_handle = _normalize_handle(raw.get("display_name", ""))
            if raw_handle:
                for exist_key in list(citizens.keys()):
                    exist_c = citizens[exist_key]
                    if (
                        isinstance(exist_c, dict)
                        and str(exist_c.get("platform") or "") == platform
                        and not exist_key.startswith("yt:UC")
                        and _normalize_handle(exist_c.get("display_name", "")) == raw_handle
                    ):
                        citizens[user_key] = citizens.pop(exist_key)
                        is_new = False
                        break
        if is_new:
            cid = int(state.get("next_citizen_id", 1))
            state["next_citizen_id"] = cid + 1
            display_name = sanitize_display_name(raw.get("display_name", ""), fallback_id=cid)
            x, y = _find_open_plot(state)
            job = _assign_job(cid, era)
            cur_season = int(state.get("season", 1))
            cur_season_len = int(state.get("season_length") or (70 if cur_season == 1 else (35 if cur_season == 2 else 49)))
            will_rollover = int(state.get("day", 0)) >= cur_season_len
            eff_season = cur_season + 1 if will_rollover else cur_season
            eff_day = 1 if will_rollover else upcoming_day
            is_og = eff_day <= 7
            legacy_badges = [f"S{eff_season} OG"] if is_og else []
            citizen = {
                "id": cid,
                "display_name": display_name,
                "platform": platform,
                "dynasty_gen": 1,
                "streak": 1,
                "total_comments": 1,
                "gold": 0,
                "job": job,
                "x": x,
                "y": y,
                "building_level": 1,
                "building_name": format_building_name(display_name, 1),
                "last_seen_day": eff_day,
                "referrals_count": 0,
                "season_referrals": 0,
                "status": "active",
                "hero_badges": 0,
                "is_og": is_og,
                "seasons_survived": 1,
                "legacy_badges": legacy_badges,
            }
            citizens[user_key] = citizen
            new_citizens.append({
                "key": user_key,
                "id": cid,
                "display_name": display_name,
                "platform": platform,
                "job": job,
                "x": x,
                "y": y,
                "is_og": is_og,
            })
        else:
            citizen = citizens[user_key]
            old_level = int(citizen.get("building_level", 1))
            prev_status = str(citizen.get("status") or "active")
            was_ruined = prev_status == "ruined"
            was_fallen = prev_status == "fallen"
            citizen["streak"] = int(citizen.get("streak", 0)) + 1
            citizen["total_comments"] = int(citizen.get("total_comments", 0)) + 1
            citizen["gold"] = int(citizen.get("gold", 0)) + 10 + (REVIVAL_BONUS_GOLD if was_fallen else 0)
            citizen["last_seen_day"] = upcoming_day
            citizen["status"] = "active"
            if was_ruined:
                restored.append(str(citizen["display_name"]))
            if was_fallen:
                fallen_battle = str(citizen.pop("fallen_battle", "") or "")
                citizen.pop("fallen_day", None)
                citizen["hero_badges"] = int(citizen.get("hero_badges", 0)) + 1
                citizen["revivals_count"] = int(citizen.get("revivals_count", 0)) + 1
                revived.append({
                    "key": user_key,
                    "id": int(citizen["id"]),
                    "display_name": str(citizen["display_name"]),
                    "bonus_gold": REVIVAL_BONUS_GOLD,
                    "from_battle": fallen_battle,
                })
            new_level = compute_building_level(citizen["gold"])
            if new_level > old_level:
                citizen["building_level"] = new_level
                if str(citizen.get("house_type") or "").strip().lower() == "stone_burrow" or str(citizen.get("material") or "").strip().lower() == "stone":
                    citizen["house_type"] = "stone_burrow"
                    citizen["material"] = "stone"
                    citizen["building_name"] = f"{citizen['display_name']}'s Stone Burrow"
                else:
                    citizen["building_name"] = format_building_name(citizen["display_name"], new_level)
                upgrades.append({
                    "key": user_key,
                    "id": int(citizen["id"]),
                    "display_name": citizen["display_name"],
                    "from_level": old_level,
                    "to_level": new_level,
                    "building_name": citizen["building_name"],
                    "x": int(citizen["x"]),
                    "y": int(citizen["y"]),
                })
            returning_citizens.append({
                "key": user_key,
                "id": int(citizen["id"]),
                "display_name": citizen["display_name"],
                "streak": int(citizen["streak"]),
                "gold": int(citizen["gold"]),
                "restored": was_ruined,
                "revived": was_fallen,
            })

        # Referral parser (Option #1 anti-exploit):
        # Brand-new citizen typing "invited by @Name" awards +25g to inviter (max 2/day, 10/season)
        # and +0g to the newcomer. Capped referrals still increment lifetime `referrals_count`.
        if is_new:
            ref_norm = parse_referral(text)
            inviter_key = _lookup_inviter(citizens, ref_norm, exclude_key=user_key) if ref_norm else None
            if inviter_key is not None:
                inviter = citizens[inviter_key]
                inviter["referrals_count"] = int(inviter.get("referrals_count", 0)) + 1
                daily_used = daily_referrals_awarded.get(inviter_key, 0)
                season_used = int(inviter.get("season_referrals", 0))
                if daily_used < MAX_REFERRALS_PER_DAY and season_used < MAX_REFERRALS_PER_SEASON:
                    inviter_award = REFERRAL_INVITER_GOLD
                    daily_referrals_awarded[inviter_key] = daily_used + 1
                    inviter["season_referrals"] = season_used + 1
                    inv_old_lvl = int(inviter.get("building_level", 1))
                    inviter["gold"] = int(inviter.get("gold", 0)) + inviter_award
                    inv_new_lvl = compute_building_level(inviter["gold"])
                    if inv_new_lvl > inv_old_lvl:
                        inviter["building_level"] = inv_new_lvl
                        if str(inviter.get("house_type") or "").strip().lower() == "stone_burrow" or str(inviter.get("material") or "").strip().lower() == "stone":
                            inviter["house_type"] = "stone_burrow"
                            inviter["material"] = "stone"
                            inviter["building_name"] = f"{inviter['display_name']}'s Stone Burrow"
                        else:
                            inviter["building_name"] = format_building_name(inviter["display_name"], inv_new_lvl)
                        upgrades.append({
                            "key": inviter_key,
                            "id": int(inviter["id"]),
                            "display_name": inviter["display_name"],
                            "from_level": inv_old_lvl,
                            "to_level": inv_new_lvl,
                            "building_name": inviter["building_name"],
                            "x": int(inviter["x"]),
                            "y": int(inviter["y"]),
                        })
                else:
                    inviter_award = 0
                    inviter["season_referrals"] = season_used

                referrals.append({
                    "inviter": inviter["display_name"],
                    "invitee": citizen["display_name"],
                    "inviter_gold": inviter_award,
                    "invitee_gold": REFERRAL_INVITEE_GOLD,
                    "capped": inviter_award == 0,
                })

        # Record compact sanitized comment text for downstream map-request analysis (analyze_requests.py).
        candidate_comments.append({
            "user_key": user_key,
            "display_name": str(citizen.get("display_name") or ""),
            "platform": platform,
            "like_count": like_count,
            "text": re.sub(r"\s+", " ", text).strip()[:240],
        })

        # Tech vote parser: max 1 vote per unique user in a single daily cycle.
        if user_key not in voted_users:
            choice = parse_vote(text, vote.get("option_a", ""), vote.get("option_b", ""))
            if choice == "a":
                vote["votes_a"] = int(vote.get("votes_a", 0)) + 1
                votes_added_a += 1
                voted_users.add(user_key)
            elif choice == "b":
                vote["votes_b"] = int(vote.get("votes_b", 0)) + 1
                votes_added_b += 1
                voted_users.add(user_key)

    # Keep only the 12 most recent video dedupe keys so world_state.json stays compact.
    if len(seen_map) > 12:
        for old_k in list(seen_map.keys())[:-12]:
            del seen_map[old_k]

    state["total_population"] = len(citizens)
    # Deduplicate upgrade list keeping highest to_level per citizen for cleaner spotlights.
    best_upgrades: dict[str, dict[str, Any]] = {}
    for up in upgrades:
        prev = best_upgrades.get(up["key"])
        if prev is None or up["to_level"] > prev["to_level"]:
            best_upgrades[up["key"]] = up

    return {
        "upcoming_day": upcoming_day,
        "raw_count": len(raw_comments),
        "skipped_spam": skipped_spam,
        "skipped_duplicate": skipped_duplicate,
        "new_citizens": new_citizens,
        "returning_citizens": returning_citizens,
        "upgrades": list(best_upgrades.values()),
        "referrals": referrals,
        "restored": restored,
        "revived": revived,
        "commenters_today": sorted(commenters_today),
        "votes_added_a": votes_added_a,
        "votes_added_b": votes_added_b,
        "candidate_comments": candidate_comments,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch YouTube & Instagram comments for Comment Civilization.")
    parser.add_argument("--state", default=str(DEFAULT_STATE_PATH), help="Path to world_state.json")
    parser.add_argument("--events-out", default=str(DEFAULT_EVENTS_PATH), help="Path to write daily_events.json")
    parser.add_argument("--mock", action="store_true", help="Inject 15 realistic mock comments (no live API calls)")
    args = parser.parse_args(argv)

    state_path = Path(args.state)
    events_path = Path(args.events_out)
    state = load_json(state_path)

    if args.mock:
        raw_comments = build_mock_comments(state)
        print(f"[MOCK] Injected {len(raw_comments)} mock comments for Day {int(state.get('day', 0)) + 1}.")
    else:
        published = (state.get("published_videos") or [])[-3:]
        yt_ids = [str(v.get("youtube_id") or "").strip() for v in published if isinstance(v, dict)]
        ig_ids = [str(v.get("instagram_id") or "").strip() for v in published if isinstance(v, dict)]
        raw_comments = []
        raw_comments.extend(fetch_youtube_comments(yt_ids))
        raw_comments.extend(fetch_instagram_comments(ig_ids))
        if not published:
            print("[INFO] No published_videos yet (Day 0 launch); starting with 0 live comments.")

    events = process_comments(state, raw_comments)
    save_json_atomic(state_path, state)
    save_json_atomic(events_path, events)

    print(
        f"[OK] Day {events['upcoming_day']} ingest complete: "
        f"+{len(events['new_citizens'])} new, {len(events['returning_citizens'])} returning, "
        f"{len(events['upgrades'])} upgrades, {len(events['referrals'])} referrals, "
        f"votes +{events['votes_added_a']}/+{events['votes_added_b']}, "
        f"pop={state['total_population']} (next Citizen #{state['next_citizen_id']})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
