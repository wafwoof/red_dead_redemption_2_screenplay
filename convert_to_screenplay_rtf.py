#!/usr/bin/env python3
from __future__ import annotations

import html as html_lib
import re
import urllib.request
from pathlib import Path
from typing import Iterable


# Letter page and margins in twips (1440 per inch), matching Fade In's export
PAPER_W = 12240
PAPER_H = 15840
MARG_L = 1797
MARG_R = 1797
MARG_T = 1508
MARG_B = 1292

# Fade In paragraph styles (s1-s7 are defined in the stylesheet)
STYLE_NORMAL = "\\s0\\f0\\fs24\\sb0\\sl240"
STYLE_SCENE = "\\s1\\f0\\caps\\fs24\\sb480\\sl240\\ql"
STYLE_ACTION = "\\s2\\f0\\fs24\\sb240\\sl240\\ql"
STYLE_CHARACTER = "\\s3\\f0\\caps\\fs24\\sb240\\sl240\\li3472\\ql"
STYLE_PAREN = "\\s4\\f0\\fs24\\sb0\\sl240\\li2778\\ri2778\\ql"
STYLE_DIALOGUE = "\\s5\\f0\\fs24\\sb0\\sl240\\li1804\\ri1389\\ql"
STYLE_TRANSITION = "\\s6\\f0\\caps\\fs24\\sb240\\sl240\\li5556\\ri694\\qr"
STYLE_SHOT = "\\s7\\f0\\caps\\fs24\\sb240\\sl240\\ql"

SOURCE_URL = "https://game-scripts-wiki.blogspot.com/2022/01/red-dead-redemption-2.html"
OUTPUT_PATH = "Red_Dead_Redemption_2_Screenplay.rtf"

def rtf_escape(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == "{":
            out.append("\\{")
        elif ch == "}":
            out.append("\\}")
        elif ch == "\n":
            out.append("\\line ")
        elif ch == "\r":
            continue
        elif ch == "\t":
            out.append("\\tab ")
        elif 32 <= code < 127:
            out.append(ch)
        elif code <= 0x7FFF:
            out.append(f"\\u{code}?")
        elif code <= 0xFFFF:
            out.append(f"\\u{code - 65536}?")
        else:
            adjusted = code - 0x10000
            high = 0xD800 + (adjusted >> 10)
            low = 0xDC00 + (adjusted & 0x3FF)
            out.append(f"\\u{high - 65536}?\\u{low - 65536}?")
    return "".join(out)


def clean_html_text(fragment: str) -> str:
    # Strip tags, unescape entities, normalize spaces
    text = re.sub(r"<[^>]+>", "", fragment)
    text = html_lib.unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t\r\n]+", " ", text)
    return text.strip()


def extract_post_body(raw_html: str) -> str:
    # Find the transcript body
    start = raw_html.find("<div id='post-toc'>")
    if start == -1:
        start = raw_html.find('<div id="post-toc">')
    if start == -1:
        m = re.search(r"class=['\"]post-body[^'\"]*['\"][^>]*>", raw_html)
        if not m:
            raise ValueError("Could not locate post body in HTML.")
        start = m.end()

    end = raw_html.find("<div class='post-footer", start)
    if end == -1:
        end = raw_html.find('<div class="post-footer', start)
    if end == -1:
        end = len(raw_html)
    return raw_html[start:end]


def parse_metadata(body_html: str) -> dict[str, str]:
    # Read title and publication details
    meta: dict[str, str] = {
        "title": "RED DEAD REDEMPTION II",
        "presenter": "ROCKSTAR GAMES",
        "writers": "Dan Houser, Michael Unsworth, Rupert Humphries",
        "developer": "Rockstar Games",
        "publisher": "Rockstar Games",
        "release_date": "October 26, 2018",
        "platforms": "PlayStation 4, Xbox One, PC",
        "genre": "Action-Adventure",
        "epigraph": "",
    }

    # Epigraph
    p_match = re.search(r"<p>(.*?)</p>", body_html, re.S | re.I)
    if p_match:
        epi = clean_html_text(p_match.group(1))
        if epi and "Platforms" not in epi:
            meta["epigraph"] = epi

    # Publication details
    table_match = re.search(r"<table>(.*?)</table>", body_html, re.S | re.I)
    if table_match:
        rows = re.findall(r"<tr>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*</tr>", table_match.group(1), re.S | re.I)
        key_map = {
            "platforms": "platforms",
            "release date": "release_date",
            "genre": "genre",
            "developer": "developer",
            "publisher": "publisher",
            "writer(s)": "writers",
            "writers": "writers",
        }
        for k_raw, v_raw in rows:
            k = clean_html_text(k_raw).lower()
            v = clean_html_text(v_raw)
            if k in key_map and v:
                meta[key_map[k]] = v

    # Presenter and title
    center_match = re.search(r"<center>(.*?)</center>", body_html, re.S | re.I)
    if center_match:
        center_txt = center_match.group(1)
        parts = [clean_html_text(p) for p in re.split(r"<br\s*/?>", center_txt, flags=re.I)]
        parts = [p for p in parts if p]
        if len(parts) >= 2:
            presenter = re.sub(r"\s*presents\s*$", "", parts[0], flags=re.I).strip()
            if presenter:
                meta["presenter"] = presenter
            meta["title"] = parts[1]
        elif len(parts) == 1:
            meta["title"] = parts[0]

    return meta


