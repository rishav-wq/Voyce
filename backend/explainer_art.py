"""Keep the copy local and ask the image model only for a numbered illustration."""
import json
import re

from PIL import Image, ImageOps

import carousel as C
from teaching_cards import Guide


def direction(scene):
    if re.search(r"\b(cutaway|cross[ -]section|soil|strata|root channels)\b", scene, re.I):
        return ("A field-guide cutaway in layered earth pigments and fine engraving, with a continuous "
                "ground line across the scene. Keep adjacent materials visibly distinct.")
    if re.search(r"\b(queue|gate|bottleneck|pipeline|conveyor|assembly)\b", scene, re.I):
        return ("A tactile isometric miniature assembled from folded paper with crisp cast shadows. "
                "Compose on a diagonal and make the narrowest point obvious through spacing.")
    if re.search(r"\b(forms?|hands?|documents?|sheets?|clipboard|paperwork)\b", scene, re.I):
        return ("A tightly framed two-colour editorial screen print, oversized document, confident navy "
                "silhouettes, offset grain and flat shapes. Use plain bars as filled fields and clean empty "
                "outlines as blank fields. For missing data draw a fine red border around EMPTY WHITE "
                "space. No solid blocks, blackout bars, small writing or scribbles. If hands are required, "
                "use at most one anatomically correct hand entering from each side, attached to a sleeve.")
    return ("A contemporary editorial illustration with layered gouache, dry-brush edges, a strong "
            "silhouette and a specific object in the foreground showing the action.")


def drawable(text):
    # A planner can ask for handwriting on a prop even when the typography
    # belongs to the app. Represent filled fields with geometric marks instead.
    return re.sub(r"\b(?:handwritten|hand[- ]lettered|printed) (?:lines|text|words|notes|paragraphs?)\b",
                  "parallel horizontal bars without letters",text,flags=re.I)


def brief(scene, labels, accent):
    mapping = {str(i):label for i,label in enumerate(labels,1)}
    return (
        "Create a landscape 3:2 illustration, edge to edge, for an article. " + direction(scene)
        + " Use one coherent scene with no panels, no logo, no arrows, no text, no letters and no title. "
        "The only printed marks permitted are the numbered circles. A separate app adds the text key later. "
        "Any references to labels in the scene mean numbered circles only. Never print their descriptions. "
        "Make the central subject large and unmistakable. Keep important details and markers away from edges. "
        "Depict this situation visually: " + scene
        + ". Use a single vivid red accent for " + (accent or "the key detail")
        + ". Place one small, clearly readable black numeral in a white circle with a dark outline "
        "directly on each specified feature, inside its boundary. Do not draw leader lines. "
        "Use each number exactly once. Do not draw a legend, captions or instructions. "
        "Number to feature mapping (draw only the number): " + json.dumps(mapping, ensure_ascii=False))


def _theme(company):
    looks = C._valid_brand_looks(company)
    requested = (company or {}).get("carousel_theme")
    theme_name = requested if requested in looks else (looks[0] if looks else "light")
    return C._v2_look(C._card_look(theme_name,company),company)


def page_for(company, title, labels, signature):
    """Fit every string before spending an image credit."""
    p = Guide(_theme(company), True)
    # Give short headlines a balanced second line instead of stranding a noun.
    words = title.split()
    font = p.typeface(96,"display")
    if 4 <= len(words) <= 7 and p.d.textlength(title,font=font)>940:
        splits = [(" ".join(words[:i])," ".join(words[i:])) for i in range(2,len(words)-1)]
        top,bottom = min(splits,key=lambda lines:max(p.d.textlength(s,font=font) for s in lines))
        for px in range(90,57,-2):
            if all(p.d.textlength(s,font=p.typeface(px,"display"))<=940 for s in (top,bottom)):
                p.centered(top,540,120-px//2-5,960,106,px,44,p.ink,"display")
                p.centered(bottom,540,120+px//2+5,960,106,px,44,p.ink,"display")
                break
        else:
            p.centered(title,540,120,960,208,96,44,p.ink,"display")
    else:
        p.centered(title,540,120,960,208,96,44,p.ink,"display")
    n = len(labels)
    for i,label in enumerate(labels):
        if n<=3:
            width = 996//n
            x = 42+width*i+width//2
            y = 1000
            p.centered(label,x,1121,width-26,156,48,36,p.ink)
        else:
            step = 268//((n+1)//2)
            x = 88+(i%2)*490
            y = 960+step//2+(i//2)*step
            p.centered(label,x+241,y,400,step-6,40,32,p.ink)
        p.d.ellipse((x-30,y-30,x+30,y+30),fill=p.hot)
        p.d.text((x,y),str(i+1),font=p.typeface(36,"bold"),anchor="mm",fill=p.bg)
    p.rule(1235)
    if signature:
        p.centered(signature,540,1287,850,74,40,30,p.ink)
    return p.im


def compose(page, art):
    # The generator rounds dimensions. Preserve markers even along the edges.
    if not 1.36 <= art.width/art.height <= 1.65:
        raise ValueError("The illustration must be landscape.")
    fitted = ImageOps.contain(art.convert("RGB"),(1080,720),Image.Resampling.LANCZOS)
    result = page.copy()
    result.paste(fitted,((1080-fitted.width)//2,240+(720-fitted.height)//2))
    return result


def render(content, company):
    title = (content.get("ex_title") or content.get("key_line") or "").strip()
    labels = [str(l).strip() for l in content.get("ex_labels") or [] if str(l).strip()]
    scene = (content.get("ex_scene") or "").strip()
    if not title or not 2<=len(labels)<=6 or not scene:
        return None
    signature = C._signature_name(company)
    if signature:
        signature = "By " + signature
    try:
        page = page_for(company,title,labels,signature)
    except OverflowError:
        return None
    targets = C._explainer_targets(content)
    scene = drawable(scene)
    prompt = brief(scene,[drawable(t) for t in targets] or labels,content.get("ex_accent"))
    check = C._words_check("a numbered editorial illustration", [title,*labels,signature],
                           scene + ". Red accent on " + (content.get("ex_accent") or "the key detail"))
    check += (
        " The app typesets the title, bottom key and signature. The picture itself may contain only one "
        "marker per key entry. Each numeral is expected twice overall, once on the drawing and once below. "
        "Verify each marker against its matching key entry. Reject missing, duplicate, unreadable or "
        "swapped markers, a marker on the wrong object, extra lettering inside the art, impossible anatomy "
        "or an unsupported direction of flow. A field described as empty must look empty, not filled "
        "or redacted. The numbered key supersedes any requests for handwritten labels. "
        "If a repair is needed describe only changes to the landscape art. The editor receives no header or "
        "key. Never instruct it to add words or a legend.")
    img = C._checked_image(prompt,check,ratio="3:2",size=C.AI_IMAGE_SIZE,
                           compose=lambda art: compose(page,art),judge_min=C.JUDGE_MIN["explainer"],
                           point=content.get("post_text",""),marker_count=len(labels),
                           brand=C._review_brand(company))
    if img is None:
        return None
    import explainer_callouts
    chosen = explainer_callouts.select(img,labels,_theme(company))
    if chosen is img:
        chosen.info["guide_layout"] = "numbered_art"
        copy = " ".join(f"{i}. {s}" for i,s in enumerate(labels,1))
    else:
        chosen.info["guide_layout"] = "direct_art"
        copy = ". ".join(labels)
    chosen.info["guide_alt"] = title.rstrip(".") + ". " + copy
    return chosen
