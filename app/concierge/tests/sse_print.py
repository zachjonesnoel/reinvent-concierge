"""Pretty-print an AgentCore SSE stream captured to a file: tools used, artifacts, and the reply text."""
import json, sys
text, tools, arts = "", [], []
for line in open(sys.argv[1]):
    if not line.startswith("data: "):
        continue
    e = json.loads(line[6:])
    t = e.get("type") if isinstance(e, dict) else None
    if t == "text": text += e["data"]
    elif t == "tool": tools.append(e["name"])
    elif t == "calendar": arts.append((e["filename"], e["events"], len(e["ics"]))); open("/tmp/evdata/" + e["filename"], "w").write(e["ics"])
    elif t == "guide": arts.append((e["filename"], e["stops"], len(e["html"]))); open("/tmp/evdata/" + e["filename"], "w").write(e["html"])
    elif t not in ("done", None): print("EVENT:", e)
print("TOOLS:", tools); print("ARTIFACTS:", arts); print(text)
