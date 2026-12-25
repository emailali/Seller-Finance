"""Tells an honest message on the public form from junk.

Losing a real seller is worse than reading a rude word, so little is refused, and each refusal says what to change. The
rest is only suspected: it is delivered under another subject, and only a few a day, so junk cannot use up the emails
that real messages need.
"""

import re

MAX_LINKS = 2

_LINK = re.compile(r"https?://(?:www\.)?|\bwww\.", re.IGNORECASE)
_MARKUP = re.compile(r"<\s*/?\s*[a-z!]|\[/?(?:url|link|img)\b", re.IGNORECASE)
_LONG_REPEAT = re.compile(r"(\S)\1{7,}")
_LETTERS_ONLY = re.compile(r"[^\W\d_]+")

# Mailboxes that anyone can open for some minutes, so an answer reaches nobody.
_THROWAWAY = frozenset(
    {
        "10minutemail.com",
        "dispostable.com",
        "fakeinbox.com",
        "getnada.com",
        "guerrillamail.com",
        "maildrop.cc",
        "mailinator.com",
        "mailnesia.com",
        "sharklasers.com",
        "temp-mail.org",
        "tempmail.com",
        "throwawaymail.com",
        "trashmail.com",
        "yopmail.com",
    }
)
# Whole words only, so no name or place that contains one is touched. A match is never refused. English, and the Hindi, Urdu
# and Arabic that people in the UAE type in Latin letters.
_RUDE = frozenset(
    {
        "bhenchod", "behenchod", "bhosdike", "bhosdiwale", "bsdk", "chut", "chutiya", "chutiye", "gaandu", "gandu",
        "madarchod", "randi", "kosomak", "kosomek", "sharmoota", "sharmouta", "شرموطة", "كسمك",
        "arsehole", "asshole", "bastard", "bitch", "bullshit", "cunt", "dick", "dickhead", "dumbass", "fag", "faggot",
        "fck", "fuck", "fucked", "fucker", "fucking", "fuk", "motherfucker", "nigga", "nigger", "penis", "pussy",
        "retard", "shit", "shitty", "slut", "stfu", "wanker", "whore",
    }
)  # fmt: skip


def refusal(name: str, notes: str) -> str | None:
    """What the visitor has to change, or None."""
    if _LINK.search(name) or _MARKUP.search(name):
        return "Please write only your name in the name field, without a link."
    if _MARKUP.search(notes):
        return "Please write your message as plain text, without HTML or link codes."
    if len(_LINK.findall(notes)) > MAX_LINKS:
        return f"Please keep your message to {MAX_LINKS} links or fewer."
    return None


def suspicion(name: str, email: str, notes: str) -> str | None:
    """Why this is probably junk, for the product owner, or None."""
    if email.rpartition("@")[2] in _THROWAWAY:
        return "the email address is a throwaway one"
    if not _LETTERS_ONLY.search(name):
        return "the name has no letters"
    text = f"{name} {notes}"
    if not _RUDE.isdisjoint(_LETTERS_ONLY.findall(text.casefold())):
        return "it has a rude word"
    if _LONG_REPEAT.search(text):
        return "one character is repeated many times"
    return None
