# /// script
# requires-python = ">=3.11"
# dependencies = ["pymupdf==1.26.7"]
# ///
"""Antigravity MCP App serving the user's Agentero vault over local stdio."""
from contextlib import closing
from time import monotonic
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, urlencode
from concurrent.futures import ThreadPoolExecutor

import pymupdf as pdf
from pdf_outline import document_outline
import vault_notes
import paper_note_preview
import agent_translation as agent

ROOT = Path(__file__).resolve().parent
READER_HTML = (ROOT / "reader.html").read_bytes()
if "--standalone" in sys.argv and "AGENTERO_VAULT" not in os.environ:
    config=json.loads((ROOT/"mcp_config.json").read_text(encoding="utf-8-sig"))
    os.environ["AGENTERO_VAULT"]=config["mcpServers"]["reader"]["env"]["AGENTERO_VAULT"]
vault_input = os.environ.get("AGENTERO_VAULT", "")
if not vault_input or vault_input.startswith("$" + "{"):
    raise SystemExit("请先在反重力插件设置中填写本地 Agentero 文献库路径。")
VAULT = Path(vault_input).expanduser()
if not VAULT.is_absolute() or not VAULT.is_dir():
    raise SystemExit("Agentero 文献库路径须为已存在的绝对目录。")
VAULT = VAULT.resolve()
CLI = Path(os.environ["AGENTERO_CLI"]).expanduser() if os.environ.get("AGENTERO_CLI") else Path(os.environ["LOCALAPPDATA"]) / "Agentero/cli/agentero.exe"
CACHE = Path(os.environ.get("READER_DATA") or Path(os.environ["LOCALAPPDATA"]) / "AgenteroReader")
CACHE.mkdir(parents=True, exist_ok=True)
DB = CACHE / "translations.sqlite3"
URI = "ui://agentero-reader/paper.html"
UI = {"ui": {"resourceUri": URI}}
output_lock = threading.Lock()
engine_lock = threading.RLock()
mark_lock = threading.Lock()
digest_cache = {}
page_sizes = {}
with closing(sqlite3.connect(DB)) as db, db:
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS translations (document TEXT, source TEXT, zh TEXT NOT NULL, PRIMARY KEY(document,source))")
    db.execute("CREATE TABLE IF NOT EXISTS excerpts (session TEXT PRIMARY KEY, ref TEXT, page INTEGER, quote TEXT, saved INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS model_text (document TEXT, source TEXT, engine TEXT, zh TEXT NOT NULL, PRIMARY KEY(document,source,engine))")


