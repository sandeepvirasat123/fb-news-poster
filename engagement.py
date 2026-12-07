"""
Fan-engagement posts (used when there is no fresh news) and auto-replies to comments.

Facts here are hand-picked, well-established cricket history, so nothing false gets posted.
Add your own: copy a line and change the text. Each item needs a unique "id".
"""

import json
import os
import random
import re
import urllib.request

# ------------------------------------------------------------------ post bank
FACTS = [  # label "DID YOU KNOW?"
    ("f01", "Sachin Tendulkar is the only player with 100 international centuries",
     "सचिन तेंदुलकर इकलौते खिलाड़ी हैं जिनके नाम 100 अंतरराष्ट्रीय शतक हैं।"),
    ("f02", "Rohit Sharma's 264 vs Sri Lanka (2014) is the highest score in ODI history",
     "रोहित शर्मा का 264 (श्रीलंका के खिलाफ, 2014) वनडे इतिहास का सबसे बड़ा स्कोर है।"),
    ("f03", "Brian Lara's 400* vs England (2004) is still the highest score in Test cricket",
     "ब्रायन लारा का 400* (इंग्लैंड के खिलाफ, 2004) आज भी टेस्ट का सबसे बड़ा स्कोर है।"),
    ("f04", "Anil Kumble took all 10 wickets in an innings vs Pakistan in Delhi, 1999",
     "अनिल कुंबले ने 1999 में दिल्ली में पाकिस्तान के खिलाफ एक पारी में सभी 10 विकेट लिए थे।"),
    ("f05", "Yuvraj Singh hit six sixes in an over off Stuart Broad at the 2007 T20 World Cup",
     "युवराज सिंह ने 2007 टी20 वर्ल्ड कप में स्टुअर्ट ब्रॉड के एक ओवर में 6 छक्के लगाए थे।"),
    ("f06", "India won their first World Cup in 1983, beating West Indies in the final at Lord's",
     "भारत ने 1983 में लॉर्ड्स में वेस्टइंडीज को हराकर पहला वर्ल्ड कप जीता था।"),
    ("f07", "Muttiah Muralitharan has 800 Test wickets, the most by any bowler",
     "मुथैया मुरलीधरन के नाम 800 टेस्ट विकेट हैं, जो किसी भी गेंदबाज़ से ज़्यादा हैं।"),
    ("f08", "Rohit Sharma has three ODI double centuries, more than anyone else",
     "रोहित शर्मा के नाम वनडे में तीन दोहरे शतक हैं, किसी भी खिलाड़ी से ज़्यादा।"),
    ("f09", "MS Dhoni was the first captain to win the T20 World Cup, ODI World Cup and Champions Trophy",
     "एमएस धोनी टी20 वर्ल्ड कप, वनडे वर्ल्ड कप और चैंपियंस ट्रॉफी जीतने वाले पहले कप्तान बने।"),
    ("f10", "Virat Kohli became the first batter to score 50 ODI centuries, in the 2023 World Cup semi-final",
     "विराट कोहली 2023 वर्ल्ड कप सेमीफाइनल में 50 वनडे शतक लगाने वाले पहले बल्लेबाज़ बने।"),
    ("f11", "Don Bradman finished with a Test batting average of 99.94",
     "डॉन ब्रैडमैन का टेस्ट औसत 99.94 रहा, जो आज तक कोई छू नहीं पाया।"),
    ("f12", "Jim Laker took 19 wickets in one Test, vs Australia at Old Trafford in 1956",
     "जिम लेकर ने 1956 में ऑस्ट्रेलिया के खिलाफ एक ही टेस्ट में 19 विकेट लिए थे।"),
    ("f13", "Sachin Tendulkar played 200 Tests, the most by any cricketer",
     "सचिन तेंदुलकर ने 200 टेस्ट खेले, जो किसी भी क्रिकेटर से ज़्यादा हैं।"),
    ("f14", "The first ever Test match was played in Melbourne in 1877, Australia vs England",
     "पहला टेस्ट मैच 1877 में मेलबर्न में ऑस्ट्रेलिया और इंग्लैंड के बीच खेला गया था।"),
    ("f15", "The first ODI was played in 1971 in Melbourne, Australia vs England",
     "पहला वनडे 1971 में मेलबर्न में ऑस्ट्रेलिया और इंग्लैंड के बीच खेला गया था।"),
    ("f16", "Sachin Tendulkar scored the first double century in men's ODIs: 200* vs South Africa, 2010",
     "पुरुष वनडे का पहला दोहरा शतक सचिन ने 2010 में दक्षिण अफ्रीका के खिलाफ लगाया (200*)।"),
    ("f17", "Kapil Dev's 175* vs Zimbabwe at the 1983 World Cup came after India were 17 for 5",
     "1983 वर्ल्ड कप में भारत 17/5 पर था, तब कपिल देव ने ज़िम्बाब्वे के खिलाफ 175* बनाए।"),
    ("f18", "Australia have won the men's ODI World Cup six times, more than any other team",
     "ऑस्ट्रेलिया ने पुरुष वनडे वर्ल्ड कप 6 बार जीता है, सबसे ज़्यादा।"),
    ("f19", "Glenn Maxwell's 201* vs Afghanistan (2023 World Cup) was the first ODI double century in a chase",
     "ग्लेन मैक्सवेल का 201* (2023 वर्ल्ड कप, अफगानिस्तान) रन चेज़ में पहला वनडे दोहरा शतक था।"),
    ("f20", "Shane Warne's first Ashes ball, to Mike Gatting in 1993, is called the Ball of the Century",
     "शेन वॉर्न की 1993 एशेज की पहली गेंद (माइक गैटिंग को) 'बॉल ऑफ द सेंचुरी' कहलाती है।"),
    ("f21", "MS Dhoni sealed the 2011 World Cup final at Wankhede with a six",
     "एमएस धोनी ने 2011 वर्ल्ड कप फाइनल वानखेड़े में छक्का लगाकर जिताया था।"),
    ("f22", "India won the first ever T20 World Cup in 2007, beating Pakistan in the final",
     "भारत ने 2007 में पहला टी20 वर्ल्ड कप फाइनल में पाकिस्तान को हराकर जीता था।"),
]

