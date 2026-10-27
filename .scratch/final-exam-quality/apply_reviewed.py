"""Apply hand-reviewed question texts (checked against the official pages) and republish their exams.
Each row is written only if the DB still holds exactly the text that was reviewed."""
import json,sqlite3,sys
spec=json.load(open(sys.argv[1])); apply="--apply" in sys.argv
c=sqlite3.connect("/app/output/roadmaps.db"); ok=skip=0
for r in spec["rows"]:
    cur=c.execute(f"select {r['field']} from final_exam_questions where id=?",(r["id"],)).fetchone()
    if cur is None or (cur[0] or "")!=(r["old"] or ""): skip+=1; continue
    ok+=1
    if apply: c.execute(f"update final_exam_questions set {r['field']}=? where id=?",(r["new"],r["id"]))
for e in spec["publish"]:
    st=c.execute("select status,title_fa,session_label from final_exams where id=?",(e,)).fetchone()
    print("exam",st[1],st[2],st[0],"-> published" if st[0]=="draft" else "(unchanged)")
    if apply and st[0]=="draft": c.execute("update final_exams set status='published' where id=?",(e,))
if apply: c.commit()
print(f"rows: {ok} to write, {skip} skipped (changed since review) | {'APPLIED' if apply else 'dry run'}")
