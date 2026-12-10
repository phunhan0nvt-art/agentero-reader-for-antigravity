"""Infer a navigation outline without changing the original PDF."""
from collections import Counter, OrderedDict
import re
import unicodedata

import pymupdf as pdf

_LIMIT = 1500
_MAX_PAGES = 300
_CACHE = OrderedDict()
_FLAGS = pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES
_PREFIX = r"(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?|[IVXLCDM]{1,7}\.|[A-Z](?:\.\d{1,2}){1,3}\.?|[A-Z]\.?)"
_NUMBERED = re.compile(rf"^({_PREFIX})\s+(.+)$")
_MAJOR = re.compile(
    r"^(?:abstract|introduction|background|related works?|overview|methods?|methodology|"
    r"preliminaries|problem (?:definition|formulation)|materials and methods|"
    r"(?:experimental )?(?:setup|results)|experiments?|evaluation|results and discussion|"
    r"discussion|conclusions?(?: and (?:discussion|future work))?|limitations?|future work|"
    r"acknowledg(?:e)?ments?|references|bibliography|supplementary materials?|technical appendices|appendix|"
    r"摘要|引言|绪论|相关工作|研究方法|实验(?:结果|设置)?|讨论|结论|致谢|参考文献|附录)$",
    re.I,
)
_ABSTRACT = re.compile(r"^(Abstract|摘要)(?=\s*[:：—–-])", re.I)
_CAPTION = re.compile(r"^(?:figure|fig\.?|table|algorithm|listing|图|表)\s*[\d一二三四五六七八九十]", re.I)
_BACK_MATTER = re.compile(r"^(?:appendix|technical appendices|supplementary|附录)", re.I)
_CHECKLIST = re.compile(r"^(?:[\w -]+ )?paper checklist$", re.I)
_BOLD = re.compile("bold|demi|semibold|(?<!re)medi(?:um)?", re.I)
_ITALIC = re.compile("ital|oblique", re.I)


def _text(spans):
    return " ".join(unicodedata.normalize("NFKC", "".join(s["text"] for s in spans)).split())


def _style(spans):
    pieces = [(len(s["text"].strip()), s) for s in spans if s["text"].strip()]
    total = sum(n for n, _ in pieces)
    bold = sum(n for n, s in pieces if s["flags"] & 16 or _BOLD.search(s["font"]))
    italic = sum(n for n, s in pieces if s["flags"] & 2 or _ITALIC.search(s["font"]))
    sizes = Counter()
    for n, span in pieces:
        sizes[round(span["size"] * 2) / 2] += n
    return sizes.most_common(1)[0][0], bold / total, italic / total


def _extract(doc):
    lines, body = [], Counter()
    for index in range(min(len(doc), _MAX_PAGES)):
        page = doc[index]
        try:
            blocks = page.get_text("dict", flags=_FLAGS)["blocks"]
        except (RuntimeError, ValueError):
            continue
        for block in blocks:
            group = [(l, _text(l["spans"])) for l in block.get("lines", ()) if abs(l["dir"][1]) < .15]
            group = [(l, t) for l, t in group if t]
            i = 0
            while i < len(group):
                line, value = group[i]
                size, bold, italic = _style(line["spans"])
                # Some TeX producers emit the number as a separate line at the same baseline.
                if re.fullmatch(_PREFIX, value) and i + 1 < len(group):
                    nextline, following = group[i + 1]
                    gap = nextline["bbox"][0] - line["bbox"][2]
                    if following[0].isalpha() and -.5 <= gap <= size * 5 and abs(nextline["bbox"][1] - line["bbox"][1]) <= size * .4:
                        ns, nb, ni = _style(nextline["spans"])
                        if abs(size - ns) <= .5 and abs(bold - nb) <= .35:
                            value += " " + following
                            italic = max(italic, ni)
                            i += 1
                i += 1
                if len(value) >= 40 and len(group) > 1 and bold < .5:
                    body[size] += sum(c.isalpha() for c in value)
                frac_y = line["bbox"][1] / page.rect.height
                if .035 <= frac_y <= .94:
                    # Run-in headings appear as a bold first fragment followed by regular
                    # prose on the same baseline, with a normal paragraph on the next line.
                    run_in = False
                    if i == 1 and len(group) > 2 and bold > .85 and value.endswith((".", "。")):
                        follow, third = group[1][0], group[2][0]
                        _, next_bold, _ = _style(follow["spans"])
                        run_in = (next_bold < .4 and 0 <= follow["bbox"][0] - line["bbox"][2] <= 2 * size
                                  and abs(follow["bbox"][1] - line["bbox"][1]) <= .3 * size
                                  and abs(third["bbox"][0] - line["bbox"][0]) <= 1.2 * size)
                    lines.append((index + 1, frac_y, value, size, bold, italic, len(group), run_in))
    return lines, body.most_common(1)[0][0] if body else 10.0


