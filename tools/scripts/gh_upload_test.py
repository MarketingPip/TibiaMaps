"""Test: upload one small file to MarketingPip/TibiaMaps via the Contents API,
using the same surrogate auth as github_api.py. Prints only the result."""
import base64, json, sys, urllib.request, urllib.error
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
sys.path.insert(0, "/home/hatch/workspace/custom-connectors/custom.github-api/bin")
from dynamic_credentials import add_surrogate_to_request

path = "README.md"
data = open("/home/hatch/workspace/tibiamaps/upload/README.md", "rb").read()
body = json.dumps({
    "message": "Add archive README (test upload)",
    "content": base64.b64encode(data).decode(),
    "branch": "main",
}).encode()
req = urllib.request.Request(
    f"https://api.github.com/repos/MarketingPip/TibiaMaps/contents/{path}",
    data=body, method="PUT")
req.add_header("Accept", "application/vnd.github+json")
req.add_header("X-GitHub-Api-Version", "2022-11-28")
req.add_header("Content-Type", "application/json")
add_surrogate_to_request(req, "custom.github-api", allowed_hosts=["api.github.com"])
try:
    with urllib.request.urlopen(req, timeout=60) as r:
        print("OK", r.status, json.loads(r.read())["content"]["sha"][:12])
except urllib.error.HTTPError as e:
    print("HTTP", e.code, e.read().decode()[:500])
