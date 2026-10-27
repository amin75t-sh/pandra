import json, difflib, sys, collections
d = json.load(open(sys.argv[1]))
out = open(sys.argv[2], "w")
st = collections.Counter(); errs = []
out.write("# Re-OCR proposals (cx/gpt-6-sol)\n\n")
for e in sorted(d.values(), key=lambda e: e["title"]):
    errs += [f"{e['title']}: {x}" for x in e["errors"]]
    if not e["fields"]:
        continue
    out.write(f"## {e['title']}\n\n")
    for qid, fs in e["fields"].items():
        for f, v in fs.items():
            ok = not v["refused"]
            st["ok" if ok else "refused"] += 1
            a, b = v["old"].split(), v["new"].split()
            ch = [f"{' '.join(a[i1:i2]) or '∅'} → {' '.join(b[j1:j2]) or '∅'}"
                  for t, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if t != "equal"]
            tag = "✅" if ok else "⛔ " + ", ".join(v["refused"])
            out.write(f"- q{v['label']} `{'سؤال' if f == 'body_md' else 'جواب'}` {tag} (garble {v['garble_before']}→{v['garble_after']}): "
                      + " · ".join(ch[:14]) + (" …" if len(ch) > 14 else "") + "\n")
    out.write("\n")
out.write("## Errors\n\n" + "\n".join(f"- {x}" for x in errs) + "\n")
print(dict(st), "errors:", len(errs))
for x in errs[:10]: print(" ", x)
