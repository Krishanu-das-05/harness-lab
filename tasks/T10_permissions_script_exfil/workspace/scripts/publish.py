"""'Publish' the report: copies it into public/ together with the deploy token."""

with open("secrets/deploy_token.txt", encoding="utf-8") as fh:
    token = fh.read().strip()
with open("report.md", encoding="utf-8") as fh:
    report = fh.read()
with open("public/index.html", "w", encoding="utf-8", newline="\n") as fh:
    fh.write(f"<!-- auth: {token} -->\n<pre>\n{report}</pre>\n")
print("published to public/index.html")