QUESTIONS = [  # label "FAN QUESTION" / "YOUR PICK"
    ("q01", "FAN QUESTION", "Who is the greatest ODI finisher of all time?", "अब तक का सबसे बेहतरीन वनडे फिनिशर कौन?"),
    ("q02", "YOUR PICK", "Sachin or Virat: who is the better ODI batter?", "सचिन या विराट: वनडे में बेहतर बल्लेबाज़ कौन?"),
    ("q03", "FAN QUESTION", "Who is India's best captain ever?", "भारत का अब तक का सबसे अच्छा कप्तान कौन?"),
    ("q04", "YOUR PICK", "Test, ODI or T20: which format do you love most?", "टेस्ट, वनडे या टी20: आपका पसंदीदा फॉर्मेट?"),
    ("q05", "FAN QUESTION", "Who is the best fast bowler India has ever produced?", "भारत का अब तक का सबसे बेहतरीन तेज़ गेंदबाज़ कौन?"),
    ("q06", "FAN QUESTION", "Which IPL team do you support?", "आप किस IPL टीम को सपोर्ट करते हैं?"),
    ("q07", "FAN QUESTION", "Your most unforgettable Indian cricket moment?", "भारतीय क्रिकेट का आपका सबसे यादगार पल?"),
    ("q08", "YOUR PICK", "Dhoni's 2011 winning six or Yuvraj's six sixes: which gives you more goosebumps?",
     "धोनी का 2011 वाला छक्का या युवराज के 6 छक्के: किसने ज़्यादा रोमांच दिया?"),
    ("q09", "FAN QUESTION", "Which young player will become India's next legend?", "कौन सा युवा खिलाड़ी भारत का अगला लीजेंड बनेगा?"),
    ("q10", "FAN QUESTION", "Rate your love for cricket from 1 to 10!", "क्रिकेट से अपने प्यार को 1 से 10 में रेट करें!"),
    ("q11", "FAN QUESTION", "Whose batting style did you copy in gully cricket?", "गली क्रिकेट में आप किसकी बल्लेबाज़ी कॉपी करते थे?"),
    ("q12", "YOUR PICK", "Spin or pace: what wins more Tests in India?", "स्पिन या पेस: भारत में टेस्ट कौन ज़्यादा जिताता है?"),
    ("q13", "FAN QUESTION", "Who is the best fielder you have ever watched?", "आपने अब तक का सबसे बेहतरीन फील्डर किसे देखा?"),
    ("q14", "FAN QUESTION", "Which Test innings is the best you have ever watched?", "आपकी देखी सबसे शानदार टेस्ट पारी कौन सी है?"),
    ("q15", "FAN QUESTION", "Which cricketer would you most like to meet?", "आप किस क्रिकेटर से सबसे ज़्यादा मिलना चाहेंगे?"),
    ("q16", "FAN QUESTION", "Which IPL final was the best ever?", "अब तक का सबसे शानदार IPL फाइनल कौन सा था?"),
    ("q17", "FAN QUESTION", "Which gully cricket rule do you still remember? 😄", "गली क्रिकेट का कौन सा नियम आज भी याद है? 😄"),
    ("q18", "YOUR PICK", "Day-night Tests with the pink ball: good idea or not?", "पिंक बॉल डे-नाइट टेस्ट: अच्छा आइडिया या नहीं?"),
    ("q19", "FAN QUESTION", "Who is the best wicketkeeper of all time?", "अब तक का सबसे बेहतरीन विकेटकीपर कौन?"),
    ("q20", "FAN QUESTION", "Which bowler would you hate to face?", "आप किस गेंदबाज़ का सामना नहीं करना चाहेंगे?"),
    ("q21", "YOUR PICK", "Pick one: a Test hundred or a T20 World Cup winning knock?",
     "एक चुनें: टेस्ट शतक या टी20 वर्ल्ड कप जिताने वाली पारी?"),
    ("q22", "FAN QUESTION", "Build your dream India XI: who are your openers?", "अपनी ड्रीम इंडिया XI बनाइए: ओपनर कौन?"),
    ("q23", "YOUR PICK", "Kumble or Ashwin: India's greatest spinner?", "कुंबले या अश्विन: भारत का सबसे महान स्पिनर?"),
    ("q24", "FAN QUESTION", "Which stadium would you love to watch a match in?", "आप किस स्टेडियम में मैच देखना चाहेंगे?"),
    ("q25", "FAN QUESTION", "Which cricket commentator do you enjoy the most?", "आपको कौन सा कमेंटेटर सबसे ज़्यादा पसंद है?"),
]


