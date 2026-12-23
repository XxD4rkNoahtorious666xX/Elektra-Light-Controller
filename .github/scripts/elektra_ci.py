"""Elektra CI: plan, automatiske versjoner og publisering. Python 3.12+."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

REPO = "XxD4rkNoahtorious666xX/ElektraLauncher"
IDS = {"elc", "eks", "simulator"}
VERSION_RE = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
MAX_SIZE = 4 * 1024**3
ENDPOINT = f"repos/{REPO}/contents/programs.json"


class ApiError(RuntimeError):
    pass


def gh(*args, body=None):
    if not os.environ.get("GH_TOKEN"):
        raise RuntimeError("Mangler repository secret ELEKTRA_PUBLISH_TOKEN.")
    result = subprocess.run(["gh", *args], input=json.dumps(body) if body is not None else None,
                            text=True, encoding="utf-8", capture_output=True, check=False)
    if result.returncode:
        raise ApiError(result.stderr.strip() or "GitHub CLI feilet.")
    return result.stdout.strip()


def api(endpoint, method="GET", body=None):
    args = ["api", "--hostname", "github.com", "--method", method, endpoint]
    if body is not None:
        args += ["--input", "-"]
    output = gh(*args, body=body)
    return json.loads(output) if output else None


def git(*args):
    return subprocess.check_output(["git", *args], text=True, encoding="utf-8",
                                   stderr=subprocess.DEVNULL).strip()


def read_catalog():
    data = api(ENDPOINT + "?ref=main")
    raw = json.loads(base64.b64decode(data["content"], validate=False).decode("utf-8-sig"))
    if raw.get("schema") != 1 or not isinstance(raw.get("programs"), list):
        raise ValueError("Ugyldig katalogformat.")
    ids = [p["id"] for p in raw["programs"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplikate program-ID-er i katalogen.")
    return raw, data["sha"]


def entry(raw, ident):
    found = [p for p in raw["programs"] if p["id"] == ident]
    if len(found) != 1:
        raise ValueError(f"Programmet {ident} må finnes én gang i programs.json.")
    p = found[0]
    if type(p.get("enabled")) is not bool:
        raise ValueError("enabled må være true eller false.")
    version_tuple(p["version"])
    return p


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(VERSION_RE, value):
        raise ValueError(f"Versjon må være X.Y.Z: {value!r}")
    v = tuple(map(int, value.split(".")))
    if any(x > 65535 for x in v):
        raise ValueError("Versjonen overskrider Windows-grensen 65535.")
    return v


def bump(version, messages, enabled=True):
    v = list(version_tuple(version))
    if not enabled:
        return version
    major = bool(re.search(r"(?im)^major(?:\([^\n]*\))?:|^breaking[ -]change:|^[\w-]+(?:\([^\n]*\))?!:", messages))
    minor = bool(re.search(r"(?im)^feat(?:\([^\n]*\))?:", messages))
    idx = 0 if major else 1 if minor else 2
    v[idx] += 1
    v[idx + 1:] = [0] * (2 - idx)
    result = ".".join(map(str, v))
    version_tuple(result)
    return result


def is_ancestor(a, b):
    if not re.fullmatch(r"[0-9a-f]{40}", a or ""):
        return False
    return subprocess.run(["git", "merge-base", "--is-ancestor", a, b],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def check_catalog_integrity(raw, except_id=None):
    for p in raw["programs"]:
        if p["id"] == except_id:
            continue
        if type(p.get("enabled")) is not bool:
            raise ValueError("Ugyldig enabled i katalogen.")
        if p["enabled"]:
            if not re.fullmatch(r"[a-fA-F0-9]{64}", p.get("sha256", "")):
                raise ValueError(f"Mangler gyldig SHA-256 for {p['id']}.")
            if type(p.get("size")) is not int or not 0 < p["size"] <= MAX_SIZE:
                raise ValueError(f"Ugyldig størrelse for {p['id']}.")


def stamp(p):
    # Fingeravtrykk av HELE programoppføringen, så manuelle endringer ikke overskrives.
    return hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


def plan(ident, output):
    if ident not in IDS:
        raise ValueError("Ukjent program-ID.")
    source = os.environ["GITHUB_REPOSITORY"]
    commit = os.environ["GITHUB_SHA"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Ugyldig commit-SHA.")
    raw, _ = read_catalog()
    p = entry(raw, ident)
    check_catalog_integrity(raw, except_id=ident)
    last = p.get("source_commit", "") if p.get("source_repository") == source else ""
    skip = bool(last and is_ancestor(commit, last))
    if last and not skip and not is_ancestor(last, commit):
        raise RuntimeError("Historikken avviker fra forrige publiserte commit. Sjekk main.")
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    before = event.get("before", "")
    base = last or before
    messages = git("log", "--format=%B", f"{base}..{commit}") if is_ancestor(base, commit) else git("show", "-s", "--format=%B", commit)
    # Eksisterende kataloger kan ha en eldre AppVersion enn release-taggen.
    current = p["version"]
    pattern = re.fullmatch(re.escape(ident) + r"-v(" + VERSION_RE + r")", p.get("tag", ""))
    if p["enabled"] and pattern and version_tuple(pattern.group(1)) > version_tuple(current):
        current = pattern.group(1)
    version = bump(current, messages, p["enabled"])
    data = dict(id=ident, version=version, tag=f"{ident}-v{version}",
                source_repository=source, source_commit=commit,
                base=stamp(p), app_id=p["app_id"], name=p["name"], skip=skip)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        f.write(f"skip={'true' if skip else 'false'}\nversion={version}\n")
    print("Allerede publisert, hopper over." if skip else f"Plan: {ident} {current} -> {version}")


def replace_setup(text, key, value, *, required=False):
    # Kun [Setup], aldri [Files] / andre seksjoner.
    match = re.search(r"(?ims)^\s*\[Setup\][^\S\r\n]*\r?\n(.*?)(?=^\s*\[|\Z)", text)
    if not match:
        raise ValueError("Finner ikke [Setup] i installer.iss.")
    block = match.group(1)
    rx = rf"(?im)^([ \t]*{re.escape(key)}[ \t]*=)[^\r\n]*"
    hits = list(re.finditer(rx, block))
    if len(hits) > 1:
        raise ValueError(f"Flere {key} i [Setup].")
    if hits:
        block = re.sub(rx, lambda m: m.group(1) + value, block)
    elif required:
        raise ValueError(f"Mangler {key} i [Setup].")
    else:
        block = f"{key}={value}\n" + block
    return text[:match.start(1)] + block + text[match.end(1):]


def prepare(data, iss, version_file):
    version = data["version"]
    parts = version_tuple(version)
    win = version + ".0"
    # Utføres kun i runnerens midlertidige checkout.
    text = iss.read_text(encoding="utf-8-sig")
    appid = re.search(r"(?im)^\s*AppId\s*=\s*(.*?)\s*$", text)
    if not appid:
        raise ValueError("Mangler AppId i installer.iss.")
    # Godta literal og enkel #define. Avvis ukjent makro i stedet for å endre AppId.
    actual = appid.group(1)
    macro = re.fullmatch(r"\{#(\w+)\}", actual)
    if macro:
        found = re.search(r'(?im)^\s*#define\s+' + re.escape(macro.group(1)) + r'\s+"([^"]+)"', text)
        actual = found.group(1) if found else actual
    # Inno Setup bruker {{ for en bokstavelig venstre klamme.
    if actual.replace("{{", "{").casefold() != data["app_id"].casefold():
        raise ValueError(f"AppId i installer.iss ({actual}) stemmer ikke med katalogen ({data['app_id']}).")
    text = re.sub(r'(?im)^(\s*#define\s+MyAppVersion\s+)"[^"]*"',
                  lambda m: m.group(1) + '"' + version + '"', text)
    text = replace_setup(text, "AppVersion", version, required=True)
    text = replace_setup(text, "VersionInfoVersion", win)
    text = replace_setup(text, "VersionInfoProductVersion", win)
    iss.write_text(text, encoding="utf-8-sig")
    if version_file.is_file():
        text = version_file.read_text(encoding="utf-8-sig")
        for field in ("filevers", "prodvers"):
            text, n = re.subn(rf"\b({field}\s*=\s*)\([^)]*\)",
                              lambda m: m.group(1) + str((*parts, 0)), text)
            if n != 1:
                raise ValueError(f"Uventet format for {field} i {version_file}.")
        for field in ("FileVersion", "ProductVersion"):
            text = re.sub(rf"""(['"]{field}['"]\s*,\s*)(['"])[^'"]*\2""",
                          lambda m: m.group(1) + m.group(2) + version + m.group(2), text)
        version_file.write_text(text, encoding="utf-8")
    Path("VERSION").write_text(version + "\n", encoding="utf-8")
    print(f"Forberedt installer.iss og VERSION: {version}")


