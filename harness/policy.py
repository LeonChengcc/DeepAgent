from hashlib import file_digest, sha256
from pathlib import Path, PurePosixPath
import json
import os
import re
import tempfile


class Policy:
    def __init__(self, root, config):
        self.root = root.resolve(strict=True)
        self.protected = tuple(config["protected"])
        self.writable = tuple(config["writable"])
        self.suffixes = set(config["source_suffixes"])
        self.rules = [(item["id"], re.compile(item["pattern"])) for item in config["rules"]]

    def can_write(self, name):
        name = name.casefold()
        return any(name.startswith(p.casefold().rstrip("/") + "/") for p in self.writable) and not any(
            name == p.casefold().rstrip("/") or name.startswith(p.casefold().rstrip("/") + "/")
            for p in self.protected
        ) and PurePosixPath(name).suffix in self.suffixes

    def path(self, name):
        parts = name.removeprefix("/").split("/")
        if any(not part or part in {".", ".."} or re.search(r'[:\\*?"<>|\x00-\x1f]', part)
               or part.rstrip(" .") != part or os.path.isreserved(part) for part in parts):
            raise ValueError(f"非法工作区路径: {name}")
        target = self.root.joinpath(*parts)
        for path in [target, *target.parents]:
            if path == self.root:
                break
            if path.is_symlink() or path.is_junction():
                raise ValueError(f"不允许链接路径: {name}")
        return target

    def violations(self, text):
        return [rule_id for rule_id, pattern in self.rules if pattern.search(text)]

    def check_write(self, file_path, content):
        target = self.path(file_path)
        name = target.relative_to(self.root).as_posix()
        if not self.can_write(name):
            raise ValueError(f"写入路径受保护或不在允许范围内: {name}")
        violations = self.violations(content)
        if violations:
            raise ValueError(f"命中代码红线: {', '.join(violations)}")
        return target

    def write(self, file_path, content):
        target = self.check_write(file_path, content)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(content.encode("utf-8"))
        try:
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
        return f"已写入 {file_path}"

    def snapshot(self):
        files = {}
        for directory, dirs, names in os.walk(self.root):
            base = Path(directory)
            for name in [*dirs, *names]:
                path = base / name
                if path.is_symlink() or path.is_junction():
                    raise ValueError(f"工作区包含链接: {path}")
            if base == self.root and ".git" in dirs:
                dirs.remove(".git")
            for name in names:
                path = base / name
                with path.open("rb") as stream:
                    files[path.relative_to(self.root).as_posix()] = file_digest(stream, "sha256").hexdigest()
        return files

    def audit(self, initial, current):
        issues = []
        for path in sorted(initial.keys() | current.keys()):
            if initial.get(path) != current.get(path) and not self.can_write(path):
                issues.append(f"受保护或未授权路径发生变化: {path}")
            if path in current and PurePosixPath(path.casefold()).suffix in self.suffixes:
                try:
                    source = self.path(path).read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    issues.append(f"{path}: 源文件必须使用 UTF-8")
                    continue
                violations = self.violations(source)
                issues.extend(f"{path}: {rule}" for rule in violations)
        return issues

    @staticmethod
    def digest(snapshot):
        return sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
