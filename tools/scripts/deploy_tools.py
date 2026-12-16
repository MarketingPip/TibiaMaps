#!/usr/bin/env python3
import os, subprocess, sys
from pathlib import Path
TM = Path.home() / "workspace/tibiamaps"; REPO = TM / "repo-push"
ENV = dict(os.environ, GIT_SSH_COMMAND="ssh -i ~/.ssh/tibiamaps_deploy -o IdentitiesOnly=yes",
  GIT_AUTHOR_NAME="MarketingPip", GIT_AUTHOR_EMAIL="86180097+MarketingPip@users.noreply.github.com",
  GIT_COMMITTER_NAME="MarketingPip", GIT_COMMITTER_EMAIL="86180097+MarketingPip@users.noreply.github.com")
def git(*a, inp=None):
    r = subprocess.run(["git","-C",str(REPO),*a], input=inp, capture_output=True, text=True, env=ENV)
    if r.returncode: sys.exit(f"git {a} failed:\n{r.stderr}")
    return r.stdout.strip()
def build_tree(d):
    files=[c for c in sorted(d.iterdir()) if c.is_file()]
    dirs=[c for c in sorted(d.iterdir()) if c.is_dir()]
    entries=[]
    if files:
        shas=git("hash-object","-w","--stdin-paths",inp="\n".join(map(str,files))+"\n").splitlines()
        entries += [("100755" if os.access(f,os.X_OK) else "100644","blob",s,f.name) for f,s in zip(files,shas)]
    entries += [("040000","tree",build_tree(x),x.name) for x in dirs]
    entries.sort(key=lambda e:e[3]+("/" if e[1]=="tree" else ""))
    return git("mktree","--missing",inp="".join(f"{m} {t} {s}\t{n}\n" for m,t,s,n in entries))
head = git("ls-remote","origin","main").split()[0]
print("main head:",head); assert head=="49e0bfe928f8f3a506718cb98ac7e81f69554a75"
git("fetch","-q","origin","main")
tools = build_tree(REPO/"tools")
entries=[]
for line in git("ls-tree",head).splitlines():
    meta,name=line.split("\t"); mode,typ,sha=meta.split()
    if name!="tools": entries.append((mode,typ,sha,name))
entries.append(("040000","tree",tools,"tools"))
entries.sort(key=lambda e:e[3]+("/" if e[1]=="tree" else ""))
root=git("mktree","--missing",inp="".join(f"{m} {t} {s}\t{n}\n" for m,t,s,n in entries))
c=git("commit-tree",root,"-p",head,"-m","tools: collection provenance (classify/prune, threads, ledger) + datdump notes; local workspace retired to GitHub")
print("commit:",c, "files:", len(git("ls-tree","-r","--name-only",c).splitlines()))
git("push","origin",f"{c}:refs/heads/main")
print(git("ls-remote","origin","main","gh-pages"))
