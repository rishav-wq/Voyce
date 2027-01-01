import os
import base64
import hmac
import json
import logging
import re
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv

import db

load_dotenv()

CLIENT_ID = os.getenv("LINKEDIN_CLIENT_ID")
CLIENT_SECRET = os.getenv("LINKEDIN_CLIENT_SECRET")
REDIRECT_URI = os.getenv("REDIRECT_URI", "http://localhost:8000/auth/linkedin/callback")
SCOPES = "openid profile w_member_social"

# LinkedIn retires each monthly version of its /rest APIs about a year after
# release, and a retired one can start failing at any time. 202503 sat past its
# 2026-03-16 sunset for seven months. 202609 is active until 2027-09-15; see
# learn.microsoft.com/linkedin/marketing/integrations/migrations. Override with
# LINKEDIN_API_VERSION to move without a code change.
API_VERSION = os.getenv("LINKEDIN_API_VERSION", "202609")


def _warn_if_version_ageing():
    try:
        y, m = int(API_VERSION[:4]), int(API_VERSION[4:6])
        sunset = datetime(y + 1, m, 15, tzinfo=timezone.utc)
        days = (sunset - datetime.now(timezone.utc)).days
        if days < 60:
            import logging
            logging.warning(f"LinkedIn API version {API_VERSION} sunsets in ~{days} days — "
                            "bump LINKEDIN_API_VERSION (see the migrations page).")
    except Exception:
        pass


_warn_if_version_ageing()



def _get_token_entry(user_id: str) -> dict:
    doc = db.li_tokens.find_one({"user_id": user_id}, {"_id": 0})
    return doc or {}


def _save_token_entry(user_id: str, entry: dict):
    db.li_tokens.replace_one({"user_id": user_id}, {"user_id": user_id, **entry}, upsert=True)


def get_auth_url(state: str, redirect_uri: str = "") -> str:
    """redirect_uri: a partner's own address (registered on the same LinkedIn app); Voyce's otherwise."""
    return (
        "https://www.linkedin.com/oauth/v2/authorization"
        f"?response_type=code"
        f"&client_id={CLIENT_ID}"
        f"&redirect_uri={redirect_uri or REDIRECT_URI}"
        f"&scope={SCOPES.replace(' ', '%20')}"
        f"&state={state}"
    )


OAUTH_STATE_TTL = timedelta(minutes=10)


# ── Connections ──────────────────────────────────────────────────────────────
# A "connection" is one LinkedIn member's token. The account owner's own
# LinkedIn is keyed by their user id (as it always was). A profile can instead
# post to a different member — say, a fractional CMO's client — keyed
# "profile:<id>" and recorded on the profile as `li_conn`. Every helper below
# takes a connection key, so the publishing code never cares which kind it is.

def profile_conn_key(company_id: str) -> str:
    return f"profile:{company_id}"


def connection_for(company: dict | None, user_id: str = "") -> str:
    """The LinkedIn connection a profile publishes through."""
    if company and company.get("li_conn"):
        return company["li_conn"]
    return (company or {}).get("user_id") or user_id


_AUTHOR_CACHE: dict = {}
_AUTHOR_TTL = timedelta(hours=6)


def author_for(conn: str) -> dict:
    """The person a post goes out as: the name and current photo of the LinkedIn account
    behind `conn`, for the tweet card. LinkedIn's photo links expire, so the photo comes from
    userinfo with their own token, cached for a few hours. Never raises: {} or no "avatar"
    just means the card falls back to the profile name and an initial."""
    entry = _get_token_entry(conn) if conn else {}
    if not entry.get("access_token"):
        return {}
    hit = _AUTHOR_CACHE.get(conn)
    if hit and datetime.now(timezone.utc) - hit[0] < _AUTHOR_TTL:
        return dict(hit[1])
    out = {"name": entry.get("name", "")}
    try:
        info = _userinfo(entry["access_token"])
        out["name"] = info.get("name") or out["name"]
        pic = info.get("picture") or ""
        if pic.startswith("https://"):
            r = requests.get(pic, timeout=8)
            if r.ok and r.headers.get("content-type", "").startswith("image/") and len(r.content) < 3_000_000:
                out["avatar"] = r.content
    except Exception:
        logging.warning("LinkedIn author lookup failed; the card uses the profile name")
    _AUTHOR_CACHE[conn] = (datetime.now(timezone.utc), out)
    return dict(out)