def measure(path):
    size = path.stat().st_size
    if not 0 < size <= MAX_SIZE:
        raise ValueError("Ugyldig filstørrelse.")
    with path.open("rb") as f:
        if f.read(2) != b"MZ":
            raise ValueError("Installeren er ikke en Windows EXE.")
        f.seek(0)
        return hashlib.file_digest(f, "sha256").hexdigest(), size


def find_release(tag):
    result = gh("api", "--hostname", "github.com", "--paginate",
                f"repos/{REPO}/releases?per_page=100",
                "--jq", f".[] | select(.tag_name == {json.dumps(tag)})")
    return json.loads(result) if result else None


def marker(data, digest, size):
    return f"Elektra CI: {data['source_repository']}@{data['source_commit']}\nSHA-256: {digest}\nBytes: {size}"


def release_asset(data, path):
    tag = data["tag"]
    sha, size = measure(path)
    expected = marker(data, sha, size)
    release = find_release(tag)
    release = find_release(tag)

    if not release:
        result = gh(
            "api",
            "--hostname", "github.com",
            "--method", "POST",
            f"repos/{REPO}/releases",
            "-f", f"tag_name={tag}",
            "-f", "target_commitish=main",
            "-f", f"name={data['name']} {data['version']}",
            "-f", f"body={expected}",
            "-F", "draft=true"
        )

        release = json.loads(result)

        if not release.get("id"):
            raise RuntimeError(
                f"Kunne ikke opprette release: {tag}"
            )

        print(f"Opprettet release: {tag}, ID: {release['id']}")
    body = (release.get("body") or "").strip()
    prefix = f"Elektra CI: {data['source_repository']}@{data['source_commit']}\n"
    if not body.startswith(prefix):
        raise RuntimeError(f"Taggen {tag} brukes allerede av en annen release. Ingen filer overskrives.")
    m = re.fullmatch(re.escape(prefix) + r"SHA-256: ([a-f0-9]{64})\nBytes: ([0-9]+)", body)
    if not m:
        raise RuntimeError("Kunne ikke validere metadata for eksisterende release.")
    recorded = (m.group(1), int(m.group(2)))
    assets = [a for a in release.get("assets", []) if a["name"] == path.name]
    if not assets:
        if not release["draft"] or recorded != (sha, size):
            raise RuntimeError("Eksisterende release mangler korrekt fil. Sjekk draft før nytt forsøk.")
        gh("release", "upload", tag, str(path), "--repo", "github.com/" + REPO)
    # Les asset-ID fra draften og last ned den AKTUELLE GitHub-filen.
    release = json.loads(
        gh(
            "api",
            "--hostname", "github.com",
            f"repos/{REPO}/releases/{release['id']}"
        )
    )
    assets = [a for a in release.get("assets", []) if a["name"] == path.name]
    if len(assets) != 1 or assets[0].get("state") != "uploaded":
        raise RuntimeError("Installer mangler eller er ikke ferdig opplastet.")
    asset_id = assets[0]["id"]
    with tempfile.TemporaryDirectory() as d:
        downloaded = Path(d) / path.name
        with downloaded.open("wb") as f:
            result = subprocess.run(["gh", "api", "--hostname", "github.com",
                                     f"repos/{REPO}/releases/assets/{asset_id}",
                                     "-H", "Accept: application/octet-stream"],
                                    stdout=f, stderr=subprocess.PIPE, check=False)
        if result.returncode:
            raise RuntimeError("Kunne ikke laste ned GitHub-filen for verifisering.")
        if measure(downloaded) != recorded:
            raise RuntimeError("GitHub-filen stemmer ikke med verifisert SHA-256/størrelse.")
    if release["draft"]:
        gh("release", "edit", tag, "--repo", "github.com/" + REPO, "--draft=false", "--latest=false")
    return recorded


