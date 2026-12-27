"""The review page, hands on (2 Dec 2026, growth plan phase 3; visual-tools REPORT §7): the draft as it looks in the
LinkedIn feed on a phone, with the "…more" cut, and the words on its picture edited by hand and redrawn.

Why: every competitor with pictures lets people edit the card's words and shows a LinkedIn preview (MagicPost,
Postiv, Supergrow, PostNitro, aiCarousels, Contentdrips), and Voyce's 21 Nov audit found 4 of 64 drafts approved: a
picture the person can't fix is a reason to skip the post. Most readers see only the first three lines of a post
before "…more", so the preview shows exactly that cut while they edit.

The cards Voyce sets in code take new words and redraw at no AI cost: the quote card, the quote on an object (also
"another object" and "quote card" as the ready variants) and the client card. AI pictures, diagrams and photos keep
"Change the picture".
"""
import base64
import html
import io
import logging

import db

logger = logging.getLogger(__name__)
EDITABLE = ("quote", "object", "client")
LINE_MAX = 240


def editable(pend: dict) -> bool:
    return (pend.get("format") == "tweet_card" and pend.get("card_kind") in EDITABLE and bool(pend.get("card_line"))
            and not pend.get("extra_b64"))


def _author(company: dict, user_id: str) -> dict:
    try:
        import linkedin as li
        return li.author_for_profile(company, user_id) or {}
    except Exception:
        return {}


def redraw(pend: dict, company: dict, line: str, kind: str) -> dict:
    """The card with these words (and this kind: quote, object or client), saved on the draft. ValueError with a
    plain reason when it can't be drawn."""
    import editorial
    from carousel import slide_previews
    from PIL import Image
    line = " ".join(str(line or "").split())[:LINE_MAX]
    if len(line.split()) < 3:
        raise ValueError("Write at least a few words for the picture.")
    if kind not in EDITABLE or (kind == "client") != (pend.get("card_kind") == "client"):
        raise ValueError("This picture can't be redrawn that way.")
    author = _author(company, pend.get("user_id", ""))
    if kind == "object":
        img = editorial._object_layout({"post_shape": "claim", "card_headline": line}, company, author)
        if img is None:
            raise ValueError("That's too long for an object. Shorten it, or use the quote card.")
    elif kind == "quote":
        img, _ = editorial.render({"post_shape": "claim", "card_headline": line}, company, author=author, layout="quote")
    else:
        img = editorial.client_card(line, pend.get("card_who", ""), company, author=author)
    if img is None:
        raise ValueError("It couldn't be drawn just now. Try again in a minute.")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png = buf.getvalue()
    upd = {"asset_b64": base64.b64encode(png).decode(), "slide_previews": slide_previews([Image.open(io.BytesIO(png))]),
           "card_line": line, "card_kind": kind, "alt_text": line[:200],
           "picture_format": "client" if kind == "client" else "editorial"}
    from uuid import uuid4
    upd["picture_revision"] = uuid4().hex
    if not db.pending_posts.update_one({"id": pend["id"], "status": "pending",
                                        "picture_revision": pend.get("picture_revision")}, {"$set": upd}).matched_count:
        raise ValueError("This post isn't waiting for approval any more.")
    return upd


# ── The page parts ───────────────────────────────────────────────────────────────────────────────────────────────
def editor_html(pend: dict, token: str) -> str:
    """The words on the picture, in a box, with Redraw and the ready variants."""
    if not editable(pend):
        return ""
    t, kind = html.escape(token), pend.get("card_kind")
    btn = ("background:#fff;color:#24365e;border:1px solid #d3d8e0;border-radius:10px;padding:9px 14px;font:inherit;"
           "font-weight:600;font-size:14px;cursor:pointer;")
    primary = btn.replace("background:#fff;color:#24365e;", "background:#24365e;color:#fff;")
    busy = ("onsubmit=\"this.querySelectorAll('button').forEach(function(b){b.disabled=true;});"
            "var s=this.querySelector('.dc-busy');if(s){s.style.display='block';}\"")
    variants = ""
    if kind == "object":
        variants = (f'<button type="submit" name="kind" value="object" style="{btn}">Try another object</button>'
                    f'<button type="submit" name="kind" value="quote" style="{btn}">As a quote card</button>')
    elif kind == "quote":
        variants = f'<button type="submit" name="kind" value="object" style="{btn}">On a real object</button>'
    label = "The client's words on the picture" if kind == "client" else "The words on the picture"
    return (f'<form method="post" action="/approve/{t}/card" style="margin:0 0 14px;padding:0 0 14px;border-bottom:1px solid #eef1f6;" {busy}>'
            f'<p style="font-size:13px;color:#1d2027;margin:0 0 6px;font-weight:600;">{label}</p>'
            f'<textarea name="line" maxlength="{LINE_MAX}" rows="3" style="display:block;width:100%;box-sizing:border-box;'
            'border:1px solid #d3d8e0;border-radius:10px;padding:9px 12px;font:inherit;font-size:14.5px;line-height:1.5;resize:vertical;">'
            f'{html.escape(pend.get("card_line") or "")}</textarea>'
            f'<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">'
            f'<button type="submit" name="kind" value="{html.escape(kind)}" style="{primary}">Redraw with these words</button>{variants}</div>'
            '<span class="dc-busy" style="display:none;font-size:13px;color:#6b7280;margin-top:8px;">Drawing… a few seconds</span>'
            '<span style="display:block;font-size:12px;color:#6b7280;margin-top:6px;">Voyce sets the words itself, so the '
            'spelling is exact. No AI picture is used.</span></form>')