# Titles people put before their name on LinkedIn ("CA Neha Gupta", "Dr. Asha Rao").
_NAME_TITLES = {"ca", "cs", "cma", "cfa", "cpa", "dr", "prof", "professor", "mr", "mrs", "ms", "miss", "shri", "smt",
                "adv", "advocate", "er", "ar", "capt", "captain", "col", "colonel", "maj", "major", "lt", "cdr", "brig", "retd"}


def _without_title(words: list) -> list:
    while len(words) > 2 and words[0] in _NAME_TITLES:   # always leaves a first and a last name
        words = words[1:]
    return words


def _same_person(a: str, b: str) -> bool:
    """'Anan Zahra' and 'Anan Zahra K S' are the same person, and so are 'Neha Gupta' and 'CA Neha Gupta' (her cards
    went out without her photo until 1 Jan 2027); 'Ravichandran V' and 'Rishav Raj' aren't."""
    ta = re.findall(r"[a-z0-9]+", (a or "").lower())
    tb = re.findall(r"[a-z0-9]+", (b or "").lower())
    # as written first: "AR Rahman" has initials, not a title
    return any(x and y and x[0] == y[0] and (set(x) <= set(y) or set(y) <= set(x))
               for x, y in ((ta, tb), (_without_title(ta), _without_title(tb))))


def author_for_profile(company: dict | None, user_id: str) -> dict:
    """The LinkedIn name and photo to show for a post written as `company`, but only when that
    LinkedIn account is the profile's own: it has its own connection, or there is no profile
    (you post as yourself), or the profile's name is the account's name. A profile made for
    someone else (a prospect's sample) posts through the owner's account, and must not wear
    the owner's face: {} then, and the card shows the profile's name and initial."""
    conn = connection_for(company, user_id)
    stored = None
    if company and company.get("li_photo"):   # their photo from "Fill from LinkedIn" (team lookup)
        try:
            stored = base64.b64decode(company["li_photo"])
        except Exception:
            stored = None
    if company and not company.get("li_conn") and not _same_person(company.get("name", ""), _get_token_entry(conn).get("name", "")):
        return {"avatar": stored} if stored else {}
    found = author_for(conn)
    if stored and not found.get("avatar"):
        found = {**found, "avatar": stored}
    return found


def connection_info(conn: str) -> dict:
    entry = _get_token_entry(conn)
    exp = token_expires_at(conn)
    return {"connected": bool(entry.get("access_token")) and not token_expired(conn),
            "name": entry.get("name", ""),
            "expires_at": exp.isoformat() if exp else None}


def register_state(state: str, target, nonce: str):
    """Remember a connect attempt. `target` says where the token goes:
    {"conn", "owner_id", optional "company_id" and "invite_id"} (a bare user id
    means the owner's own LinkedIn). `nonce` also goes to the starting browser
    as an HttpOnly cookie; the callback must present both. Stored in Mongo, not
    memory, so a deploy in the middle of connecting doesn't break it."""
    if isinstance(target, str):
        target = {"conn": target, "owner_id": target}
    db.oauth_states.insert_one({"_id": state, "user_id": target.get("owner_id", ""), "target": target,
                                "nonce": nonce, "created_at": datetime.now(timezone.utc)})


def consume_state(state: str, nonce: str) -> dict | None:
    """Where to attach the LinkedIn account — only for a state that is unused,
    under 10 minutes old, and returning to the browser that started it.

    Without the browser check, anyone could start a connect, send the genuine
    LinkedIn link to someone else, and have that person's LinkedIn attached to
    their own Voyce account the moment they clicked Allow."""
    if not state:
        return None
    doc = db.oauth_states.find_one_and_delete({"_id": state})   # one use, even if it fails below
    if not doc or not nonce or not hmac.compare_digest(str(doc.get("nonce", "")), nonce):
        return None
    created = doc.get("created_at")
    if isinstance(created, datetime):
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)   # Mongo hands dates back naive (UTC)
        if datetime.now(timezone.utc) - created > OAUTH_STATE_TTL:
            return None
    target = doc.get("target") or {"conn": doc.get("user_id", ""), "owner_id": doc.get("user_id", "")}
    return target if target.get("conn") else None


