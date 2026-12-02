import re
from typing import Dict, Any, List, Optional, Tuple


def normalize_text(text: Optional[str]) -> str:
    if not text:
        return ""
    # Strip special punctuation and extra spaces, lowercase
    cleaned = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(cleaned.split())


def matches_theatre(notif_theatre_id: str, notif_theatre_name: str, target_theatre: Dict[str, Any]) -> bool:
    """Matches theatre by ID first, then fallback to normalized name matching."""
    t_id = target_theatre.get("id", "")
    t_name = target_theatre.get("name", "")

    if notif_theatre_id and t_id and notif_theatre_id.upper() == t_id.upper():
        return True

    n_norm = normalize_text(notif_theatre_name)
    t_norm = normalize_text(t_name)

    if not n_norm or not t_norm:
        return False

    if n_norm == t_norm or n_norm in t_norm or t_norm in n_norm:
        return True

    # Check key brand tokens (e.g. "pvr vega city" in "pvr vega city bannerghatta road")
    n_tokens = set(n_norm.split())
    t_tokens = set(t_norm.split())
    common = n_tokens.intersection(t_tokens)
    if len(common) >= 2 and len(common) / max(len(n_tokens), 1) >= 0.5:
        return True

    return False


def matches_format(notif_format: str, show_format: str) -> bool:
    """Matches format, handling aliases (e.g. 'IMAX' and 'IMAX 2D', '2D') and wildcards."""
    if not notif_format:
        return True

    nf = normalize_text(notif_format)
    sf = normalize_text(show_format)

    # Wildcard formats: matches ANY show format
    if nf in ("any", "any format", "all", "all formats", "not published yet", ""):
        return True

    if not sf:
        return True

    if nf == sf:
        return True

    if "imax" in nf and "imax" in sf:
        if ("3d" in nf) == ("3d" in sf):
            return True

    if "4dx" in nf and "4dx" in sf:
        if ("3d" in nf) == ("3d" in sf):
            return True

    return False


def matches_language(notif_language: str, show_language: str) -> bool:
    """Matches language with normalization and wildcard handling."""
    if not notif_language:
        return True

    nl = normalize_text(notif_language)
    sl = normalize_text(show_language)

    # Wildcard languages: matches ANY show language
    if nl in ("any", "any language", "all", "all languages", "not published yet", ""):
        return True

    if not sl:
        return True

    return nl in sl or sl in nl


def evaluate_notification(
    notification: Any,
    showtimes_data: Dict[str, Any]
) -> Tuple[bool, List[Dict[str, Any]], str]:
    """
    Evaluates whether the notification condition is satisfied by the showtimes.
    Returns: (is_matched, matched_shows, reason_summary)
    """
    if not showtimes_data or not showtimes_data.get("booking_open"):
        return False, [], "Booking not yet open (no active shows)"

    theatres = showtimes_data.get("theatres", [])
    if not theatres:
        return False, [], "No theatres currently listed"

    # Find matching theatre
    target_theatre = None
    for t in theatres:
        if matches_theatre(notification.theatre_id, notification.theatre_name, t):
            target_theatre = t
            break

    if not target_theatre:
        return False, [], f"Shows open, but not at chosen theatre '{notification.theatre_name}'"

    # Match language and format within the theatre's shows
    matched_shows = []
    theatre_shows = target_theatre.get("shows", [])

    for show in theatre_shows:
        s_lang = show.get("language", "")
        s_fmt = show.get("format", "")
        s_status = (show.get("status") or "AVAILABLE").upper()

        if s_status == "SOLD_OUT":
            continue

        if matches_language(notification.language, s_lang) and matches_format(notification.format, s_fmt):
            matched_shows.append(show)

    if not matched_shows:
        # Check why it didn't match: format mismatch, language mismatch, or sold out
        has_lang = any(matches_language(notification.language, s.get("language", "")) for s in theatre_shows)
        has_fmt = any(matches_format(notification.format, s.get("format", "")) for s in theatre_shows)

        if not has_fmt:
            return False, [], f"Theatre has shows, but format '{notification.format}' not available"
        if not has_lang:
            return False, [], f"Theatre has shows, but language '{notification.language}' not available"
        return False, [], "Shows listed at theatre, but all matching shows are sold out"

    return True, matched_shows, f"Found {len(matched_shows)} bookable show(s) at {target_theatre.get('name')}"