def _fallback(doc):
    lines, body = _extract(doc)
    counts = Counter(t.casefold() for _, _, t, *_ in lines)
    result, seen = [], set()
    entered = after_refs = ieee = False
    for page, y, value, size, bold, italic, group, run_in in lines:
        lead = _ABSTRACT.match(value)
        if page == 1 and lead and bold >= .8 and .09 < y < .62:
            value = lead[1]
        if not 3 <= len(value) <= 140 or _CAPTION.match(value):
            continue
        m = _NUMBERED.match(value)
        prefix, label = m.groups() if m else ("", value)
        major = bool(_MAJOR.fullmatch(label.rstrip(":：")))
        caps = label.isupper() and sum(c.isalpha() for c in label) >= 4
        strong = bold >= .82 or caps
        large = size >= body + .65
        if page == 1 and not entered and not major and not prefix and y < .36:
            continue
        if page == 1 and not entered and size >= body + 3.0 and not major:
            continue
        if counts[value.casefold()] > 1 and not (major or prefix):
            continue
        if (not label[0].isalpha() or sum(c.isalpha() for c in label) < (2 if major else 3)
                or len(label.split()) > 17 or re.search(r"https?://|@|\[[0-9]+\]", label)
                or label.endswith((",", ";", "，", "；", "—"))):
            continue
        if after_refs:
            if _BACK_MATTER.match(label) and strong and large:
                after_refs = False
            elif not (_CHECKLIST.fullmatch(label) and strong and large):
                continue
        if lead and page == 1 and major:
            level = 1
        elif prefix and major and (strong or large):
            level = 1 if caps or large else 1 + min(2, prefix.rstrip(".").count("."))
            ieee = ieee or (caps and bool(re.fullmatch(r"[IVXLCDM]+\.", prefix)))
        elif prefix and (strong or large or ieee and italic > .85 and re.fullmatch(r"[A-Z]\.", prefix)):
            if len(label.split()) > 10 and label.endswith((".", "。")):
                continue
            num = prefix.rstrip(".")
            if "." in num:
                level = min(3, 1 + num.count("."))
            elif ieee and re.fullmatch(r"[A-Z]\.", prefix) and not caps and not large:
                level = 2
            else:
                level = 1
        elif major and (strong or large or group == 1 and label.casefold() == "abstract"):
            level = 2 if large and not caps and size < body + 1.4 and result and label.casefold() not in ("references", "bibliography", "abstract") else 1
        elif strong and large and not label.endswith((".", "。")):
            level = 1 if size >= body + 1.4 else 2
        elif run_in and entered and not after_refs and bold >= .85 and size >= body - .25 and result[-1][0] >= 2:
            words = re.findall(r"[^\W\d_][\w’-]*", label)
            if not 2 <= len(words) <= 10 or sum(w[0].isupper() for w in words) < 2:
                continue
            level = min(3, result[-1][0] + 1)
        else:
            continue
        key = value.casefold()
        if key in seen:
            continue
        level = min(level, result[-1][0] + 1) if result else 1
        result.append([level, value, page])
        entered = True
        seen.add(key)
        if label.casefold() in ("references", "bibliography", "参考文献"):
            after_refs = True
        if len(result) == _LIMIT:
            break
    return result


def document_outline(doc, cache_key=None):
    """Prefer author bookmarks; otherwise infer [level, title, 1-based page]."""
    if cache_key is not None and cache_key in _CACHE:
        _CACHE.move_to_end(cache_key)
        return _CACHE[cache_key]
    toc = doc.get_toc()[:_LIMIT] or _fallback(doc)
    if cache_key is not None:
        _CACHE[cache_key] = toc
        if len(_CACHE) > 24:
            _CACHE.popitem(last=False)
    return toc
