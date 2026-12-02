"""Accounts a post can tag on LinkedIn (2 Dec 2026: CUSP asked for "AWS as @AWS" and a saved list of the
people they usually tag).

A saved list per account ("user:<id>"), plus a partner's shared team list ("partner:<id>") that its team edits
from the panel and every seat sees. The writer is told the list, so a draft says "@AWS" by itself, and
linkedin.little_text turns the first "@AWS" of a post into a real tag when it is published.

LinkedIn tags an account only by its id (urn:li:organization:<number> or urn:li:person:<id>):
- companies: LinkedIn's company lookup needs Page-admin API access we don't have, so each company's number is
  added once by hand (from a link that carries it, see org_id_from);
- people: only someone who has connected their LinkedIn here can be tagged, since their id comes with the
  connection. people_options lists them: the account's own connections, or for a partner's team, its seats'."""
import re
import secrets
from datetime import datetime

import db

MAX_ITEMS = 40          # per list
MAX_IN_POST = 3         # the writer is told to tag at most this many
_KINDS = ("company", "person")


def _owner_user(uid: str) -> str:
    return f"user:{uid}"


def _owner_partner(pid: str) -> str:
    return f"partner:{pid}"


def org_id_from(text: str) -> str:
    """A company's LinkedIn number from what someone pastes: the number itself, its urn, a
    linkedin.com/company/<number> link, or a people/jobs search link (currentCompany=["…"], f_C=…).
    "" when it holds no number (a linkedin.com/company/<name> link names the page but not its id)."""
    t = (text or "").strip()
    if re.fullmatch(r"\d{2,12}", t):
        return t
    for pat in (r"urn:li:(?:organization|company):(\d{2,12})",
                r"linkedin\.com/company/(\d{2,12})(?:[/?#]|$)",
                r"currentCompany=(?:%5B|\[)?(?:%22|\")?(\d{2,12})",
                r"[?&]f_C=(\d{2,12})"):
        m = re.search(pat, t, re.I)
        if m:
            return m.group(1)
    return ""


def _clean(s, n: int) -> str:
    return " ".join(str(s or "").split())[:n]


def _default_handle(name: str) -> str:
    """'Amazon Web Services (AWS)' -> 'AWS'; anything else -> the name as written."""
    m = re.search(r"\(([A-Za-z0-9&.\- ]{2,20})\)\s*$", name)
    return m.group(1).strip() if m else name


def get_list(owner: str) -> list[dict]:
    doc = db._db.tag_lists.find_one({"owner": owner}, {"_id": 0, "items": 1}) or {}
    return list(doc.get("items") or [])


def people_options(user_ids: list[str]) -> list[dict]:
    """The people who can be tagged from these accounts: every LinkedIn connected here by them or by one of
    their profiles (with their name and member id). Nobody else's id is known to us."""
    uids = [u for u in user_ids if u]
    if not uids:
        return []
    keys = list(uids) + [c["li_conn"] for c in db.companies.find(
        {"user_id": {"$in": uids}, "li_conn": {"$exists": True, "$ne": ""}}, {"_id": 0, "li_conn": 1})]
    out, seen = [], set()
    for t in db.li_tokens.find({"user_id": {"$in": keys}}, {"_id": 0, "person_id": 1, "name": 1}):
        pid, name = (t.get("person_id") or "").strip(), _clean(t.get("name"), 100)
        if pid and name and pid not in seen:
            seen.add(pid)
            out.append({"name": name, "urn": f"urn:li:person:{pid}"})
    out.sort(key=lambda p: p["name"].lower())
    return out


def validate(items: list, people: list[dict]) -> list[dict]:
    """The list as it will be saved: each item named, with a valid id; a person only from `people` (the ids
    we really know); no two items with the same account or the same short name. Raises ValueError with a
    sentence for the person editing."""
    if not isinstance(items, list):
        raise ValueError("The list didn't come through. Reload and try again.")
    if len(items) > MAX_ITEMS:
        raise ValueError(f"A list holds up to {MAX_ITEMS} accounts.")
    known_people = {p["urn"]: p["name"] for p in people}
    out, urns, handles = [], set(), set()
    for raw in items:
        raw = raw if isinstance(raw, dict) else {}
        kind = raw.get("kind") if raw.get("kind") in _KINDS else "company"
        name = _clean(raw.get("name"), 100)
        if kind == "person":
            urn = str(raw.get("urn") or "")
            if urn not in known_people:
                raise ValueError("A person can be tagged only after they connect their LinkedIn here.")
            name = known_people[urn]
        else:
            num = org_id_from(str(raw.get("urn") or raw.get("ref") or ""))
            if not num:
                raise ValueError(f"Add the LinkedIn number for {name or 'the company'}: paste a link that carries "
                                 "it (see 'Where to find it').")
            if not name:
                raise ValueError("Add the company's name exactly as it shows on LinkedIn.")
            urn = f"urn:li:organization:{num}"
        handle = _clean(str(raw.get("handle") or "").lstrip("@"), 40) or _default_handle(name)
        if urn in urns:
            raise ValueError(f"{name} is on the list twice.")
        if handle.lower() in handles:
            raise ValueError(f"Two accounts use @{handle}. Give one a different short name.")
        urns.add(urn)
        handles.add(handle.lower())
        url = _clean(raw.get("url"), 300)
        if url and not re.match(r"https://([a-z]{2,3}\.)?linkedin\.com/", url):
            url = ""
        if kind == "company" and not url:
            url = f"https://www.linkedin.com/company/{urn.rsplit(':', 1)[1]}/"
        out.append({"id": str(raw.get("id") or "")[:16] or secrets.token_hex(4), "kind": kind, "name": name,
                    "handle": handle, "urn": urn, "url": url})
    return out


def save_list(owner: str, items: list[dict], by: str = "") -> None:
    db._db.tag_lists.update_one({"owner": owner}, {"$set": {"owner": owner, "items": items, "updated_by": by,
                                                            "updated_at": datetime.now().isoformat()}}, upsert=True)


def for_company(company: dict | None) -> list[dict]:
    """Everything a profile can tag: its account's list, then its partner team's (the account's own entry wins
    where both name the same account)."""
    c = company or {}
    uid = c.get("user_id", "")
    pid = c.get("partner_id") or ((db.users.find_one({"id": uid}, {"_id": 0, "partner_id": 1}) or {}).get("partner_id")
                                  if uid else "")
    out, urns = [], set()
    for it in (get_list(_owner_user(uid)) if uid else []) + (get_list(_owner_partner(pid)) if pid else []):
        if it.get("urn") and it["urn"] not in urns:
            urns.add(it["urn"])
            out.append(it)
    return out


def writer_block(company: dict | None) -> str:
    """For the writer and the editor: who can be tagged, and how to write it."""
    items = for_company(company)
    if not items:
        return ""
    lines = [f"- @{it['handle']}" + (f" ({it['name']})" if it["name"] != it["handle"] else "")
             + (", a person" if it["kind"] == "person" else ", a company") for it in items]
    return ("ACCOUNTS THE AUTHOR TAGS ON LINKEDIN: when the post names one of these, write it the first time as "
            "@ followed by the short name exactly as given here (e.g. @" + items[0]["handle"] + "); it becomes a "
            "real tag when published. Tag only who the post is really about, at most "
            f"{MAX_IN_POST} per post, and never put @ in front of anyone else's name.\n" + "\n".join(lines))
