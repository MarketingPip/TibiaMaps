#!/usr/bin/env python3
"""Deploy redesigned site + per-floor previews to main docs/ and gh-pages.
Plumbing only: builds trees from site/docs and repo-push/tools, commits on top
of current remote heads, pushes with the deploy key. No checkout needed."""
import os, subprocess, sys
from pathlib import Path

TM = Path.home() / "workspace/tibiamaps"
REPO = TM / "repo-push"
ENV = dict(os.environ,
           GIT_SSH_COMMAND="ssh -i ~/.ssh/tibiamaps_deploy -o IdentitiesOnly=yes",
           GIT_AUTHOR_NAME="MarketingPip",
           GIT_AUTHOR_EMAIL="86180097+MarketingPip@users.noreply.github.com",
           GIT_COMMITTER_NAME="MarketingPip",
           GIT_COMMITTER_EMAIL="86180097+MarketingPip@users.noreply.github.com")

def git(*args, inp=None):
    r = subprocess.run(["git", "-C", str(REPO), *args], input=inp,
                       capture_output=True, text=True, env=ENV)
    if r.returncode != 0:
        sys.exit(f"git {' '.join(args)} failed:\n{r.stderr}")
    return r.stdout.strip()

def hash_files(paths):
    """Batch hash-object -w for a list of Paths -> list of shas."""
    inp = "\n".join(str(p) for p in paths) + "\n"
    out = git("hash-object", "-w", "--stdin-paths", inp=inp)
    return out.splitlines()

def build_tree(dirpath: Path) -> str:
    entries = []  # (mode, type, sha, name)
    files, dirs = [], []
    for child in sorted(dirpath.iterdir()):
        if child.is_dir():
            dirs.append(child)
        elif child.is_file():
            files.append(child)
    if files:
        for f, sha in zip(files, hash_files(files)):
            mode = "100755" if os.access(f, os.X_OK) else "100644"
            entries.append((mode, "blob", sha, f.name))
    for d in dirs:
        entries.append(("040000", "tree", build_tree(d), d.name))
    entries.sort(key=lambda e: e[3] + ("/" if e[1] == "tree" else ""))
    inp = "".join(f"{m} {t} {s}\t{n}\n" for m, t, s, n in entries)
    return git("mktree", "--missing", inp=inp)

def ls_tree(ref):
    out = git("ls-tree", ref)
    entries = []
    for line in out.splitlines():
        meta, name = line.split("\t")
        mode, typ, sha = meta.split()
        entries.append((mode, typ, sha, name))
    return entries

def mktree(entries):
    entries = sorted(entries, key=lambda e: e[3] + ("/" if e[1] == "tree" else ""))
    inp = "".join(f"{m} {t} {s}\t{n}\n" for m, t, s, n in entries)
    return git("mktree", "--missing", inp=inp)

def commit(tree, parent, msg):
    return git("commit-tree", tree, "-p", parent, "-m", msg)

# current remote heads (must match what we verified; abort if moved)
heads = {}
for line in git("ls-remote", "origin", "main", "gh-pages").splitlines():
    sha, ref = line.split()
    heads[ref.rsplit("/", 1)[-1]] = sha
print("remote heads:", heads)
assert heads["main"] == "6585d699e3fbfdb4ca251efd60a4d6644f473321", heads
assert heads["gh-pages"] == "2ee75663594373cca228ab67b20c4750c7eac23c", heads
git("fetch", "-q", "origin", "main", "gh-pages")

docs_tree = build_tree(TM / "site/docs")
print("docs tree:", docs_tree)
tools_tree = build_tree(REPO / "tools")
print("tools tree:", tools_tree)

root_entries = [(m, t, s, n) for m, t, s, n in ls_tree(heads["main"])
                if n not in ("docs", "tools")]
root_entries.append(("040000", "tree", docs_tree, "docs"))
root_entries.append(("040000", "tree", tools_tree, "tools"))
main_tree = mktree(root_entries)
main_commit = commit(main_tree, heads["main"],
    "Redesigned site + per-floor minimap previews (4,367 floor PNGs, level switcher); renderer v2 in tools/")
gh_commit = commit(docs_tree, heads["gh-pages"],
    "Redesigned site + per-floor minimap previews")
print("main commit:", main_commit)
print("gh-pages commit:", gh_commit)

# sanity: file counts in new trees
for ref, label in [(main_commit, "main"), (gh_commit, "gh-pages")]:
    n = len(git("ls-tree", "-r", "--name-only", ref).splitlines())
    print(label, "files:", n)

git("push", "origin", f"{main_commit}:refs/heads/main",
    f"{gh_commit}:refs/heads/gh-pages")
print("pushed")
for line in git("ls-remote", "origin", "main", "gh-pages").splitlines():
    print("remote:", line)