def exchange_code_for_token(code: str, redirect_uri: str = "") -> dict:
    response = requests.post(
        "https://www.linkedin.com/oauth/v2/accessToken",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri or REDIRECT_URI,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=15,
    )
    response.raise_for_status()
    return response.json()


def _decode_id_token(id_token: str) -> dict:
    """The claims in LinkedIn's OpenID id_token. A JWT is base64url without padding: plain
    b64decode dropped its '-' and '_' and failed for about a third of people, depending on
    what their name and photo URL encode to, so their LinkedIn never connected."""
    payload = id_token.split('.')[1]
    return json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))


def _userinfo(access_token: str) -> dict:
    """The same claims straight from LinkedIn (OpenID userinfo), for when the id_token is unreadable."""
    r = requests.get("https://api.linkedin.com/v2/userinfo",
                     headers={"Authorization": f"Bearer {access_token}"}, timeout=15)
    r.raise_for_status()
    return r.json()


def save_token(user_id: str, token_data: dict):
    entry = {"access_token": token_data["access_token"]}
    # LinkedIn access tokens last 60 days and the exchange tells us exactly how
    # many seconds are left. That was being discarded, so is_connected() could
    # only ever answer "a token string exists" — the sidebar kept reading
    # "LinkedIn Connected" long after the token died, and the first sign of
    # trouble was a post failing.
    expires_in = int(token_data.get("expires_in") or 0)
    if expires_in > 0:
        entry["expires_at"] = (datetime.now(timezone.utc)
                               + timedelta(seconds=expires_in)).isoformat()
    claims = {}
    if token_data.get("id_token"):
        try:
            claims = _decode_id_token(token_data["id_token"])
        except Exception:
            logging.warning("LinkedIn id_token unreadable; asking userinfo instead")
    if not claims.get("sub"):
        claims = _userinfo(entry["access_token"])   # raises if LinkedIn won't say who this is
    if not claims.get("sub"):
        raise RuntimeError("LinkedIn didn't return the member id")   # posting needs it: fail now, not at the first post
    entry["person_id"] = claims["sub"]
    # Shown on the profile card ("Posts as: Jane Smith"), so it's clear
    # which LinkedIn account each profile publishes to.
    entry["name"] = (claims.get("name")
                     or " ".join(x for x in (claims.get("given_name"), claims.get("family_name")) if x)
                     or "")
    _save_token_entry(user_id, entry)


def get_token(user_id: str) -> str | None:
    return _get_token_entry(user_id).get("access_token")


def token_expires_at(user_id: str) -> datetime | None:
    raw = _get_token_entry(user_id).get("expires_at")
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def token_expired(user_id: str) -> bool:
    """True only when we know it has expired.

    Tokens saved before expiry was recorded have no expires_at. Those are left
    alone rather than signing everyone out the moment this deploys — they will
    get a real expiry the next time they reconnect.
    """
    at = token_expires_at(user_id)
    return at is not None and at <= datetime.now(timezone.utc)


def is_connected(user_id: str) -> bool:
    return bool(_get_token_entry(user_id).get("access_token")) and not token_expired(user_id)


def logout(user_id: str):
    db.li_tokens.delete_one({"user_id": user_id})


def _get_person_id(user_id: str) -> str:
    person_id = _get_token_entry(user_id).get("person_id", "")
    if not person_id:
        raise ValueError("Person ID not found. Please reconnect LinkedIn.")
    return person_id


def describe_api_failure(status: int, body: str = "") -> str:
    """Turn a LinkedIn API status into something the user can act on.

    Every failure used to surface as "Failed to post to LinkedIn. Please
    reconnect LinkedIn and try again." — which is wrong advice for a rate limit
    or a duplicate post, and confusing next to a sidebar reading "Connected".
    """
    snippet = (body or "").strip()[:180]
    if status in (401, 403):
        return ("LinkedIn rejected the request — your access has expired or was revoked. "
                "Reconnect LinkedIn from the sidebar and post again.")
    if status == 422:
        return ("LinkedIn refused this post. It is usually a duplicate of something you "
                "already published, or the text breaks one of their formatting rules."
                + (f" LinkedIn said: {snippet}" if snippet else ""))
    if status == 429:
        return ("LinkedIn is rate-limiting this account right now. Wait a few minutes "
                "and try again — the post text is still here.")
    if 500 <= status < 600:
        return (f"LinkedIn is having problems on their side ({status}). Try again in a "
                f"few minutes — nothing was published.")
    return (f"LinkedIn rejected the post ({status})."
            + (f" They said: {snippet}" if snippet else " Try again shortly."))