def normalize_action_text(text: str) -> str:
    return text.strip("[] \t\r\n")


def split_dialogue_segments(raw_text: str) -> list[tuple[str, str]]:
    # Split speech, parentheticals, and trailing action
    parts = re.split(r"(\([^)]{1,140}\))", raw_text)
    segments: list[tuple[str, str]] = []
    non_empty = [p.strip() for p in parts if p and p.strip()]

    for idx, part in enumerate(non_empty):
        if part.startswith("(") and part.endswith(")"):
            is_last = idx == len(non_empty) - 1
            inner = part[1:-1].strip()
            # Longer final parentheticals are usually stage business
            if is_last and len(segments) > 0:
                if len(inner.split()) >= 3:
                    sent = inner[0].upper() + inner[1:]
                    if not sent.endswith((".", "!", "?")):
                        sent += "."
                    segments.append(("action", sent))
                else:
                    segments.append(("paren", part))
            else:
                segments.append(("paren", part))
        else:
            segments.append(("dialogue", part))
    return segments


def parse_script_events(body_html: str) -> list[tuple[str, str, str]]:
    # Parse transcript HTML into screenplay events
    title_end = body_html.find("</center>")
    script_html = body_html[title_end + len("</center>"):] if title_end != -1 else body_html

    script_html = re.sub(
        r"<b>\s*<i>\[([^:<]+):</i></b>,?\s*([^<\n]+?)(\]?)<br\s*/?>",
        r"<i>[\1, \2]</i><br />",
        script_html,
        flags=re.S,
    )

    script_html = re.sub(
        r"<a\b[^>]*>\s*(<h[234]\b[^>]*>.*?</h[234]>)\s*</a>",
        r"\1",
        script_html,
        flags=re.S | re.I,
    )
    script_html = re.sub(r"</?(?:font|p|div|span|a)\b[^>]*>", "", script_html, flags=re.I)

    script_html = re.sub(r"(<h[234]\b[^>]*>.*?</h[234]>)", r"\n<BR_SPLIT>\1<BR_SPLIT>\n", script_html, flags=re.S | re.I)
    script_html = re.sub(r"(<center\b[^>]*>.*?</center>)", r"\n<BR_SPLIT>\1<BR_SPLIT>\n", script_html, flags=re.S | re.I)
    script_html = re.sub(r"<br\s*/?>", "<BR_SPLIT>", script_html, flags=re.I)

    chunks = script_html.split("<BR_SPLIT>")
    events: list[tuple[str, str, str]] = []

    for raw in chunks:
        chunk = raw.strip()
        if not chunk:
            continue

        heading = None
        for tag, kind in (("h2", "chapter"), ("h3", "scene"), ("h4", "subscene")):
            heading = re.match(rf"^<{tag}\b[^>]*>(.*?)</{tag}>$", chunk, re.S | re.I)
            if heading:
                text = clean_html_text(heading.group(1))
                if text:
                    events.append((kind, text, ""))
                break
        if heading:
            continue

        ctr = re.match(r"^<center\b[^>]*>(.*?)</center>$", chunk, re.S | re.I)
        if ctr:
            txt = clean_html_text(ctr.group(1))
            if txt:
                events.append(("the_end", txt, ""))
            continue

        ital = re.match(r"^<i>(.*?)</i>$", chunk, re.S | re.I)
        if ital:
            txt = normalize_action_text(clean_html_text(ital.group(1)))
            if txt:
                events.append(("action", txt, ""))
            continue

        dlg = re.match(r"^<b>(.*?)</b>\s*(.*)$", chunk, re.S | re.I)
        if dlg:
            speaker = clean_html_text(dlg.group(1)).rstrip(":").strip()
            speech = clean_html_text(dlg.group(2))
            if speaker.upper() == "THE END" and not speech:
                events.append(("the_end", "THE END", ""))
            elif speaker and speech:
                events.append(("speech", speaker, speech))
            elif speaker:
                events.append(("action", speaker, ""))
            continue

        plain = clean_html_text(chunk)
        if not plain:
            continue

        if plain.startswith("]") or plain.endswith("]"):
            events.append(("action", normalize_action_text(plain), ""))
        elif plain.startswith("(") and plain.endswith(")"):
            events.append(("action", plain[1:-1].strip(), ""))
        elif re.match(r"^A few (?:days|weeks|months|years) later", plain, re.I):
            events.append(("super", f"SUPER: {plain.upper()}", ""))
        elif plain == "GOODBYE LETTER FROM MARY":
            events.append(("letter_header", plain, ""))
        else:
            events.append(("action", plain, ""))

    return events