def merge_catalog(data, sha, size, asset):
    for attempt in range(8):
        raw, file_sha = read_catalog()
        p = entry(raw, data["id"])
        if p.get("source_commit") == data["source_commit"] and p.get("source_repository") == data["source_repository"]:
            if (p["tag"], p["sha256"], p["size"], p["asset"]) != (data["tag"], sha, size, asset):
                raise RuntimeError("Katalogen har avvikende metadata for denne commit.")
            return
        if stamp(p) != data["base"]:
            raise RuntimeError("Programoppføringen er endret siden byggingen. Ingen katalogendring.")
        p.update(version=data["version"], tag=data["tag"], asset=asset, sha256=sha,
                 size=size, enabled=True, source_repository=data["source_repository"],
                 source_commit=data["source_commit"])
        check_catalog_integrity(raw)
        content = base64.b64encode((json.dumps(raw, ensure_ascii=False, indent=2) + "\n").encode()).decode()
        try:
            api(ENDPOINT, "PUT", {"branch": "main", "sha": file_sha,
                                  "message": f"Publish {data['id']} {data['version']}", "content": content})
            return
        except ApiError as exc:
            # En annen app kan ha publisert samtidig. Les ny katalog og bevar endringen.
            if not re.search(r"HTTP (409|422)", str(exc)) or attempt == 7:
                raise
            time.sleep(min(2 ** attempt, 20))


