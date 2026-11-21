"""Maintain collaborator-owned Markdown records in a manuscript project.

Only local settings and explicitly selected manuscript records are written.
This helper never stages, commits, pushes, or exports manuscript content.
"""
import argparse
from contextlib import contextmanager
from datetime import date
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid


SKILL_ROOT = Path(__file__).resolve().parents[1]
RESERVED = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", value) or value in RESERVED:
        raise ValueError("Use a non-reserved collaborator ID of 1-48 lowercase letters, digits or hyphens")
    return value


def no_links(path):
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise ValueError(f"Linked paths are not supported: {part}")


def outside_skill(path):
    if path.is_relative_to(SKILL_ROOT):
        raise ValueError("Manuscript records and personal settings must stay outside the skill")
    for parent in (path, *path.parents):
        try:
            is_skill = (parent / "SKILL.md").is_file() and (parent / "scripts").is_dir()
        except OSError:
            # Some Windows application temp roots permit access to a child but
            # reject unrelated marker probes at the root. The target itself is
            # still checked by its actual read/write operation.
            continue
        if is_skill:
            raise ValueError("Refusing a path inside an installed or publishing skill tree")


def canonical(path):
    path = Path(os.path.abspath(path))
    no_links(path)
    return path.resolve()


def project_paths(manuscript):
    manuscript = canonical(manuscript)
    if not manuscript.is_file():
        raise ValueError("Provide an existing main manuscript file, not a chapter directory")
    outside_skill(manuscript)
    return manuscript, manuscript.parent


def config_path(value, project=None):
    path = canonical(value)
    outside_skill(path)
    if project is not None:
        if path.is_relative_to(project):
            raise ValueError("Personal configuration must stay outside the manuscript project")
        # A main file can be nested below the Git root. Keep settings out of that
        # entire repository, not merely out of the main file's own directory.
        for parent in (project, *project.parents):
            try:
                is_repo = (parent / ".git").exists()
            except OSError:
                continue
            if is_repo:
                if path.is_relative_to(parent):
                    raise ValueError("Personal configuration must stay outside the manuscript repository")
                break
    return path


def read_config(path):
    if not path.exists():
        return {"schema_version": 1, "enabled": True, "projects": {}}
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError("Unsupported personal settings; preserve and inspect the file")
    if not isinstance(value.get("projects", {}), dict):
        raise ValueError("Invalid project settings")
    for entry in (value, *value.get("projects", {}).values()):
        if not isinstance(entry, dict):
            raise ValueError("Invalid settings entry")
        if "enabled" in entry and not isinstance(entry["enabled"], bool):
            raise ValueError("enabled must be a Boolean")
        if "record_dir" in entry and (not isinstance(entry["record_dir"], str) or not entry["record_dir"]):
            raise ValueError("record_dir must be a nonempty path string")
        if "collaborator" in entry:
            owner = entry["collaborator"]
            if not isinstance(owner, dict):
                raise ValueError("Invalid collaborator settings")
            safe_id(owner.get("id", ""))
            if not isinstance(owner.get("name"), str) or not owner["name"].strip():
                raise ValueError("Collaborator display name is missing")
    return value


@contextmanager
def lock(target, settings_path):
    # Adjacent locks coordinate even when two installations use different
    # personal configuration files for the same manuscript record.
    lock_root = target.parent
    no_links(lock_root)
    lock_root.mkdir(parents=True, exist_ok=True)
    lock_file = lock_root / ("." + target.name + ".lock")
    try:
        descriptor = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise RuntimeError(f"Another write or a stale lock exists: {lock_file}; inspect before retrying") from exc
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"pid": os.getpid(), "target": str(target)}, ensure_ascii=False))
        yield
    finally:
        lock_file.unlink()