def _escape_little_text(text: str) -> str:
    """The /rest/posts Posts API parses `commentary` as LinkedIn 'little text', where
    ( ) [ ] { } @ < > * _ ~ | \\ are reserved formatting tokens — an unescaped '('
    silently truncated a live post at its first list item. Backslash-escape every
    literal use. '#' is deliberately left alone so hashtags keep linking.
    (The older ugcPosts path takes plain text and must NOT be escaped.)"""
    out = []
    for ch in text or "":
        if ch in "\\|{}@[]()<>*_~":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _mention_pattern(mentions: list | None):
    """(regex, {lowercased short name or full name: item}) for the accounts this post can tag, or (None, {})."""
    alts = {}
    for m in mentions or []:
        if not (m.get("urn") and m.get("name")):
            continue
        for a in (m.get("handle") or "", m["name"]):
            a = " ".join(a.split())
            if a:
                alts.setdefault(a.lower(), m)
    if not alts:
        return None, {}
    pat = re.compile(r"@(" + "|".join(re.escape(a) for a in sorted(alts, key=len, reverse=True)) + r")(?![\w])", re.I)
    return pat, alts


def has_mentions(text: str, mentions: list | None) -> bool:
    pat, _ = _mention_pattern(mentions)
    return bool(pat and pat.search(text or ""))


def little_text(text: str, mentions: list | None = None) -> str:
    """The post as Posts-API 'little text': everything escaped, and the first "@AWS" (or "@Amazon Web Services")
    of each account on the profile's tag list (tags.for_company) turned into a real tag,
    @[Amazon Web Services (AWS)](urn:li:organization:2382910). A later "@AWS" in the same post becomes the plain
    name, and an @ before anyone not on the list stays plain text (2 Dec 2026, CUSP)."""
    pat, alts = _mention_pattern(mentions)
    if not pat or "@" not in (text or ""):
        return _escape_little_text(text)
    out, pos, used = [], 0, set()
    for mt in pat.finditer(text):
        m = alts[" ".join(mt.group(1).split()).lower()]
        out.append(_escape_little_text(text[pos:mt.start()]))
        if m["urn"] in used:
            out.append(_escape_little_text(mt.group(1)))
        else:
            used.add(m["urn"])
            out.append(f"@[{_escape_little_text(m['name'])}]({m['urn']})")
        pos = mt.end()
    out.append(_escape_little_text(text[pos:]))
    return "".join(out)


class DeliveryUnknown(RuntimeError):
    """The final create request may have reached LinkedIn."""


DELIVERY_MESSAGE = "LinkedIn did not confirm delivery. Check your LinkedIn activity before posting again."


def _never_sent(exc: Exception) -> bool:
    """The request certainly never reached LinkedIn: the connection was never made (DNS failure, refused, connect
    timeout). A read timeout or a dropped connection after sending stays unknown (15 Dec 2026 audit: every network
    error counted as a possible live post, so a DNS hiccup stranded the draft where it couldn't be approved again)."""
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return True
    if isinstance(exc, requests.exceptions.ConnectionError):
        from urllib3.exceptions import NewConnectionError
        if exc.args and isinstance(getattr(exc.args[0], "reason", None), NewConnectionError):
            return True
        return bool(re.search(r"Failed to resolve|Name or service not known|getaddrinfo failed|"
                              r"Temporary failure in name resolution|Connection refused", str(exc)))
    return False


def _submit_post(url, **kwargs):
    # Only the final creation step can leave a live post behind on a lost response.
    try:
        response = requests.post(url, **kwargs)
    except (requests.RequestException, TimeoutError) as exc:
        if _never_sent(exc):
            raise ValueError("Couldn't reach LinkedIn just now. Nothing was posted; try again in a minute.") from exc
        raise DeliveryUnknown(DELIVERY_MESSAGE) from exc
    if response.status_code == 408 or response.status_code >= 500:   # LinkedIn may have made the post: never retry blind
        raise DeliveryUnknown(DELIVERY_MESSAGE)
    return response


