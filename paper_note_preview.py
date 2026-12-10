"""Read-only projection of an existing registered paper's note and local figures."""
import base64
import re
from urllib.parse import unquote
import vault_notes

MAX_NOTE = 512 * 1024
MAX_IMAGE = 3 * 1024 * 1024

def _note(args, vault, papers, fields):
    if set(args) != set(fields) or not isinstance(args.get("ref"), str) or not args["ref"]:
        raise ValueError("请选择库中论文")
    row = next((p for p in papers() if p["id"] == args["ref"]), None)
    if row is None:
        raise ValueError("论文未在当前文献库登记")
    folder = row["path"].replace(chr(92), "/")
    if not folder.startswith("papers/"):
        raise ValueError("论文目录无效")
    return row, vault_notes.note_file(vault, folder + "/NOTES.md", {folder})

def bounded(path, maximum):
    with path.open("rb") as f:
        data = f.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("文件超过只读预览大小限制")
    return data

def note(args, vault, papers):
    row, path = _note(args, vault, papers, ("ref",))
    if not path.is_file():
        return {"exists":False}
    return {"exists":True, "title":row.get("title") or row["id"], "source":path.relative_to(vault).as_posix(), "noteUri":path.as_uri(), "markdown":bounded(path, MAX_NOTE).decode("utf-8-sig")}

def valid_segment(value):
    return bool(value and value not in (".","..") and value[-1] not in " ."
                and not re.search(r'[<>:"\\|?*#\x00-\x1f]',value)
                and not re.match(r'(?i)^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)',value))

def registered_dirs(rows):
    indexed={}
    for row in rows:
        parts=tuple(row["path"].replace(chr(92),"/").split("/"))
        if len(parts)>=2 and parts[0]=="papers" and all(map(valid_segment,parts)):
            indexed[parts]=row
    return indexed

def paper_owner(parts, directories):
    return next((directories[parts[:i]] for i in range(len(parts)-1,1,-1) if parts[:i] in directories),None)

def is_note(parts, directories):
    return (len(parts)>=2 and parts[-1].lower().endswith(".md")
            and (parts[0]=="notes" or paper_owner(parts,directories) is not None))

def safe_file(vault, parts):
    path=vault.joinpath(*parts)
    resolved=path.resolve()
    return path if resolved==path and resolved.is_relative_to(vault) and path.is_file() else None

def source_file(source, vault, directories):
    if not isinstance(source,str) or len(source)>2048:
        raise ValueError("笔记路径无效")
    parts=tuple(source.split("/"))
    if not all(map(valid_segment,parts)) or not is_note(parts,directories):
        raise ValueError("只能从文献库的 Markdown 笔记打开链接")
    path=safe_file(vault,parts)
    if not path:
        raise ValueError("来源笔记已移走或不可读取")
    return parts,path

def note_link(args, vault, papers, pdf_page):
    if set(args)!={"source","target"}:
        raise ValueError("笔记链接无效")
    directories=registered_dirs(papers())
    origin,_=source_file(args["source"],vault,directories)
    target=args["target"]
    if not isinstance(target,str) or not target or len(target)>2048:
        raise ValueError("笔记链接无效")
    link,separator,fragment=target.partition("#")
    link=unquote(link,errors="strict")
    match=re.fullmatch(r"page=([1-9][0-9]{0,8})",fragment,re.IGNORECASE)
    rel=link.split("/")
    if not link or any(p not in (".","..") and not valid_segment(p) for p in rel):
        raise ValueError("只允许文献库中的本地笔记和带页码的 PDF 引用")
    candidates=[]
    if rel[0] in ("papers","notes"):candidates.append(())
    candidates.append(origin[:-1])
    for base in candidates:
        parts=list(base)
        for part in rel:
            if part=="..":
                if not parts:break
                parts.pop()
            elif part!=".":
                parts.append(part)
        else:
            if not parts:continue
            bits=tuple(parts)
            if is_note(bits,directories):
                path=safe_file(vault,bits)
                if path:
                    return {"kind":"markdown","exists":True,"source":"/".join(bits),"noteUri":path.as_uri(),"title":(paper_owner(bits,directories) or {}).get("title",path.stem) if path.name=="NOTES.md" else path.stem, "markdown":bounded(path,MAX_NOTE).decode("utf-8-sig"), "fragment":unquote(fragment,errors="strict")}
            if (match or not separator) and bits[-1].lower().endswith(".pdf") and bits[:-1] in directories:
                path=safe_file(vault,bits)
                if path:
                    ref=directories[bits[:-1]]["id"]
                    page=int(match.group(1)) if match else 1
                    pdf_page(ref,path,page)
                    return {"kind":"pdf","ref":ref,"page":page}
    raise ValueError("找不到链接目标，或它不在文献库中")

