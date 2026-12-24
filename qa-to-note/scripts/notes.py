"""Local Markdown note transactions. Python 3.9+, macOS/Linux."""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import tempfile
import fcntl
from contextlib import contextmanager


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest() if text is not None else "new"


def target(name):
    p = Path(name)
    check(not p.is_absolute() and ".." not in p.parts and p.suffix.lower() == ".md",
          "请使用当前工作区内的相对 .md 路径")
    check(not any(x.is_symlink() for x in [p, *p.parents]), "不支持软链接路径")
    p.resolve().relative_to(Path.cwd())
    check(not p.exists() or (p.is_file() and p.stat().st_nlink == 1), "需要独立的普通文件")
    return p


def read(p):
    return p.read_bytes().decode() if p.exists() else None


MAX_DEPTH = 5


def scan(text):
    """Recognize existing H6 boundaries too, even though writes stop at H5."""
    parents, entries, fence, pos = [], [], None, 0
    for line in text.splitlines(True):
        start, pos = pos, pos + len(line)
        stripped = line.rstrip("\r\n")
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{%d,}" % len(fence) + r"[ \t]*", stripped):
                fence = None
            continue
        opening = re.match(r" {0,3}(`{3,}|~{3,})", stripped)
        if opening:
            fence = opening[1]
            continue
        h = re.match(r" {0,3}(#{1,6})[ \t]+(.+)", stripped.lstrip("\ufeff"))
        if h:
            depth = len(h[1])
            while parents and parents[-1][0] >= depth:
                parents.pop()
            parents.append((depth, re.sub(r"\s+#+\s*$", "", h[2]).strip()))
            entries.append((tuple(x[1] for x in parents), depth, start, pos))
    check(not fence, "存在未闭合的代码块")
    return entries


BLOCK = re.compile(r"(?m)^<!-- qtn:([a-f0-9]{64}) -->\r?\n(.*?)^<!-- /qtn -->", re.S)


def validate_path(names):
    check(isinstance(names, list) and 1 <= len(names) <= MAX_DEPTH, "最多 H5")
    check(all(isinstance(n, str) and n.strip() and n == n.strip() and
              not re.search(r"[\r\n]|\s+#*$|<!--", n) for n in names), "标题无效")


def group_marker(name):
    return f"<!-- qtn-group:{digest(name)} -->"


def detach(text, source, destination):
    """Move only a standalone, intact managed leaf. Never overwrite a destination."""
    validate_path(source)
    entries = scan(text)
    src, dst = tuple(source), tuple(destination)
    matches = [i for i, e in enumerate(entries) if e[0] == src]
    check(len(matches) == 1, "来源条目缺失或重名")
    check(not any(e[0] == dst for e in entries), "目标已存在，请先核对")
    i = matches[0]
    _, depth, start, body_start = entries[i]
    check(depth <= MAX_DEPTH, "最多 H5，保留已有 H6，不自动迁移")
    following = entries[i+1:]
    check(not following or following[0][1] <= depth, "含子标题的条目不能自动移动")
    end = following[0][2] if following else len(text)
    section = text[body_start:end].strip()
    match = BLOCK.fullmatch(section)
    check(match and section.count("<!-- qtn:") == 1 and digest(match[2]) == match[1],
          "仅能移动正文完整且无手写内容的自动条目")
    # Prune only parents we created that would otherwise become empty.
    for parent, level, offset, content in reversed(entries[:i]):
        if level >= depth:
            break
        if following and following[0][1] > level:
            break
        if dst[:len(parent)] == parent or text[content:start].strip() != group_marker(parent[-1]):
            break
        start, depth = offset, level
    return text[:start] + text[end:], match[2]