def _post_text_rest(user_id: str, post_text: str, mentions: list | None) -> dict:
    """A text post through /rest/posts, the API that takes tags (the older ugcPosts takes plain text only)."""
    access_token = get_token(user_id)
    if not access_token:
        raise ValueError("LinkedIn not connected")
    person_id = _get_person_id(user_id)
    payload = {
        "author": f"urn:li:person:{person_id}",
        "commentary": little_text(post_text, mentions),
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    res = _submit_post("https://api.linkedin.com/rest/posts", json=payload, timeout=15,
                        headers={"Authorization": f"Bearer {access_token}", "LinkedIn-Version": API_VERSION,
                                 "X-Restli-Protocol-Version": "2.0.0", "Content-Type": "application/json"})
    if not res.ok:
        raise ValueError(describe_api_failure(res.status_code, res.text))
    return {"status": "posted", "id": res.headers.get("x-restli-id", "")}


def upload_and_post_carousel(user_id: str, pdf_bytes: bytes, post_text: str, title: str = "Carousel",
                             mentions: list | None = None) -> dict:
    access_token = get_token(user_id)
    if not access_token:
        raise ValueError("LinkedIn not connected")
    person_id = _get_person_id(user_id)
    headers_base = {
        "Authorization": f"Bearer {access_token}",
        "LinkedIn-Version": API_VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
    }

    # Step 1: Initialize upload
    init_res = requests.post(
        "https://api.linkedin.com/rest/documents?action=initializeUpload",
        json={"initializeUploadRequest": {"owner": f"urn:li:person:{person_id}"}},
        headers={**headers_base, "Content-Type": "application/json"},
        timeout=15,
    )
    if not init_res.ok:
        raise ValueError("Carousel upload: " + describe_api_failure(init_res.status_code, init_res.text))
    init_res.raise_for_status()
    val = init_res.json()["value"]
    upload_url   = val["uploadUrl"]
    document_urn = val["document"]

    # Step 2: Upload PDF binary
    requests.put(upload_url, data=pdf_bytes,
                 headers={"Content-Type": "application/octet-stream"},
                 timeout=30).raise_for_status()

    # Step 3: Create document post
    payload = {
        "author": f"urn:li:person:{person_id}",
        "commentary": little_text(post_text, mentions),
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "content": {"media": {"id": document_urn, "title": title}},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    post_res = _submit_post(
        "https://api.linkedin.com/rest/posts",
        json=payload,
        headers={**headers_base, "Content-Type": "application/json"},
        timeout=15,
    )
    if not post_res.ok:
        raise ValueError("Carousel post: " + describe_api_failure(post_res.status_code, post_res.text))
    post_res.raise_for_status()
    return {"status": "posted", "type": "carousel", "id": post_res.headers.get("x-restli-id", "")}


def upload_and_post_image(user_id: str, image_bytes: bytes, post_text: str, alt_text: str = "",
                          mentions: list | None = None) -> dict:
    access_token = get_token(user_id)
    if not access_token:
        raise ValueError("LinkedIn not connected")
    person_id = _get_person_id(user_id)
    headers_base = {
        "Authorization": f"Bearer {access_token}",
        "LinkedIn-Version": API_VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
    }

    # Step 1: Initialize image upload
    init_res = requests.post(
        "https://api.linkedin.com/rest/images?action=initializeUpload",
        json={"initializeUploadRequest": {"owner": f"urn:li:person:{person_id}"}},
        headers={**headers_base, "Content-Type": "application/json"},
        timeout=15,
    )
    if not init_res.ok:
        raise ValueError("Image upload: " + describe_api_failure(init_res.status_code, init_res.text))
    val = init_res.json()["value"]
    upload_url = val["uploadUrl"]
    image_urn  = val["image"]

    # Step 2: Upload image binary
    requests.put(upload_url, data=image_bytes,
                 headers={"Content-Type": "application/octet-stream"},
                 timeout=30).raise_for_status()

    # Step 3: Create image post
    payload = {
        "author": f"urn:li:person:{person_id}",
        "commentary": little_text(post_text, mentions),
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "content": {"media": {"id": image_urn, "altText": (alt_text or "Branded image post")[:300]}},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    post_res = _submit_post(
        "https://api.linkedin.com/rest/posts",
        json=payload,
        headers={**headers_base, "Content-Type": "application/json"},
        timeout=15,
    )
    if not post_res.ok:
        raise ValueError("Image post: " + describe_api_failure(post_res.status_code, post_res.text))
    return {"status": "posted", "type": "image", "id": post_res.headers.get("x-restli-id", "")}


def upload_and_post_images(user_id: str, images: list, post_text: str, alt_texts: list | None = None,
                           mentions: list | None = None) -> dict:
    """2-20 images as one post (LinkedIn's multiImage content, same w_member_social scope as one image; 2 Dec 2026).
    Each image is uploaded as for a single image post, then one post carries them all, in order."""
    if not 2 <= len(images) <= 20:
        raise ValueError("A multi-image post takes 2 to 20 images.")
    access_token = get_token(user_id)
    if not access_token:
        raise ValueError("LinkedIn not connected")
    person_id = _get_person_id(user_id)
    headers_base = {
        "Authorization": f"Bearer {access_token}",
        "LinkedIn-Version": API_VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
    }
    alts = list(alt_texts or [])
    entries = []
    for i, data in enumerate(images):
        init_res = requests.post(
            "https://api.linkedin.com/rest/images?action=initializeUpload",
            json={"initializeUploadRequest": {"owner": f"urn:li:person:{person_id}"}},
            headers={**headers_base, "Content-Type": "application/json"},
            timeout=15,
        )
        if not init_res.ok:
            raise ValueError("Image upload: " + describe_api_failure(init_res.status_code, init_res.text))
        val = init_res.json()["value"]
        requests.put(val["uploadUrl"], data=data, headers={"Content-Type": "application/octet-stream"},
                     timeout=30).raise_for_status()
        alt = (alts[i] if i < len(alts) else "") or (alts[0] if alts else "") or "Photo"
        entries.append({"id": val["image"], "altText": alt[:300]})
    payload = {
        "author": f"urn:li:person:{person_id}",
        "commentary": little_text(post_text, mentions),
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "content": {"multiImage": {"images": entries}},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    post_res = _submit_post(
        "https://api.linkedin.com/rest/posts",
        json=payload,
        headers={**headers_base, "Content-Type": "application/json"},
        timeout=15,
    )
    if not post_res.ok:
        raise ValueError("Multi-image post: " + describe_api_failure(post_res.status_code, post_res.text))
    return {"status": "posted", "type": "multi_image", "images": len(entries), "id": post_res.headers.get("x-restli-id", "")}


def get_post_engagement(user_id: str, post_urn: str) -> dict:
    access_token = get_token(user_id)
    if not access_token or not post_urn:
        return {}
    from urllib.parse import quote
    encoded = quote(post_urn, safe="")
    r = requests.get(
        f"https://api.linkedin.com/rest/socialActions/{encoded}",
        headers={
            "Authorization": f"Bearer {access_token}",
            "LinkedIn-Version": API_VERSION,
            "X-Restli-Protocol-Version": "2.0.0",
        },
        timeout=15,
    )
    if not r.ok:
        return {}
    data = r.json()
    return {
        "likes":    data.get("likesSummary",    {}).get("totalLikes",                 0),
        "comments": data.get("commentsSummary", {}).get("totalFirstLevelComments",    0),
        "reposts":  data.get("repostsSummary",  {}).get("repostsCount",               0),
    }


def post_to_linkedin(user_id: str, text: str, mentions: list | None = None) -> dict:
    """A text post. With a tag in it (an @ for an account on the profile's tag list) it goes through /rest/posts,
    which takes tags; otherwise through ugcPosts, as every text post did before tags."""
    if has_mentions(text, mentions):
        return _post_text_rest(user_id, text, mentions)
    access_token = get_token(user_id)
    if not access_token:
        raise ValueError("LinkedIn not connected")
    person_id = _get_person_id(user_id)

    payload = {
        "author": f"urn:li:person:{person_id}",
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": text},
                "shareMediaCategory": "NONE",
            }
        },
        "visibility": {
            "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"
        },
    }

    response = _submit_post(
        "https://api.linkedin.com/v2/ugcPosts",
        json=payload,
        headers={
            "Authorization": f"Bearer {access_token}",
            "X-Restli-Protocol-Version": "2.0.0",
            "Content-Type": "application/json",
        },
        timeout=15,
    )
    if not response.ok:
        # ValueError so the API layer passes the specific reason through instead
        # of replacing every failure with "please reconnect LinkedIn".
        raise ValueError(describe_api_failure(response.status_code, response.text))
    return {"status": "posted", "id": response.headers.get("x-restli-id", "")}