def dimensions(data,ext):
    if ext==".png" and data[:8]==b"\x89PNG\r\n\x1a\n" and data[8:16]==b"\0\0\0\rIHDR" and len(data)>=33:
        return ("png", int.from_bytes(data[16:20],"big"), int.from_bytes(data[20:24],"big"))
    if ext in (".jpg",".jpeg") and data[:2]==b"\xff\xd8":
        i=2
        while i+4<=len(data) and data[i]==255:
            while i<len(data) and data[i]==255:i+=1
            if i+3>len(data):break
            marker=data[i]; i+=1
            if marker in (0xD9,0xDA):break
            size=int.from_bytes(data[i:i+2],"big")
            if size<2 or i+size>len(data):break
            if marker in (0xC0,0xC1,0xC2) and size>=8:
                return ("jpeg",int.from_bytes(data[i+5:i+7],"big"),int.from_bytes(data[i+3:i+5],"big"))
            i+=size
    if ext==".webp" and data[:4]==b"RIFF" and data[8:12]==b"WEBP" and len(data)>=30:
        kind=data[12:16]
        little=lambda part:int.from_bytes(part,"little")
        if kind==b"VP8 " and data[23:26]==b"\x9d\x01\x2a":
            return ("webp",little(data[26:28])&16383,little(data[28:30])&16383)
        if kind==b"VP8L" and data[20]==47:
            d=little(data[21:25])
            return ("webp",(d&16383)+1,((d>>14)&16383)+1)
        if kind==b"VP8X" and not data[20]&2:
            return ("webp",little(data[24:27])+1,little(data[27:30])+1)
    raise ValueError("只支持 PNG、JPEG 和静态 WebP 图片")

def image(args, vault, papers):
    if set(args)=={"source","asset"}:
        _, note_file=source_file(args["source"],vault,registered_dirs(papers()))
    else:
        _, note_file = _note(args, vault, papers, ("ref","asset"))
    value=args["asset"]
    if not note_file.is_file() or not isinstance(value,str) or len(value)>1024:
        raise ValueError("图片路径无效")
    value=unquote(value,errors="strict")
    if value.startswith("./"):value=value[2:]
    parts=value.split("/")
    if any(not s or s in (".","..") or s[-1] in " ." or re.search(r'[<>:"\\|?*#\x00-\x1f]',s) or re.match(r'(?i)^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)',s) for s in parts):
        raise ValueError("只允许当前论文目录中的相对图片路径")
    base=note_file.parent
    path=base.joinpath(*parts)
    if path.suffix.lower() not in (".png",".jpg",".jpeg",".webp") or path.resolve()!=path or not path.is_relative_to(base) or not path.is_file():
        raise ValueError("图片不存在或不是可预览的本地图")
    data=bounded(path,MAX_IMAGE)
    kind,w,h=dimensions(data,path.suffix.lower())
    if not (0<w<=8192 and 0<h<=8192 and w*h<=12_000_000):
        raise ValueError("图片尺寸超过预览限制")
    return {"mime":"image/"+kind,"data":base64.b64encode(data).decode("ascii"),"size":len(data),"width":w,"height":h}