def _avatar_html(company: dict, name: str) -> str:
    photo = company.get("li_photo") or ""
    style = "width:48px;height:48px;border-radius:50%;flex:none;"
    if photo:
        return f'<img src="data:image/jpeg;base64,{photo}" alt="" style="{style}object-fit:cover;">'
    initial = html.escape((name or "?").strip()[:1].upper())
    return (f'<div style="{style}background:#dce6f1;color:#24365e;display:flex;align-items:center;justify-content:center;'
            f'font-weight:700;font-size:20px;">{initial}</div>')


def _media_html(pend: dict) -> str:
    previews = pend.get("slide_previews") or []
    if not previews:
        return ""
    img = lambda b, i, extra="": (f'<img src="data:image/jpeg;base64,{b}" alt="Picture {i}" '
                                  f'style="display:block;width:100%;object-fit:cover;{extra}">')
    if pend.get("format") == "carousel":
        n = len(previews)
        return ('<div style="position:relative;">' + img(previews[0], 1) +
                f'<span style="position:absolute;left:10px;top:10px;background:rgba(0,0,0,.7);color:#fff;font-size:12px;'
                f'font-weight:600;padding:3px 8px;border-radius:4px;">{html.escape(pend.get("title") or "Document")} · {n} pages</span></div>')
    if len(previews) == 1:
        return img(previews[0], 1)
    # several photos, laid out the way the LinkedIn app shows them: two side by side; three or four, one large on top
    if len(previews) == 2:
        return ('<div style="display:grid;grid-template-columns:1fr 1fr;gap:2px;">'
                + "".join(img(b, i, "aspect-ratio:1/1;") for i, b in enumerate(previews, 1)) + '</div>')
    rest = previews[1:4]
    return (img(previews[0], 1, "aspect-ratio:4/3;")
            + f'<div style="display:grid;grid-template-columns:repeat({len(rest)},1fr);gap:2px;margin-top:2px;">'
            + "".join(img(b, i, "aspect-ratio:1/1;") for i, b in enumerate(rest, 2)) + '</div>')


def preview_html(pend: dict, company: dict) -> str:
    """The draft in the LinkedIn feed on a phone: name, headline, the text cut after three lines with "…more" (tap to
    open, as on LinkedIn), then the picture. It follows the edit box as the person types."""
    name = (company.get("name") or pend.get("company_name") or "").strip()
    headline = " ".join(str(company.get("designation") or "").split())[:90]
    text = pend.get("post_text") or ""
    return (
        '<div style="margin:16px 0 0;">'
        '<p style="font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#6b7280;margin:0 0 8px;">'
        'How it looks on LinkedIn</p>'
        '<div id="lip" style="width:100%;max-width:360px;margin:0 auto;border:1px solid #e0dfdc;border-radius:10px;background:#fff;'
        'overflow:hidden;font-family:-apple-system,system-ui,\'Segoe UI\',Roboto,Helvetica,Arial,sans-serif;color:rgba(0,0,0,.9);">'
        f'<div style="display:flex;gap:8px;padding:12px 12px 0;">{_avatar_html(company, name)}'
        f'<div style="min-width:0;"><div style="font-size:14px;font-weight:600;line-height:1.3;">{html.escape(name)}</div>'
        + (f'<div style="font-size:12px;color:rgba(0,0,0,.6);line-height:1.3;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">{html.escape(headline)}</div>' if headline else "")
        + '<div style="font-size:12px;color:rgba(0,0,0,.6);line-height:1.3;">Now · 🌐</div></div></div>'
        '<div style="position:relative;padding:8px 12px 10px;">'
        '<div id="lip-body" style="font-size:14px;line-height:20px;white-space:pre-wrap;word-wrap:break-word;'
        f'display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;">{html.escape(text)}</div>'
        '<button type="button" id="lip-more" onclick="lipToggle()" style="position:absolute;right:12px;bottom:10px;border:0;'
        'background:#fff;padding:0 0 0 6px;font:inherit;font-size:14px;line-height:20px;color:rgba(0,0,0,.6);cursor:pointer;">…more</button></div>'
        + _media_html(pend)
        + '<div style="display:flex;justify-content:space-around;border-top:1px solid #e9e5df;padding:8px 0;font-size:12.5px;'
          'color:rgba(0,0,0,.6);font-weight:600;"><span>👍 Like</span><span>💬 Comment</span><span>🔁 Repost</span><span>➤ Send</span></div>'
        '</div>'
        '<p style="font-size:12.5px;color:#6b7280;margin:8px auto 0;max-width:360px;line-height:1.5;">Most people read only '
        'these first lines. Everything after them sits behind "…more", so they have to earn the tap.</p></div>'
        '<script>(function(){'
        'var b=document.getElementById("lip-body"),m=document.getElementById("lip-more"),open=false;'
        'function fit(){if(open){m.style.display="none";return;}m.style.display=(b.scrollHeight>b.clientHeight+2)?"":"none";}'
        'window.lipToggle=function(){open=true;b.style.webkitLineClamp="unset";b.style.display="block";fit();};'
        # the edit box comes after the preview on the page: listen on the document, not on the box
        'document.addEventListener("input",function(e){var t=e.target;'
        'if(t&&t.matches&&t.matches(\'textarea[name="text"]\')){b.textContent=t.value;fit();}});'
        'fit();window.addEventListener("resize",fit);})();</script>')