class BrowserHost:
    def __init__(self, port=0, key=None):
        self.key = key or secrets.token_urlsafe(32)
        owner = self
        html = READER_HTML
        if key is not None:
            remember = b"<script>try{localStorage.setItem('reader-path',location.pathname)}catch{}</script>"
            html = html.replace(b"</head>", remember + b"</head>", 1)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def handle(self):
                try:
                    super().handle()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass  # A closed reader can discard an in-flight page.

            def send(self, content, kind):
                self.send_response(200)
                self.send_header("Content-Type",kind)
                self.send_header("Content-Length",str(len(content)))
                self.send_header("Cache-Control","no-store")
                self.send_header("Referrer-Policy","no-referrer")
                self.send_header("X-Content-Type-Options","nosniff")
                if key is not None:
                    self.send_header("X-Agentero-Reader",hashlib.sha256(key.encode()).hexdigest())
                self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
                self.end_headers()
                self.wfile.write(content)

            def allowed(self, suffix):
                return (self.headers.get("Host")==owner.host and
                        urlsplit(self.path).path=="/"+owner.key+"/"+suffix)

            def do_GET(self):
                if key is not None and self.headers.get("Host")==owner.host and urlsplit(self.path).path=="/":
                    landing = """<!doctype html><meta charset=utf-8><title>Agentero 文献阅读器</title>
<p>首次使用这个浏览器时，请双击文献库项目中的「打开文献阅读器」，将打开的本机地址复制到这里。之后可直接使用这个短地址。</p>
<script>try{const p=localStorage.getItem('reader-path'),input=new URLSearchParams(location.search),q=new URLSearchParams();
for(const key of ['ref','page','view'])if(input.has(key))q.set(key,input.get(key));
if(/^\\/[A-Za-z0-9_-]{43}\\/$/.test(p))location.replace(p+(q.size?'?'+q:''))}catch{}</script>"""
                    return self.send(landing.encode(),"text/html; charset=utf-8")
                if not self.allowed(""): return self.send_error(404)
                self.send(html,"text/html; charset=utf-8")

            def do_POST(self):
                if not self.allowed("call") or self.headers.get("Origin")!="http://"+owner.host:
                    return self.send_error(403)
                if self.headers.get("Content-Type")!="application/json": return self.send_error(415)
                try:
                    size=int(self.headers.get("Content-Length","0"))
                    if not 0<size<=4*1024*1024: return self.send_error(413)
                    msg=json.loads(self.rfile.read(size))
                    name,args=msg["name"],msg.get("arguments",{})
                    if name=="handoff":
                        row,_=locate(args["ref"])
                        session=secrets.token_hex(12)
                        with sqlite3.connect(DB,timeout=20) as db:
                            db.execute("INSERT INTO excerpts VALUES (?,?,?,?,unixepoch())",
                                       (session,row["id"],int(args["page"]),args["text"]))
                        data={"session":session}
                    else:
                        if name not in {t["name"] for t in TOOLS} | NOTE_NAMES | CATALOG_NAMES: raise ValueError("未知操作")
                        data=operate(name,args)
                    result={"structuredContent":data}
                except Exception as exc:
                    result={"isError":True,"content":[{"type":"text","text":str(exc)[:350]}]}
                self.send(json.dumps(result,ensure_ascii=False).encode(),"application/json")

        self.http=ThreadingHTTPServer(("127.0.0.1",port),Handler)
        self.host="127.0.0.1:"+str(self.http.server_port)
        self.http_thread=threading.Thread(target=self.http.serve_forever,daemon=True)
        self.http_thread.start()

    def url(self, ref="", page=1):
        return "http://"+self.host+"/"+self.key+"/?"+urlencode({"ref":ref,"page":page})


browser_host=None
browser_lock=threading.Lock()


def browser_url(ref="",page=1):
    global browser_host
    with browser_lock:
        if browser_host is None: browser_host=BrowserHost()
        return browser_host.url(ref,page)


