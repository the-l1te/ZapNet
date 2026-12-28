"""python release.py 0.4.2  — обновляет manifest.json перед загрузкой на GitHub."""
import json, os, re, sys, hashlib
with open("app/zapret_web.py", "rb") as f:
    code = f.read()
code, n = re.subn(rb'(?m)^app_version = "[^"]*"', b'app_version = "%s"' % sys.argv[1].encode(), code)
assert n == 1, "не нашёл строку app_version"
with open("app/zapret_web.py", "wb") as f:
    f.write(code)
files = {}
for d, _, names in os.walk("."):
    for n in names:
        p = os.path.join(d, n)[2:].replace(os.sep, "/")
        if p == "ZapretWeb.bat" or (p.startswith("app/") and p.endswith((".py", ".js", ".css", ".html", ".png", ".svg", ".ico", ".md"))
                and not p.startswith(("app/zapret/", "app/backups/")) and "__pycache__" not in p):
            files[p] = hashlib.sha256(open(p, "rb").read()).hexdigest()
json.dump({"version": sys.argv[1], "files": files}, open("manifest.json", "w"), indent=1)
print(sys.argv[1], len(files))