def update(text, item):
    names = item["path"]
    validate_path(names)
    if "from" in item:
        check("rename" not in item, "移动时请在目标路径中指定新标题")
        text, previous = detach(text, item["from"], names)
        item = {"body": previous, **item}
    body = item["body"].strip().replace("\r\n", "\n")
    check(body and "<!--" not in body and not scan(body), "正文应非空且不含子标题或 HTML 注释")
    nl = "\r\n" if "\r\n" in text else "\n"
    body = body.replace("\n", nl) + nl
    block = f"<!-- qtn:{digest(body)} -->{nl}{body}<!-- /qtn -->"
    entries = scan(text)
    if "rename" in item:
        new_name = item["rename"]
        check(isinstance(new_name, str) and new_name.strip() == new_name and new_name
              and not re.search(r"[\r\n]|\s+#*$|<!--", new_name), "新标题无效")
        matches = [e for e in entries if e[0] == tuple(names)]
        check(len(matches)==1 and not any(e[0]==tuple(names[:-1]+[new_name]) for e in entries),
              "原条目缺失或目标重名")
        e = matches[0]
        check(e[1] <= MAX_DEPTH, "最多 H5，保留已有 H6，不自动改名")
        end = next((other[2] for other in entries if other[2] > e[2]), len(text))
        check(BLOCK.fullmatch(text[e[3]:end].strip()) and
              (end == len(text) or next(x[1] for x in entries if x[2] == end) <= e[1]),
              "只允许重命名独立维护的叶条目")
        text = text[:e[2]] + "#"*e[1] + " " + new_name + nl + text[e[3]:]
        names = names[:-1]+[new_name]
        entries = scan(text)
    depth, insert, headings = 0, len(text), []
    for i, name in enumerate(names):
        found = [j for j, e in enumerate(entries) if e[0] == tuple(names[:i+1])]
        check(len(found) <= 1, "同一路径存在多个标题，请先选择具体位置")
        if not found:
            for index, part in enumerate(names[i:], i):
                depth += 1
                check(depth <= MAX_DEPTH, "最多 H5，请将更细的内容写入正文")
                headings.append("#" * depth + " " + part)
                if index < len(names)-1:
                    headings[-1] += nl + group_marker(part)
            break
        j = found[0]
        _, depth, _, start = entries[j]
        check(depth <= MAX_DEPTH, "最多 H5，保留已有 H6，不自动写入")
        following = entries[j+1:]
        insert = next((e[2] for e in following if e[1] <= depth), len(text))
        if i == len(names)-1:
            insert = following[0][2] if following else len(text)
            section = text[start:insert]
            matches = list(BLOCK.finditer(section))
            check(section.count("<!-- qtn:") == section.count("<!-- /qtn") == len(matches)
                  and len(matches) <= 1, "维护区域不完整或有多处，已停止")
            if matches:
                match = matches[0]
                check(digest(match[2]) == match[1], "条目已被手动修改，请先核对差异")
                return text[:start+match.start()] + block + text[start+match.end():]
    before, after = text[:insert], text[insert:]
    gap = "" if not before or before.endswith(nl*2) else nl if before.endswith(nl) else nl*2
    return before + gap + (nl*2).join(headings+[block]) + (nl*2 if after else nl) + after


@contextmanager
def locked(p):
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def commit(p, before, after):
    check(before is None or p.stat().st_mode & 0o222, "目标只读")
    stage = None
    try:
        if after is not None:
            with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
                stage = Path(f.name)
                f.write(after.encode())
                f.flush()
                os.fsync(f.fileno())
            if before is not None:
                stage.chmod(stat.S_IMODE(p.stat().st_mode))
        check(read(target(str(p))) == before, "文件已变化，请重新读取")
        if after is None:
            p.unlink()
        elif before is None:
            os.link(stage, p)
        else:
            os.replace(stage, p)
        check(read(p) == after, "写入后校验失败，请检查文件")
    finally:
        if stage:
            stage.unlink(missing_ok=True)


def receipt(token):
    check(re.fullmatch("[0-9a-f]{32}", token), "撤销凭据无效")
    return Path(tempfile.gettempdir()) / ("qtn-" + token + ".json")


def save(p, old, new):
    # Store only changed lines and their inverse offsets, outside the project.
    a, b = new.splitlines(True), (old or "").splitlines(True)
    ops = [[i,j,b[u:v]] for kind,i,j,u,v in difflib.SequenceMatcher(
        None,a,b,autojunk=False).get_opcodes() if kind != "equal"]
    token = secrets.token_hex(16)
    with open(receipt(token), "x", encoding="utf8", opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
        json.dump(dict(file=str(p.resolve()), before=digest(old), after=digest(new), ops=ops), f)
    try:
        commit(p, old, new)
    except Exception:
        receipt(token).unlink(missing_ok=True)
        raise
    return token


def execute(action, file, data):
    p = target(file)
    old = read(p)
    version = digest(old)
    if action == "read":
        return dict(version=version, text=old or "")
    if action == "undo":
        r = receipt(data["undo"])
        record = json.loads(r.read_text())
        check(record["file"] == str(p.resolve()) and record["after"] == version,
              "目标不匹配或文件已变动，无法自动撤销")
        lines = old.splitlines(True)
        for i,j,previous in reversed(record["ops"]):
            lines[i:j] = previous
        new = None if record["before"] == "new" else "".join(lines)
        check(digest(new) == record["before"], "逆向补丁校验失败")
        with locked(p):
            commit(p, old, new)
        r.unlink()
        return dict(status="undone", version=digest(new))
    check(action in ("apply","preview") and data["version"] == version, "版本冲突，请重新读取")
    text, seen = old or "", set()
    layout = data.get("layout", "auto")
    check(layout in ("auto", "custom"), "未知标题布局")
    for item in data["items"]:
        check(layout == "custom" or 2 <= len(item["path"]) <= MAX_DEPTH,
              "自动分层需要 2 到 5 级标题，最多 H5")
        text = update(text, item)
        path = tuple(item["path"])
        check(path not in seen, "同轮同一条目请合并后再提交")
        seen.add(path)
    check(seen, "空变更")
    if text == (old or ""):
        return dict(status="unchanged", version=version)
    if action == "preview":
        return dict(status="preview", text=text)
    with locked(p):
        token = save(p, old, text)
    return dict(status="saved", version=digest(text), undo=token)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["read","preview","apply","undo"])
    parser.add_argument("file")
    args = parser.parse_args()
    try:
        result = execute(args.action, args.file, {} if args.action=="read" else json.load(sys.stdin))
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(json.dumps({"error":str(error)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