def cli(*args):
    proc = subprocess.run([str(CLI), "--vault", str(VAULT), "--json", *map(str, args)],
                          capture_output=True, encoding="utf-8", errors="replace", timeout=55,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        reply = json.loads(proc.stdout)
    except ValueError:
        raise ValueError((proc.stderr or "Agentero 没有返回数据")[:350])
    if not reply.get("ok"):
        raise ValueError(str(reply.get("error") or "Agentero 操作失败")[:450])
    return reply["data"]


def papers():
    return cli("paper", "list")


def locate(ref):
    row = next((p for p in papers() if p["id"] == ref), None)
    if not row:
        raise ValueError("论文未在当前 Agentero 库中登记")
    folder = (VAULT / row["path"]).resolve()
    if not folder.is_relative_to(VAULT):
        raise ValueError("论文目录超出文献库")
    files = [p for p in folder.glob("*.pdf") if p.resolve().is_relative_to(folder)]
    preferred = next((p for p in files if p.stem == ref or p.stem == folder.name), None)
    if not preferred and len(files) != 1:
        raise ValueError("论文目录中没有可唯一识别的主 PDF")
    return row, preferred or files[0]


def open_paper_note(args):
    if set(args) != {"ref"} or not isinstance(args["ref"], str):
        raise ValueError("请选择库中论文")
    row = next((p for p in papers() if p["id"] == args["ref"]), None)
    if row is None:
        raise ValueError("论文未在当前 Agentero 库中登记")
    folder = row["path"].replace(chr(92), "/")
    if not folder.startswith("papers/"):
        raise ValueError("论文目录超出文献库")
    path = vault_notes.note_file(VAULT, folder + "/NOTES.md", {folder})
    if not path.is_file():
        return {"opened": False}
    if agent_engine() == "Antigravity":
        return {"opened": False, "noteUri": path.as_uri()}
    try:
        os.startfile(str(path), "open")
    except OSError as exc:
        raise ValueError("Windows 无法打开笔记，请检查 Markdown 默认应用。") from exc
    return {"opened": True}


def fingerprint(path):
    stat = path.stat()
    key = (path, stat.st_size, stat.st_mtime_ns)
    if key not in digest_cache:
        with path.open("rb") as stream:
            digest_cache[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return digest_cache[key]


def normalize(text):
    return re.sub(r"\s+", " ", text).strip()


def cache_key(text):
    return hashlib.sha256(("zh-CN:v1:" + text).encode()).hexdigest()


def agent_engine():
    return "Codex" if "--codex" in sys.argv else "Antigravity"


def translated_page(path,number,result,doc_id):
    layout=agent.read_layout(DB,path,doc_id,number)
    if abs(result["width"]-layout["width"])>1 or abs(result["height"]-layout["height"])>1:
        raise ValueError("PDF 页面方向与 DSH 排版坐标不匹配。")
    result.update(blocks=layout["blocks"],obstacles=layout["obstacles"],paragraphs=[])
    agent.cached(DB,VAULT,doc_id,agent_engine(),result["blocks"])


def geometry(page, bbox):
    rect = pdf.Rect(bbox) * page.rotation_matrix
    return [round(x, 2) for x in rect]


def text_style(spans):
    weights = {}
    for span in spans:
        key = (span["font"], span["size"], span["flags"], span["color"])
        weights[key] = weights.get(key, 0) + sum(not ch.isspace() for ch in span["text"])
    font, size, flags, color = max(weights, key=weights.get)
    return {"font": font, "size": size, "bold": bool(flags & 16), "italic": bool(flags & 2),
            "color": {"r": (color >> 16) & 255, "g": (color >> 8) & 255, "b": color & 255}}


def centered_heading_space(page, block):
    # A PDF text box ends at the last glyph. A centered heading often has a
    # much wider line to typeset into, particularly with bilingual titles.
    x, y, right, bottom = block["box"]
    width = page.rect.width
    size = block["style"]["size"]
    if (not block["style"]["bold"] or size < 11
            or bottom-y > size*1.7 or abs((x+right-width)/2) > width*.025):
        return
    strip = page.get_pixmap(clip=pdf.Rect(0, y, width, bottom), colorspace=pdf.csGRAY, alpha=False)
    pixels = strip.samples
    def clear(column):
        return all(pixels[row*strip.stride+column] >= 249 for row in range(strip.height))
    left, end = int(x), min(strip.width, int(right)+1)
    margin = int(width*.07)
    while left > margin and clear(left-1):
        left -= 1
    while end < strip.width-margin and clear(end):
        end += 1
    extra = max(0, min(x-left, end-right)-2)
    block["centered"] = True
    block["layoutBox"] = [x-extra,y,right+extra,bottom]


def extract(page):
    lines, blocks, paragraphs = [], [], []
    for raw in page.get_text("dict", flags=pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES)["blocks"]:
        raw_lines = raw.get("lines", [])
        # Some PDFs put a whole table in a single text block. Replacing its
        # bounding rectangle would also erase untranslated numeric columns.
        columns = False
        for i, line in enumerate(raw_lines):
            x, y, r, b = line["bbox"]
            if any(abs(y-other["bbox"][1]) < max(1, (b-y)*.25)
                   and (x-other["bbox"][2] > (b-y)*.55 or other["bbox"][0]-r > (b-y)*.55)
                   for other in raw_lines[:i]):
                columns = True
                break
        groups = [[line] for line in raw_lines] if columns else [raw_lines]
        for group_lines in groups:
            extract_group(page, group_lines, lines, blocks, paragraphs)
    for block in blocks:
        centered_heading_space(page, block)
    return lines, blocks, paragraphs


def extract_group(page, raw_lines, lines, blocks, paragraphs):
    group = []
    spans = []
    source_spans = []
    starts = []
    protected = False
    for line in raw_lines:
        txt = "".join(s["text"] for s in line["spans"])
        if txt.strip():
            lines.append({"text":txt,"box":geometry(page,line["bbox"])})
            group.append(txt.strip())
            source_spans.extend(line["spans"])
            starts.append(geometry(page,line["bbox"])[0])
            rotated = abs(line.get("dir",(1,0))[1]) > .1
            math_size = max((s["size"] for s in line["spans"]
                             if re.search(r"math|symbol|cmmi|cmsy|cmex|msam|msbm",s.get("font",""),re.I)), default=0)
            previous = None
            for span in line["spans"]:
                keep = rotated or re.search(r"math|symbol|cmmi|cmsy|cmex|msam|msbm",span.get("font",""),re.I) or re.search(r"[∑∫√∂∏≠≤≥∞∇≈⊗=]",span["text"])
                # TeX often sets roman subscripts such as d_model in the
                # body font. A lowered, smaller label belongs to the math.
                if previous and previous[1] and span["size"] <= previous[0]["size"]*.85:
                    keep = True
                if span["size"] <= math_size*.85 and re.fullmatch(r"\s*[\w,.-]+\s*",span["text"]):
                    keep = True
                if span["flags"] & 1 and (protected or keep):
                    keep = True
                previous = (span, bool(keep))
                protected = protected or bool(keep)
                if not keep and re.search(r"[^\W\d_]{2,}",span["text"]):
                    spans.append({"text":normalize(span["text"]),"box":geometry(page,span["bbox"]),
                                  "style":text_style([span])})
    text = normalize(" ".join(group))
    if protected:
        if len(spans)>1:
            paragraphs.append({"text":text,"start":len(blocks),"end":len(blocks)+len(spans)})
        blocks.extend(spans)
    elif text and any(ch.isalpha() for ch in text):
        style = text_style(source_spans)
        indent = starts[0] - min(starts)
        rect = pdf.Rect(raw_lines[0]["bbox"])
        for line in raw_lines[1:]:
            rect |= line["bbox"]
        blocks.append({"text":text,"box":geometry(page,rect),"style":style,
                       "indent":indent if indent > style["size"] * .5 else 0})


def annotations(folder, number):
    path = folder / "marks/annotations.json"
    if not path.is_file():
        return []
    items = []
    for obj in json.loads(path.read_text(encoding="utf-8-sig")):
        a = obj.get("annotation", {})
        if a.get("pageIndex") != number - 1:
            continue
        rects = []
        for rect in a.get("segmentRects") or [a.get("rect")]:
            if rect:
                x,y = rect["origin"]["x"],rect["origin"]["y"]
                rects.append([x,y,x+rect["size"]["width"],y+rect["size"]["height"]])
        items.append({"quote":a.get("custom",{}).get("quote",""),"comment":a.get("contents",""),
                      "color":a.get("strokeColor") or "#fcd34d","rects":rects})
    return items


def page_data(path, number, image=True, original=False):
    with engine_lock, pdf.open(path) as doc:
        if not 1 <= number <= len(doc):
            raise ValueError("页码超出范围")
        page = doc[number-1]
        lines, blocks, paragraphs = extract(page)
        result = {"width":page.rect.width,"height":page.rect.height,"page":number,
                  "pages":len(doc),"blocks":blocks,"paragraphs":paragraphs}
        if original:
            result["text"]=page.get_text()
        if image:
            key=(path, path.stat().st_mtime_ns)
            if key not in page_sizes:
                page_sizes[key]=[[r.width,r.height] for r in (doc[n].rect for n in range(len(doc)))]
            scale = min(2.1, 1700/max(page.rect.width,page.rect.height))
            pix = page.get_pixmap(matrix=pdf.Matrix(scale,scale), colorspace=pdf.csRGB, alpha=False)
            result.update(image=base64.b64encode(pix.tobytes("jpeg",jpg_quality=87)).decode(),
                          lines=lines,sizes=page_sizes[key],outline=document_outline(doc, cache_key=key),marks=annotations(path.parent,number),
                          links=[{"box":geometry(page,l["from"]),"page":l["page"]+1} for l in page.get_links()
                                 if l.get("kind")==pdf.LINK_GOTO and l.get("page",-1)>=0]+
                                [{"box":geometry(page,l["from"]),"uri":l["uri"]} for l in page.get_links()
                                 if l.get("kind")==pdf.LINK_URI and l.get("uri","").lower().startswith(("https://","http://"))])
    return result


translation_workers=ThreadPoolExecutor(max_workers=2)
translation_jobs={}
translation_jobs_lock=threading.Lock()


def translation_ticket(name,args):
    now=monotonic()
    with translation_jobs_lock:
        for key,(future,last) in list(translation_jobs.items()):
            if future.done() and now-last>600: del translation_jobs[key]
        if name=="translation_poll":
            token=args["ticket"]
            if token not in translation_jobs: raise ValueError("翻译状态已过期，可从本机缓存继续。")
            future,_=translation_jobs[token]
            translation_jobs[token]=(future,now)
            return future.result() if future.done() else {"ticket":token}
        if sum(not future.done() for future,_ in translation_jobs.values())>=8:
            raise ValueError("已有翻译任务在运行，请稍后再试。")
        token=secrets.token_urlsafe(18)
        future=translation_workers.submit(operate,name,{**args,"defer":False})
        translation_jobs[token]=(future,now)
        return {"ticket":token}


def note_link_pdf(ref,path,page):
    _, registered=locate(ref)
    if registered.resolve()!=path:
        raise ValueError("引用必须指向该论文登记的主 PDF")
    with engine_lock, pdf.open(path, filetype="pdf") as doc:
        if page>len(doc):
            raise ValueError("引用页码超出范围")


def operate(name,a):
    if name=="open_paper_note":
        return open_paper_note(a) if agent_engine()=="Codex" else paper_note_preview.note(a,VAULT,papers)
    if name=="open_note_link":
        return paper_note_preview.note_link(a,VAULT,papers,note_link_pdf)
    if name=="paper_note_image":
        return paper_note_preview.image(a,VAULT,papers)
    if name=="current_translation_model":
        return agent.selected_model()
    if name=="translation_poll" or (name in ("translate_page","translate_selection") and a.get("defer")):
        return translation_ticket(name,a)
    if name in NOTE_NAMES:
        return vault_notes.handle(name,a,VAULT,DB,papers)
    if name=="catalog_search":
        args=["paper","list","--fields","authors,year,tags,is_read"]
        if a.get("query"): args+=["--query",a["query"]]
        return {"papers":cli(*args)}
    if name=="discover_papers":
        return {"results":cli("discover","arxiv","--keyword",a["query"])}
    if name=="import_paper":
        return {"result":cli("import","id","--",a["identifier"])}
    if name=="manage_paper":
        row=next((p for p in papers() if p["id"]==a["ref"]),None)
        if not row: raise ValueError("请先选择库中论文")
        action=a["action"]
        if action=="recycle": result=cli("paper","delete","--",row["path"])
        elif action=="download": result=cli("paper","download","--",row["id"])
        elif action in ("read","unread"): result=cli("paper","set-read",*(["--false"] if action=="unread" else []),"--",row["id"])
        elif action in ("add_tag","remove_tag") and a.get("tag","").strip():
            result=cli("paper","tag","add" if action=="add_tag" else "rm","--",row["id"],a["tag"].strip())
        else: raise ValueError("请选择有效操作")
        return {"result":result}
    if name=="open_reader":
        rows=papers()
        needle=a.get("paper","").casefold().strip()
        match=next((r for r in rows if needle and needle==r["id"].casefold()),None)
        if not match and needle:
            match=next((r for r in rows if needle in r["title"].casefold()),None)
        return {"papers":rows,"ref":match["id"] if match else "", "page":a.get("page",1),
                "notice":"未找到指定论文，请从列表选择。" if needle and not match else ""}
    if name=="library":
        return {"papers":papers()}
    row,path=locate(a["ref"])
    ref=row["id"]
    number=int(a.get("page",1))
    if name=="find_text":
        query=a["query"].strip()
        if not query: return {"hits":[]}
        hits=[]
        with engine_lock, pdf.open(path) as doc:
            for p in doc:
                rects=p.search_for(query)
                if rects: hits.append({"page":p.number+1,"rects":[geometry(p,r) for r in rects[:120]]})
        return {"hits":hits}
    if name=="save_mark":
        params=["mark","add",ref,"--page",number,"--quote",a["text"]]
        if a.get("comment"): params+=["--comment",a["comment"]]
        with mark_lock:
            cli(*params)
        return {"saved":True}
    doc_id=fingerprint(path)
    engine=agent_engine()
    if name=="translate_selection":
        text=normalize(a["text"])
        if not text or len(text)>20000: raise ValueError("选文应为 1 至 20000 个字符。")
        blocks=[{"text":text}]
        agent.fill(DB,VAULT,doc_id,engine,blocks,row.get("title",ref),a.get("model"))
        return {"zh":blocks[0]["zh"],"engine":engine}
    if name not in ("translation_source","cache_model_translation","read_page","cached_page","translate_page","page_text"):
        raise ValueError("未知操作")
    result=page_data(path,number,image=name=="read_page",original=name in ("page_text","translation_source","translate_page"))
    result["reflow"]=not ((name=="read_page" and a.get("originalOnly")) or name=="page_text")
    if not result["reflow"]:
        agent.cached(DB,VAULT,doc_id,engine,result["blocks"]+result["paragraphs"])
    else:
        translated_page(path,number,result,doc_id)
    blocks=result["blocks"]
    if name in ("translation_source","cache_model_translation"):
        originals={agent.source_key(b):b for b in blocks}
        if name=="translation_source":
            return {"ref":ref,"page":number,"pages":result["pages"],"document":doc_id,"engine":engine,
                    "pageContext":result["text"],"paragraphs":[{"key":k,"original":b["protectedText"],
                    "modelTranslation":b["zh"]} for k,b in originals.items()]}
        if a.get("document")!=doc_id: raise ValueError("PDF 已变化，请重新读取本页原文")
        pairs=a["paragraphs"]
        if not isinstance(pairs,list) or not pairs: raise ValueError("请提供段落及其翻译")
        with sqlite3.connect(DB, timeout=20) as db:
            for pair in pairs:
                k=pair["key"]
                if k not in originals or not agent.valid(originals[k]["protectedText"],pair["zh"]):
                    raise ValueError("段落编号无效或译文改变了保护标记。")
                db.execute("INSERT OR REPLACE INTO model_text VALUES (?,?,?,?)",(doc_id,k,engine,pair["zh"].strip()))
        return {"saved":len(pairs),"engine":engine,"page":number}
    if name=="translate_page":
        agent.fill(DB,VAULT,doc_id,engine,blocks,row.get("title",ref)+"\n"+result.pop("text"),a.get("model"))
    if name=="page_text":
        result.update(ref=ref,title=row.get("title",ref))
    result["engine"]=engine
    result["complete"]=all(b["zh"] for b in blocks)
    return result


def tool(name,description,fields,required=(),panel=False):
    props={key:({"type":"integer","minimum":1} if key=="page" else {"type":"boolean"} if key in ("originalOnly","defer") else {"type":"string"}) for key in fields}
    meta=({"ui":{"resourceUri":URI},"com.google.antigravity/ui":{"entrypoints":[{"type":"aux_pane","title":"Agentero 文献阅读器"}]}}
          if panel else {"ui":{"visibility":["app"],"resourceUri":URI}})
    annotations={"readOnlyHint":name in ("open_paper_note","open_note_link","paper_note_image","library","get_selection","page_text","read_page","cached_page","find_text","translation_source","note_list","note_read","catalog_search","discover_papers"),
                 "destructiveHint":name in ("cache_model_translation","note_save","manage_paper"),
                 "openWorldHint":name in ("translate_selection","translate_page","import_paper","discover_papers","manage_paper")}
    return {"name":name,"description":description,"annotations":annotations,"inputSchema":{"type":"object","properties":props,
            "required":list(required),"additionalProperties":False},"_meta":meta}


TOOLS=[
    tool("open_reader","在反重力聊天右侧打开 Agentero PDF 阅读器。paper 可传库中论文标题或 ID。",["paper","page"],panel=True),
    tool("library","列出文献库论文",[]),
    tool("open_paper_note","只读预览论文原有的 NOTES.md。",["ref"],["ref"]),
    tool("open_note_link","只读解析笔记中指向库内 Markdown 或已登记论文 PDF 的链接。",["source","target"],["source","target"]),
    tool("paper_note_image","只读预览当前笔记目录中的本地插图。",["ref","source","asset"],["asset"]),
    tool("read_page","读取原版页面、选文层、批注和缓存译文",["ref","page","originalOnly"],["ref","page"]),
    tool("cached_page","读取本页已有译文及其排版信息",["ref","page"],["ref","page"]),
    tool("find_text","在整篇 PDF 中查找文字",["ref","query"],["ref","query"]),
    tool("translate_selection","将选择的原文翻译成中文并缓存",["ref","text","defer","model"],["ref","text"]),
    tool("translate_page","由本机 Agent 翻译指定页的未缓存段落",["ref","page","defer","model"],["ref","page"]),
    tool("translation_poll","读取本机 Agent 翻译进度及结果",["ticket"],["ticket"]),
    tool("save_mark","将用户选择的高亮或批注写回文献库",["ref","page","text","comment"],["ref","page","text"])
]
MODEL_TOOLS=[
    tool("translation_source","用户要求用当前模型翻译并缓存时，按页取需要翻译的段落、文档指纹和段落编号。已有 modelTranslation 可跳过。",["ref","page"],["ref","page"]),
    tool("cache_model_translation","保存用户要求的当前模型中文译文。全文按页重复到 pages；保留引文、公式和数值。两端均可显示译文。",["ref","page","document","paragraphs"],["ref","page","document","paragraphs"])
]
for spec in MODEL_TOOLS: spec.pop("_meta")
PAGE_TOOLS=[tool("page_text","按页读取本地论文正文、题名、页码和已有译文，用于核对引用。",["ref","page"],["ref","page"]),
            next(t for t in TOOLS if t["name"]=="find_text")]
for spec in PAGE_TOOLS: spec["_meta"]={"ui":{"visibility":["app","model"]}}
NOTE_TOOLS=[
    tool("note_list","浏览独立笔记和每篇论文的笔记，query 可搜索文件名与正文。",["query"]),
    tool("note_read","读取 Markdown 原文和供保存时检查的 revision。",["path"],["path"]),
    tool("note_save","按用户要求保存 Markdown 笔记；已有笔记传上次读取的 revision，新笔记传空字符串。",["path","revision","text"],["path","revision","text"])
]
NOTE_NAMES={item["name"] for item in NOTE_TOOLS}
for spec in NOTE_TOOLS: spec["_meta"]={"ui":{"visibility":["app","model"]}}
CATALOG_TOOLS=[
    tool("catalog_search","按题名、作者、编号或标签检索本地库，返回作者年份和阅读状态。",["query"]),
    tool("discover_papers","按关键词从 arXiv 发现近期论文。",["query"],["query"]),
    tool("import_paper","用户要求入库时按 arXiv 编号、DOI 或 URL 导入论文。",["identifier"],["identifier"]),
    tool("manage_paper","管理库中论文：补下载、标记已读/未读、增删标签，或按用户要求移入回收站。",["ref","action","tag"],["ref","action"])
]
CATALOG_TOOLS[-1]["inputSchema"]["properties"]["action"]["enum"]=["download","read","unread","add_tag","remove_tag","recycle"]
CATALOG_NAMES={item["name"] for item in CATALOG_TOOLS}
for spec in CATALOG_TOOLS: spec["_meta"]={"ui":{"visibility":["app","model"]}}
MODEL_TOOLS[1]["inputSchema"]["properties"]["paragraphs"]={"type":"array","items":{
    "type":"object","properties":{"key":{"type":"string"},"zh":{"type":"string"}},"required":["key","zh"],"additionalProperties":False}}
RESOURCE={"uri":URI,"name":"Agentero 文献阅读器","mimeType":"text/html;profile=mcp-app"}
WORKSPACE_RESOURCE={**RESOURCE,"uri":"ui://agentero-reader/workspace.html","name":"Agentero 文献库"}
WORKSPACE_TOOL={
    "name":"open_workspace","title":"Agentero 文献库","description":"打开文献列表和 PDF 阅读器。",
    "inputSchema":{"type":"object","properties":{},"additionalProperties":False},
    "annotations":{"readOnlyHint":True,"openWorldHint":False},
    "_meta":{"ui":{"resourceUri":WORKSPACE_RESOURCE["uri"],"visibility":["app"]},
             "openai/ui":{"entrypoints":[{"type":"global"},{"type":"thread"}]}}
}
READER_ACTIONS=[{**t,"_meta":{"ui":{"visibility":["app"]}}}
                for t in TOOLS if t["_meta"].get("ui",{}).get("visibility")==["app"]
                and t["name"] not in ("library","find_text")]
READER_ACTION_NAMES={t["name"] for t in READER_ACTIONS}


def dispatch(method,p):
    if method=="initialize":
        supported=("2024-11-05","2025-03-26","2025-06-18","2025-11-25")
        version=p.get("protocolVersion")
        return {"protocolVersion":version if version in supported else supported[-1],
                "capabilities":{"resources":{},"tools":{}},"serverInfo":{"name":"agentero-reader","version":"1.4.0"}}
    if method=="ping": return {}
    codex="--codex" in sys.argv
    if method=="tools/list":
        if codex:
            extras=[tool("get_selection","读取用户从阅读器交给 Codex 的选文及原页码；如有编号请传 session",["session"]),*PAGE_TOOLS]
            items=[{k:v for k,v in t.items() if k!="_meta"} for t in [TOOLS[0],TOOLS[1],*extras,*MODEL_TOOLS,*NOTE_TOOLS,*CATALOG_TOOLS]]
            items[0]["description"]="打开本机 Agentero 文献阅读器。用 Codex 内置浏览器打开返回的 URL。"
            return {"tools":[*items,WORKSPACE_TOOL,*READER_ACTIONS]}
        current_model=tool("current_translation_model","读取反重力窗口当前选中的后台翻译模型和档位。",[])
        return {"tools":[*TOOLS,current_model,PAGE_TOOLS[0],*MODEL_TOOLS,*NOTE_TOOLS,*CATALOG_TOOLS]}
    if method=="resources/list": return {"resources":[RESOURCE,WORKSPACE_RESOURCE] if codex else [RESOURCE]}
    if method=="resources/templates/list": return {"resourceTemplates":[]}
    if method=="prompts/list": return {"prompts":[]}
    if method=="resources/read" and p.get("uri")==URI:
        return {"contents":[{**RESOURCE,"text":READER_HTML.decode("utf-8")}]}
    if codex and method=="resources/read" and p.get("uri")==WORKSPACE_RESOURCE["uri"]:
        html=READER_HTML.decode("utf-8").replace('<body data-view="pdf">','<body data-view="pdf" data-host="codex-panel">',1)
        return {"contents":[{**WORKSPACE_RESOURCE,"text":html}]}
    if method=="tools/call":
        try:
            name=p["name"]
            args=p.get("arguments",{})
            if codex:
                if name=="get_selection":
                    with sqlite3.connect(DB) as db:
                        db.row_factory=sqlite3.Row
                        if args.get("session"):
                            row=db.execute("SELECT * FROM excerpts WHERE session=?",(args["session"],)).fetchone()
                        else: row=db.execute("SELECT * FROM excerpts ORDER BY saved DESC,rowid DESC LIMIT 1").fetchone()
                    data=dict(row) if row else {"notice":"还没有交给 Codex 的选文"}
                elif name=="open_workspace":
                    data={"view":"catalog"}
                elif name in READER_ACTION_NAMES:
                    return {"structuredContent":operate(name,args),"content":[]}
                elif name in ("page_text","find_text"):
                    data=operate(name,args)
                elif name=="open_reader":
                    data=operate(name,args)
                    data={"url":browser_url(data["ref"],data["page"]),"notice":data["notice"]}
                elif name in NOTE_NAMES | CATALOG_NAMES or name in ("library","translation_source","cache_model_translation"): data=operate(name,args)
                else: raise ValueError("未知操作")
                return {"structuredContent":data,"content":[{"type":"text","text":json.dumps(data,ensure_ascii=False)}]}
            data=operate(name,args)
            if name in NOTE_NAMES | CATALOG_NAMES or name in ("page_text","find_text","translation_source","cache_model_translation"):
                return {"structuredContent":data,"content":[{"type":"text","text":json.dumps(data,ensure_ascii=False)}]}
            return {"structuredContent":data,"content":[{"type":"text","text":"已打开 Agentero 文献阅读器。" if name=="open_reader" else "操作完成。"}]}
        except Exception as exc:
            return {"isError":True,"content":[{"type":"text","text":str(exc)[:500]}]}
    raise KeyError(method)


def respond(request):
    if "id" not in request: return
    msg={"jsonrpc":"2.0","id":request["id"]}
    try: msg["result"]=dispatch(request["method"],request.get("params",{}))
    except KeyError: msg["error"]={"code":-32601,"message":"Method or resource not found"}
    except Exception as exc: msg["error"]={"code":-32603,"message":str(exc)[:350]}
    with output_lock:
        sys.stdout.buffer.write(json.dumps(msg,ensure_ascii=False,separators=(",",":")).encode()+b"\n")
        sys.stdout.buffer.flush()


if __name__=="__main__":
    if "--standalone" in sys.argv:
        from standalone import launch
        launch(BrowserHost, CACHE, VAULT, "--open" in sys.argv)
        sys.exit()
    if "--web" in sys.argv:
        print(browser_url(),flush=True)
        threading.Event().wait()
    with ThreadPoolExecutor(max_workers=4) as pool:
        for line in sys.stdin.buffer:
            try: request=json.loads(line)
            except ValueError: continue
            pool.submit(respond,request)