def atomic_write(path, data):
    no_links(path)
    if path.exists() and not (path.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)):
        raise PermissionError(f"Read-only destination: {path}")
    descriptor, temporary = tempfile.mkstemp(prefix=".writing-record-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if path.exists():
            shutil.copymode(path, temporary)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def record_directory(project, value=None):
    directory = canonical(project / (value or "writing-records"))
    if not directory.is_relative_to(project) or directory == project:
        raise ValueError("Record directory must be a child of the manuscript directory")
    if any(part.startswith(".") for part in directory.relative_to(project).parts):
        raise ValueError("Do not place shared records in hidden configuration or Git directories")
    outside_skill(directory)
    return directory


def context(args):
    manuscript, project = project_paths(args.manuscript)
    settings = config_path(args.config, project)
    config = read_config(settings)
    local = config.get("projects", {}).get(str(project), {})
    enabled = local.get("enabled", config.get("enabled", True))
    if args.recording is not None:
        enabled = args.recording == "on"
    owner = local.get("collaborator", config.get("collaborator"))
    directory = record_directory(project, local.get("record_dir"))
    return {"manuscript": manuscript, "project": project, "settings": settings,
            "enabled": enabled, "owner": owner,
            "path": directory / (safe_id(owner["id"]) + ".md") if owner else None}


def read_header(content):
    lines = content.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("Record metadata is missing; preserve existing content and inspect it")
    end = lines.index("---", 1)
    header = {}
    for line in lines[1:end]:
        key, separator, raw = line.partition(":")
        if not separator or key in header:
            raise ValueError("Invalid or duplicate record metadata")
        raw = raw.strip()
        header[key] = json.loads(raw)
    required = {"record_format", "collaborator_id", "collaborator_name", "manuscript", "created"}
    if not required.issubset(header) or header["record_format"] != 1:
        raise ValueError("Unsupported or incomplete record metadata")
    for key in required - {"record_format"}:
        if not isinstance(header[key], str) or not header[key].strip():
            raise ValueError(f"Invalid record metadata: {key}")
    safe_id(header["collaborator_id"])
    date.fromisoformat(header["created"])
    if Path(header["manuscript"]).is_absolute() or PureWindowsPath(header["manuscript"]).drive:
        raise ValueError("The manuscript metadata must use a relative path")
    if re.search(r"^(?:<<<<<<< |>>>>>>> )", content, re.MULTILINE):
        raise ValueError("Existing merge conflict markers require resolution; no record was overwritten")
    return header


def owned_record(path, owner):
    no_links(path)
    data = path.read_bytes()
    header = read_header(data.decode("utf-8-sig"))
    if header["collaborator_id"] != owner["id"]:
        raise ValueError("Record belongs to another collaborator; no content was overwritten")
    return data, header


def tracking(path, project):
    try:
        probe = subprocess.run(["git", "-C", str(project), "rev-parse", "--show-toplevel"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
        if probe.returncode:
            return "unavailable-or-not-a-repository"
        result = subprocess.run(["git", "-C", str(project), "check-ignore", "--no-index", "--quiet", "--", str(path)],
                                capture_output=True)
        return {0: "ignored", 1: "trackable"}.get(result.returncode, "unknown")
    except OSError:
        return "git-unavailable"


def report(ctx):
    result = {"enabled": ctx["enabled"], "identity_required": ctx["enabled"] and not ctx["owner"],
              "path": str(ctx["path"]) if ctx["path"] else None}
    if ctx["enabled"] and ctx["path"]:
        path = ctx["path"]
        if path.exists():
            data, _ = owned_record(path, ctx["owner"])
            result["sha256"] = digest(data)
        result["git_tracking"] = tracking(path, ctx["project"])
        result["suggested_issue_id"] = f"W-{date.today():%Y%m%d}-{uuid.uuid4().hex[:8]}"
    return result


def configure(args):
    project = project_paths(args.manuscript)[1] if args.manuscript else None
    if args.scope == "project" and project is None:
        raise ValueError("Project settings require --manuscript")
    if args.scope == "user" and args.record_dir:
        raise ValueError("A record directory is a project setting")
    if args.enabled is None and args.collaborator_id is None and args.record_dir is None:
        raise ValueError("Specify an enabled setting, a confirmed collaborator ID, or a record directory")
    if args.name and not args.collaborator_id:
        raise ValueError("--name requires the confirmed --collaborator-id")
    settings = config_path(args.config, project)
    with lock(settings, settings):
        config = read_config(settings)
        entry = config if args.scope == "user" else config.setdefault("projects", {}).setdefault(str(project), {})
        if args.enabled is not None:
            entry["enabled"] = args.enabled == "on"
        if args.collaborator_id is not None:
            owner_id = safe_id(args.collaborator_id)
            display = args.name or owner_id
            if not display.strip() or any(c in display for c in "\r\n\x00"):
                raise ValueError("Use a nonempty single-line display name")
            entry["collaborator"] = {"id": owner_id, "name": display}
        if args.record_dir:
            entry["record_dir"] = record_directory(project, args.record_dir).relative_to(project).as_posix()
        atomic_write(settings, (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return {"configured": args.scope, "config": str(settings)}


def initial_text(ctx):
    header = {"record_format": 1, "collaborator_id": ctx["owner"]["id"],
              "collaborator_name": ctx["owner"]["name"],
              "manuscript": Path(os.path.relpath(ctx["manuscript"], ctx["path"].parent)).as_posix(),
              "created": date.today().isoformat()}
    lines = ["---", *(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in header.items()), "---", "",
             "# 写作问题与修改方案", "",
             "本文件记录本协作者发现的具体写作问题及处理方案。建议、实际修改和作者确认分别记录；历史条目不自动代表当前稿件状态。", ""]
    return "\n".join(lines).encode("utf-8")


def execute(args):
    if args.command == "configure":
        return configure(args)
    ctx = context(args)
    if args.command == "status" or not ctx["enabled"]:
        return report(ctx)
    if not ctx["owner"]:
        raise ValueError("Confirm a stable collaborator ID once, then run configure; no record was created")
    path = ctx["path"]
    with lock(path, ctx["settings"]):
        if args.command == "init":
            if path.exists():
                owned_record(path, ctx["owner"])
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                # Exclusive creation also protects two machines sharing a directory.
                with path.open("xb") as handle:
                    handle.write(initial_text(ctx))
        else:
            original, header = owned_record(path, ctx["owner"])
            if digest(original) != args.expected_sha256:
                raise RuntimeError("Record changed since reading; reread and reconcile. Draft input was retained")
            incoming = canonical(args.input_file)
            if incoming == path:
                raise ValueError("Use a separate draft file; do not overwrite the record before save")
            replacement = incoming.read_bytes()
            candidate = read_header(replacement.decode("utf-8-sig"))
            if any(candidate[k] != header[k] for k in ("record_format", "collaborator_id", "created")):
                raise ValueError("Cannot change record ownership, format or creation date during save")
            no_links(path)
            if path.read_bytes() != original:
                raise RuntimeError("Record changed during save; draft input was retained")
            if replacement != original:
                atomic_write(path, replacement)
    return report(ctx)


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    default_config = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "skill-maintenance" / "stat-journal-writing-records.json"
    for command in ("status", "configure", "init", "save"):
        sub = commands.add_parser(command)
        sub.add_argument("--config", type=Path, default=default_config)
        sub.add_argument("--manuscript", type=Path, required=command != "configure")
        if command == "configure":
            sub.add_argument("--scope", choices=("user", "project"), required=True)
            sub.add_argument("--enabled", choices=("on", "off"))
            sub.add_argument("--collaborator-id")
            sub.add_argument("--name")
            sub.add_argument("--record-dir", type=Path)
        else:
            sub.add_argument("--recording", choices=("on", "off"), help="Override this call only; do not persist")
        if command == "save":
            sub.add_argument("--input-file", type=Path, required=True)
            sub.add_argument("--expected-sha256", required=True)
    return result


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        value = execute(parser().parse_args())
    except (ValueError, OSError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        raise SystemExit(1)
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
