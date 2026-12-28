"""
Weekly look for CricketFeverZone: every week the posters, scorecards, Reels and Stories get a
new colour theme, headline font and Reel layout, and the Reels get a different voice.
The theme changes on Monday (ISO week). Set "theme" in config.json to force one by name.
"""

from datetime import datetime, timedelta, timezone

# Warm, high-contrast colours that stand out in the white/blue Facebook & Instagram feeds
# (no blue: it blends into Facebook's own blue).
THEMES = [
    {"name": "Gold Night", "accent": "#FFC400", "banner": "#E50914", "panel": (8, 8, 14),
     "font_en": "FiraSans-BlackItalic.ttf", "layout": "center",
     "voice_hi": "hi-IN-MadhurNeural", "voice_en": "en-IN-PrabhatNeural", "rate": "+6%"},
    {"name": "Tiranga", "accent": "#FF9933", "banner": "#138808", "panel": (10, 12, 10),
     "font_en": "Anton-Regular.ttf", "layout": "bottom",
     "voice_hi": "hi-IN-SwaraNeural", "voice_en": "en-IN-NeerjaExpressiveNeural", "rate": "+8%"},
    {"name": "Neon Lime", "accent": "#C6FF00", "banner": "#D50000", "panel": (10, 10, 10),
     "font_en": "FiraSans-ExtraBoldItalic.ttf", "layout": "top",
     "voice_hi": "hi-IN-MadhurNeural", "voice_en": "en-IN-NeerjaNeural", "rate": "+10%"},
    {"name": "Royal Gold", "accent": "#FFD84D", "banner": "#7C3AED", "panel": (16, 6, 30),
     "font_en": "Anton-Regular.ttf", "layout": "center",
     "voice_hi": "hi-IN-SwaraNeural", "voice_en": "en-IN-PrabhatNeural", "rate": "+6%"},
    {"name": "Magenta Pop", "accent": "#FFE600", "banner": "#E6007E", "panel": (20, 4, 14),
     "font_en": "FiraSans-BlackItalic.ttf", "layout": "bottom",
     "voice_hi": "hi-IN-MadhurNeural", "voice_en": "en-IN-NeerjaExpressiveNeural", "rate": "+8%"},
]


def current(cfg=None):
    forced = (cfg or {}).get("theme")
    if forced:
        hit = next((t for t in THEMES if t["name"].lower() == str(forced).lower()), None)
        if hit:
            return hit
    ist = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    year, week, _ = ist.isocalendar()
    return THEMES[(year * 53 + week) % len(THEMES)]


def apply(cfg, log=print):
    """Put this week's theme into the poster config and the Reel/voice settings."""
    import poster
    import reels
    t = current(cfg)
    pc = cfg.setdefault("poster", {})
    pc["accent"], pc["banner_color"] = t["accent"], t["banner"]
    poster.THEME.update(t)
    reels.THEME.update(t)
    reels.VOICES.update({"hi": t["voice_hi"], "en": t["voice_en"]})
    log(f"🎨 This week's design: {t['name']} (Reel voice: {t['voice_en']} / {t['voice_hi']})")
    return t