def publish(data, asset):
    if data["skip"]:
        return
    if data["source_repository"] != os.environ["GITHUB_REPOSITORY"] or data["source_commit"] != os.environ["GITHUB_SHA"]:
        raise RuntimeError("Planen tilhører en annen commit.")
    if data["id"] not in IDS or data["tag"] != f"{data['id']}-v{data['version']}" or asset.name != f"{data['id']}_Setup.exe":
        raise ValueError("Ugyldig release-plan eller filnavn.")
    version_tuple(data["version"])
    raw, _ = read_catalog()
    p = entry(raw, data["id"])
    if p.get("source_commit") == data["source_commit"] and p.get("source_repository") == data["source_repository"]:
        print("Allerede publisert.")
        return
    if stamp(p) != data["base"]:
        raise RuntimeError("Katalogen er endret for dette programmet. Start et nytt workflow.")
    check_catalog_integrity(raw, except_id=data["id"])
    sha, size = release_asset(data, asset)
    merge_catalog(data, sha, size, asset.name)
    print(f"Publisert: {data['tag']} ({size} byte, SHA-256 {sha})")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--id", required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--iss", type=Path, default=Path("installer.iss"))
    p.add_argument("--version-file", type=Path, default=Path("version.txt"))
    p = sub.add_parser("publish")
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--asset", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "plan":
        plan(args.id, args.out)
    else:
        data = json.loads(args.plan.read_text(encoding="utf-8"))
        if args.command == "prepare":
            prepare(data, args.iss, args.version_file)
        else:
            publish(data, args.asset)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FEIL: {exc}", file=sys.stderr)
        sys.exit(1)
