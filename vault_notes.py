"""Markdown notes shared with Agentero. Paths are relative to the current vault."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import tempfile


def note_file(vault, name, paper_dirs):
    parts = name.split("/")
    if any(not s or s in (".", "..") or s[-1] in " ." or
           re.search(r'[<>:"\\|?*\x00-\x1f]', s) or re.match(r"(?i)^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)",s) for s in parts):
        raise ValueError("笔记路径无效")
    rel = PurePosixPath(name)
    general = parts[0] == "notes" and len(parts) > 1 and rel.suffix.lower() == ".md"
    per_paper = rel.name == "NOTES.md" and str(rel.parent) in paper_dirs
    if not (general or per_paper):
        raise ValueError("只支持库内独立 Markdown 笔记和已登记论文的 NOTES.md")
    path = vault.joinpath(*parts)
    if path.resolve() != path or not path.resolve().is_relative_to(vault):
        raise ValueError("笔记路径包含重定向")
    return path


def snapshot(path):
    if not path.exists():
        return b"", ""
    data = path.read_bytes()
    return data, hashlib.sha256(data).hexdigest()


def handle(name, args, vault, db_path, papers):
    titles = {str(PurePosixPath(p["path"].replace("\\","/"))):p.get("title") or p["id"] for p in papers()}
    if name == "note_list":
        paths = []
        folder = vault / "notes"
        if folder.resolve() == folder and folder.is_dir():
            paths += [p.relative_to(vault).as_posix() for p in sorted(folder.rglob("*.md")) if p.is_file() and p.resolve() == p]
        paths += [p + "/NOTES.md" for p in titles]
        query = args.get("query","").strip().casefold()
        items = []
        for rel in paths:
            path = note_file(vault,rel,titles)
            group = "library" if rel.startswith("notes/") else "paper"
            label = path.stem if group == "library" else titles[str(PurePosixPath(rel).parent)]
            item = {"path":rel,"title":label,"group":group}
            if query and query not in (label+" "+rel).casefold():
                if not path.is_file():
                    continue
                content = path.read_text(encoding="utf-8-sig", errors="replace")
                hit = content.casefold().find(query)
                if hit < 0:
                    continue
                start = max(0, hit - 22)
                end = min(len(content), hit + len(query) + 48)
                item["snippet"] = ("…" if start else "") + " ".join(content[start:end].split()) + ("…" if end < len(content) else "")
            items.append(item)
        return {"items":items}
    path = note_file(vault,args["path"],titles)
    if name == "note_read":
        data, rev = snapshot(path)
        return {"path":args["path"],"text":data.decode("utf-8-sig"),"revision":rev}
    if name != "note_save":
        raise ValueError("未知笔记操作")
    with sqlite3.connect(db_path,timeout=12) as db:
        db.execute("BEGIN IMMEDIATE")
        old, revision = snapshot(path)
        if args["revision"] != revision:
            raise ValueError("该笔记已在其他窗口变更。你的草稿仍在编辑框，可复制后重新载入。")
        text = args["text"]
        if old.count(b"\r\n") and b"\n" not in old.replace(b"\r\n",b""):
            text=text.replace("\r\n","\n").replace("\n","\r\n")
        data = text.encode("utf-8-sig" if old.startswith(b"\xef\xbb\xbf") else "utf-8")
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
                tmp = Path(f.name)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if revision:
                if snapshot(path)[1] != revision: raise ValueError("笔记在保存期间发生变化，请重新载入")
                os.replace(tmp,path)
            else:
                os.link(tmp,path)
        finally:
            if tmp: tmp.unlink(missing_ok=True)
    return {"path":args["path"],"revision":hashlib.sha256(data).hexdigest()}