def add_para(
    parts: list[str],
    style: str,
    text: str = "",
    *,
    align: str = "",
    bold: bool = False,
    underline: bool = False,
    page_break_before: bool = False,
) -> None:
    if align:
        style = re.sub(r"\\q[lcr]$", "", style) + f"\\q{align}"
    if not re.search(r"\\q[lcr]$", style):
        style += "\\ql"
    pagebb = "\\pagebb" if page_break_before else ""
    mods = ("\\b " if bold else "") + ("\\ul " if underline else "")
    parts.append(f"\\pard\\plain {pagebb}{style} {mods}{rtf_escape(text)}\\par\n")


def add_blank(parts: list[str], count: int = 1, align: str = "") -> None:
    for _ in range(count):
        add_para(parts, STYLE_NORMAL, align=align)


def add_header(parts: list[str]) -> None:
    parts.append(
        "{\\rtf1\\ansi\n"
        "{\\fonttbl\\f0 Courier Screenplay;}\n\n"
        f"\\psz1\\paperw{PAPER_W}\\paperh{PAPER_H}\n"
        f"\\margl{MARG_L}\\margr{MARG_R}\\margt{MARG_T}\\margb{MARG_B}\n"
        "\\deftab720\n\n"
        "{\\stylesheet{\\f0 \\sbasedon222\\snext0 Normal;}\n"
        "{\\s1\\f0\\caps\\fs24\\sb480\\sl240\\ql\\snext2\\sbasedon0 SCENE HEADING;}\n"
        "{\\s2\\f0\\fs24\\sb240\\sl240\\ql\\snext0\\sbasedon0 ACTION;}\n"
        "{\\s3\\f0\\caps\\fs24\\sb240\\sl240\\li3472\\ql\\snext5\\sbasedon0 CHARACTER;}\n"
        "{\\s4\\f0\\fs24\\sb0\\sl240\\li2778\\ri2778\\ql\\snext5\\sbasedon0 PARENTHETICAL;}\n"
        "{\\s5\\f0\\fs24\\sb0\\sl240\\li1804\\ri1389\\ql\\snext2\\sbasedon0 DIALOGUE;}\n"
        "{\\s6\\f0\\caps\\fs24\\sb240\\sl240\\li5556\\ri694\\qr\\snext1\\sbasedon0 TRANSITION;}\n"
        "{\\s7\\f0\\caps\\fs24\\sb240\\sl240\\ql\\snext2\\sbasedon0 SHOT;}\n"
        "}\n\n"
    )


def add_cover_page(parts: list[str], meta: dict[str, str]) -> None:
    title = meta.get("title", "RED DEAD REDEMPTION II").upper()
    writers = meta.get("writers", "")

    add_blank(parts, 16)
    add_para(parts, STYLE_NORMAL, title, align="c", underline=True)
    add_blank(parts, 3, align="c")
    add_para(parts, STYLE_NORMAL, "Written by", align="c")
    add_blank(parts, 1, align="c")
    add_para(parts, STYLE_NORMAL, writers, align="c")
    add_blank(parts, 15)
    add_para(parts, STYLE_NORMAL, f"Release Date: {meta.get('release_date', '')}")
    add_para(parts, STYLE_NORMAL, f"Platforms: {meta.get('platforms', '')}")
    add_para(parts, STYLE_NORMAL, f"Genre: {meta.get('genre', '')}")
    add_blank(parts)
    add_para(parts, STYLE_NORMAL, "Transcript Source: Game Scripts Wiki")
    parts.append("\\line\\page\n\n")