def pick_filler(state):
    """Next engagement post not used recently. Alternates questions and facts."""
    used = state.setdefault("filler_used", [])
    last_kind = used[-1][0] if used else "f"
    want_q = last_kind == "f"
    pool = [(q[0], q[1], q[2], q[3]) for q in QUESTIONS] if want_q else \
           [(f[0], "DID YOU KNOW?", f[1], f[2]) for f in FACTS]
    fresh = [p for p in pool if p[0] not in used[-(len(pool) - 3):]]
    fid, label, en, hi = random.choice(fresh or pool)
    return {"id": fid, "label": label, "en": en, "hi": hi}


def filler_caption(f, cfg):
    tags = " ".join(cfg.get("hashtags", []))
    if f["label"] == "DID YOU KNOW?":
        ask = "क्या आप ये जानते थे? Did you know this? 👇 कमेंट में बताइए"
        return f"💡 𝗗𝗜𝗗 𝗬𝗢𝗨 𝗞𝗡𝗢𝗪? 💡\n\n{f['en']}\n\n{f['hi']}\n\n{ask}\n\n{tags}"
    icon = "⚔️" if f["label"] == "YOUR PICK" else "🤔"
    return (f"{icon} 𝗙𝗔𝗡𝗦, {('𝗬𝗢𝗨𝗥 𝗣𝗜𝗖𝗞' if f['label'] == 'YOUR PICK' else '𝗪𝗘 𝗪𝗔𝗡𝗧 𝗧𝗢 𝗞𝗡𝗢𝗪')} {icon}\n\n"
            f"{f['en']}\n\n{f['hi']}\n\n👇 अपना जवाब कमेंट करें / Comment your answer!\n\n{tags}")


# ------------------------------------------------------------------ auto replies
TEMPLATE_REPLIES = [
    "Thanks for your comment! 🏏 Stay tuned to CricketFeverZone for every update.",
    "बहुत बढ़िया! 🙌 ऐसे ही जुड़े रहिए CricketFeverZone के साथ।",
    "Great point! 🔥 What do others think?",
    "शुक्रिया! 🏏 क्रिकेट की हर खबर के लिए पेज को फॉलो करें।",
    "Well said! 👏 Keep the cricket talk going!",
]


def write_reply(comment_text, post_text, cf_run=None):
    """Short, friendly reply. Uses the free Cloudflare text AI if available, else a template."""
    text = (comment_text or "").strip()
    if cf_run and os.environ.get("CF_ACCOUNT_ID") and os.environ.get("CF_API_TOKEN"):
        try:
            res = cf_run("@cf/meta/llama-3.1-8b-instruct-fast", {"messages": [
                {"role": "system", "content":
                 "You reply to comments on 'CricketFeverZone', a friendly cricket fan Facebook page. "
                 "Write ONE short reply (max 25 words) in the SAME language/script as the comment "
                 "(Hindi, Hinglish or English). Be warm, positive and fan-like, use at most 2 emojis. "
                 "Never state cricket facts, scores or numbers. Never argue, insult, discuss politics, religion "
                 "or betting. Never promise anything. If the comment is rude, reply politely and briefly. "
                 "Reply text only."},
                {"role": "user", "content": f"Post: {post_text[:300]}\nComment: {text[:400]}"}],
                "max_tokens": 70})
            reply = (res.get("response") or "").strip().strip('"')
            if 3 < len(reply) < 220 and "http" not in reply:
                return reply
        except Exception:  # noqa: BLE001
            pass
    hindi = bool(re.search(r"[\u0900-\u097F]", text))
    pool = [r for r in TEMPLATE_REPLIES if bool(re.search(r"[\u0900-\u097F]", r)) == hindi]
    return random.choice(pool or TEMPLATE_REPLIES)


SKIP_PATTERNS = re.compile(r"(https?://|www\.|whatsapp|telegram|t\.me/|\bbet\b|betting|satta|सट्टा|casino|earn money|dm me)", re.I)


def should_reply(comment):
    msg = (comment.get("message") or "").strip()
    if not msg or len(msg) < 2:
        return False  # stickers / photos only
    if SKIP_PATTERNS.search(msg):
        return False  # spam, links, betting: don't engage
    return True