def add_body(
    parts: list[str],
    meta: dict[str, str],
    events: Iterable[tuple[str, str, str]],
    chapter_page_breaks: bool = True,
) -> None:
    title = meta.get("title", "RED DEAD REDEMPTION II").upper()
    add_para(parts, STYLE_NORMAL, title, align="c", bold=True)

    epigraph = meta.get("epigraph", "")
    if epigraph:
        add_para(parts, STYLE_SHOT, "TITLE CARD:")
        add_para(parts, STYLE_ACTION, epigraph)

    add_para(parts, STYLE_ACTION, "FADE IN:")

    first_chapter = True
    last_speaker: str | None = None
    interrupted = False  # non-dialogue seen since last_speaker spoke
    for kind, primary, secondary in events:
        if kind == "chapter":
            pb = chapter_page_breaks and not first_chapter
            first_chapter = False
            add_para(parts, STYLE_NORMAL, primary.upper(), align="c", bold=True, page_break_before=pb)
            last_speaker = None
        elif kind == "scene":
            add_para(parts, STYLE_SCENE, primary)
            last_speaker = None
        elif kind == "subscene":
            add_para(parts, STYLE_SHOT, primary)
            interrupted = True
        elif kind == "super":
            add_para(parts, STYLE_SHOT, primary)
            interrupted = True
        elif kind == "letter_header":
            add_para(parts, STYLE_SHOT, f"INSERT - {primary}")
            interrupted = True
        elif kind == "action":
            add_para(parts, STYLE_ACTION, primary)
            interrupted = True
        elif kind == "speech":
            speaker = primary.upper()
            segments = split_dialogue_segments(secondary)
            if not segments:
                continue

            cont = " (cont'd)" if speaker == last_speaker and interrupted else ""
            add_para(parts, STYLE_CHARACTER, speaker + cont)
            last_speaker = speaker
            interrupted = False

            for seg_kind, seg_text in segments:
                if seg_kind == "paren":
                    add_para(parts, STYLE_PAREN, seg_text)
                elif seg_kind == "dialogue":
                    add_para(parts, STYLE_DIALOGUE, seg_text)
                elif seg_kind == "action":
                    add_para(parts, STYLE_ACTION, seg_text)
                    interrupted = True
        elif kind == "the_end":
            add_para(parts, STYLE_TRANSITION, "FADE OUT.")
            add_blank(parts)
            add_para(parts, STYLE_ACTION, primary, align="c", bold=True)
            add_blank(parts, 2)


def render_rtf(meta: dict[str, str], events: list[tuple[str, str, str]]) -> str:
    parts: list[str] = []
    add_header(parts)
    add_cover_page(parts, meta)
    add_body(parts, meta, events)
    parts.append("}\n")
    return "".join(parts)


def load_html(source: str) -> str:
    path = Path(source)
    if path.exists():
        return path.read_text(encoding="utf-8", errors="replace")
    if source.startswith(("http://", "https://")):
        req = urllib.request.Request(
            source,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:146.0) "
                    "Gecko/20100101 Firefox/146.0"
                )
            },
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8", errors="replace")
    raise FileNotFoundError(f"Input not found: {source}")


def main() -> int:
    raw_html = load_html(SOURCE_URL)
    body_html = extract_post_body(raw_html)
    meta = parse_metadata(body_html)
    events = parse_script_events(body_html)

    rtf_content = render_rtf(meta, events)

    out_path = Path(OUTPUT_PATH)
    out_path.write_text(rtf_content, encoding="ascii", errors="strict")

    chapters = sum(1 for e in events if e[0] == "chapter")
    scenes = sum(1 for e in events if e[0] == "scene")
    speeches = sum(1 for e in events if e[0] == "speech")
    actions = sum(1 for e in events if e[0] == "action")
    print(
        f"Wrote {out_path} ({out_path.stat().st_size:,} bytes): "
        f"{chapters} chapters, {scenes} missions/scenes, {speeches} speeches, {actions} action blocks."
    )
    return 0


if __name__ == "__main__":
    main()
