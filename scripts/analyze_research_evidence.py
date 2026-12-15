#!/usr/bin/env python3
"""Audit local research-provenance logs and produce a reviewer-friendly report."""
import argparse, hashlib, json, os, sys, urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
try:
    import tex_authorship_audit
except ImportError:  # older installs without the LaTeX auditor
    tex_authorship_audit=None
try:
    import ai_attribution
except ImportError:  # older installs without automatic attribution
    ai_attribution=None

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/".writing-provenance"
ZERO="0"*64
LOGS={
 "macOS filesystem collector":(STORE/"macos-events.jsonl","sorted"),
 "Cursor hooks":(STORE/"cursor-events.jsonl","sorted"),
 "VS Code extension":(STORE/"vscode-events.jsonl","insertion"),
 "Claude Code hooks":(STORE/"claude-code-events.jsonl","sorted"),
}

EXTENSION_ID="prateekiiest.batchcoresets-writing-provenance"

def overleaf_remote_logs():
    """Overleaf Workshop remote-mode logs kept in VS Code-family global storage (written when no local folder is open)."""
    home=Path.home(); found=[]
    bases=[home/"Library"/"Application Support", home/".config"]
    for base in bases:
        for app in ("Code","Code - Insiders","Cursor","VSCodium","Windsurf"):
            log=base/app/"User"/"globalStorage"/EXTENSION_ID/"overleaf-workshop-evidence"/".writing-provenance"/"vscode-events.jsonl"
            if log.is_file(): found.append((app,log))
    return found

def digest(data): return hashlib.sha256(data).hexdigest()

def verify_log(path, ordering):
    if not path.exists(): return {"present":False,"valid":None,"events":0,"error":None,"records":[]}
    previous,records=ZERO,[]
    try:
        for n,line in enumerate(path.read_text(encoding="utf-8").splitlines(),1):
            if not line.strip(): continue
            e=json.loads(line); stored=e.get("event_hash"); unsigned=dict(e); unsigned.pop("event_hash",None)
            canonical=json.dumps(unsigned,ensure_ascii=False,sort_keys=(ordering=="sorted"),separators=(",",":"))
            if e.get("previous_event_hash")!=previous: raise ValueError(f"previous hash mismatch at line {n}")
            if not isinstance(stored,str) or digest(canonical.encode())!=stored: raise ValueError(f"event hash mismatch at line {n}")
            previous=stored; records.append(e)
    except Exception as exc:
        return {"present":True,"valid":False,"events":len(records),"error":f"{type(exc).__name__}: {exc}","records":records}
    return {"present":True,"valid":True,"events":len(records),"error":None,"final_hash":previous,"records":records}

def editor_signals(records):
    """Aggregate v0.2 VS Code extension fields: edit shapes, Overleaf Workshop, environment, TeX declarations."""
    shapes,chars_by_shape,sources=Counter(),Counter(),Counter()
    clipboard=Counter(); declared_inserts=Counter(); env=None; tex_latest={}
    for e in records:
        if e.get("document_source"): sources[e["document_source"]]+=1
        for r in e.get("changed_ranges") or []:
            shape=r.get("shape")
            if not shape: continue
            shapes[shape]+=1; chars_by_shape[shape]+=int(r.get("inserted_characters") or 0)
            if "matches_clipboard" in r: clipboard["matched" if r["matches_clipboard"] else "not_matched"]+=1
            for k in r.get("declared_authorship") or []: declared_inserts[k]+=1
        if e.get("event_type")=="editor_environment_observed": env=e
        if e.get("event_type")=="tex_authorship_summary" and e.get("path"): tex_latest[e["path"]]=e
    environment=None
    if env:
        environment={"observed_at_utc":env.get("observed_at_utc"),"editor_app":env.get("editor_app"),
          "editor_builtin_ai":env.get("editor_builtin_ai"),
          "ai_extensions_installed":sorted(x.get("tool") for x in env.get("ai_extensions_installed") or []),
          "companions":{c.get("name"):("active" if c.get("active") else "installed" if c.get("installed") else "not installed") for c in env.get("companion_extensions") or []}}
    tex_ai_passages=sum((e.get("passages") or {}).get("ai",0) for e in tex_latest.values())
    return {"edit_shapes":dict(sorted(shapes.items())),"inserted_characters_by_shape":dict(sorted(chars_by_shape.items())),
      "bulk_insert_clipboard_matches":dict(clipboard),"inserts_carrying_authorship_markers":dict(declared_inserts),
      "document_sources":dict(sources),"latest_environment":environment,
      "tex_authorship_events":{"files":len(tex_latest),"ai_passages_in_latest_summaries":tex_ai_passages},
      "interpretation":"Edit shapes describe how text entered the buffer (typed, small insert, bulk insert, deletion, undo/redo). Bulk inserts include pastes, snippets, formatter output and AI completions; they are not authorship judgements. Extension presence is not evidence of use."}

def latex_declarations(timeline_limit):
    if tex_authorship_audit is None: return None
    try:
        r=tex_authorship_audit.build_report(ROOT,timeline_limit=timeline_limit)
    except Exception as exc:
        return {"error":f"{type(exc).__name__}: {exc}"}
    r["current"].pop("files_with_declarations",None)
    if r.get("before_authorship_removal"): r["before_authorship_removal"]["declarations"].pop("files_with_declarations",None)
    return r

def summarize(timeline_limit=20):
    logs={name:verify_log(path,order) for name,(path,order) in LOGS.items()}
    types,classes,exts,cursor_types,models=Counter(),Counter(),Counter(),Counter(),Counter()
    times=[]; checked=0; failures=[]
    for name,info in logs.items():
        for e in info["records"]:
            types[e.get("event_type","unknown")]+=1
            classes[e.get("evidence_class","unspecified")]+=1
            if e.get("observed_at_utc"): times.append(e["observed_at_utc"])
            p=e.get("path")
            if isinstance(p,str) and p: exts[Path(p).suffix.lower() or "[no extension]"]+=1
            if name=="Cursor hooks":
                cursor_types[e.get("event_type","unknown")]+=1
                model=e.get("model") or e.get("model_id")
                if model: models[str(model)]+=1
            if name=="macOS filesystem collector" and e.get("snapshot"):
                checked+=1; snap=ROOT/e["snapshot"]
                if not snap.is_file(): failures.append("missing snapshot")
                elif digest(snap.read_bytes())!=e.get("sha256"): failures.append("snapshot hash mismatch")
    present=[n for n,x in logs.items() if x["present"]]
    invalid=[n for n,x in logs.items() if x["present"] and not x["valid"]]
    cursor_ai=sum(v for k,v in cursor_types.items() if any(t in k.lower() for t in ("prompt","agent","tab","generation","response")))
    if invalid or not present: verdict="INCONCLUSIVE — provenance logs are missing or failed integrity checks"
    claude_edits=logs["Claude Code hooks"]["events"] if logs["Claude Code hooks"]["valid"] else 0
    attribution=None
    if ai_attribution is not None:
        try: attribution=ai_attribution.build(ROOT,{n:x["records"] for n,x in logs.items()})
        except Exception as exc: attribution={"error":f"{type(exc).__name__}: {exc}"}
    attributed_inserts=sum(v for k,v in (attribution or {}).get("recorded_inserts_by_source",{}).items() if k!="external_paste_unknown")
    if invalid or not present: verdict="INCONCLUSIVE — provenance logs are missing or failed integrity checks"
    elif cursor_ai or claude_edits or attributed_inserts:
        seen=[x for x,c in (("Cursor",cursor_ai),("Claude Code",claude_edits),("VS Code automatic attribution",attributed_inserts)) if c]
        verdict="AI-TOOL ACTIVITY OBSERVED — recorded by "+", ".join(seen)
    elif logs["Cursor hooks"]["present"] or logs["Claude Code hooks"]["present"] or logs["VS Code extension"]["present"]:
        verdict="NO AI ACTIVITY OBSERVED IN THE INSTRUMENTED LOGS — this is not evidence that AI was never used"
    else: verdict="INCONCLUSIVE — no editor or AI-tool log is available; absence of a log cannot establish non-use"
    latex=latex_declarations(timeline_limit)
    declared=None
    if latex and not latex.get("error"):
        cur=latex["current"]; before=latex.get("before_authorship_removal")
        src=cur if cur["passages"].get("ai",0) or not before else before["declarations"]
        if src["passages"].get("ai",0):
            share=src["declared_word_share"].get("ai")
            declared=f"AI-ASSISTED TEXT DECLARED — {src['passages']['ai']} TeX Authorship AI passage(s), about {share*100:.1f}% of source words"+(" (before markers were removed for submission)" if src is not cur else "")
    recorded=None
    cd=(attribution or {}).get("current_documents") or {}
    if cd.get("ai_matched_words"):
        recorded=f"AI-ASSISTED TEXT RECORDED — about {cd['ai_matched_share']*100:.1f}% of current LaTeX words match text recorded entering from AI tools"
    prefix=[x for x in (recorded,declared) if x]
    if prefix: verdict="; ".join(prefix)+"; process logs: "+verdict
    gaps=[
      "Offline ideation and thoughts are not observable.",
      "Browser literature searches, external chat tools, terminal commands, and other devices are not comprehensively monitored.",
      "Cursor and Claude Code events are visible only when their hooks are installed, enabled, and functioning.",
      "Automatic attribution sees text entering through instrumented channels only: AI text retyped by hand, pasted in other editors or on other machines, or reworded is not matched. Paste sources are known only when the copying app publishes them (Chromium-based browsers do; many apps do not).",
      "Editor hashes and file snapshots do not identify the person or tool that produced text.",
      "Polling can miss edits that occur and revert between scans; Overleaf changes appear only after local synchronization.",
      "A local user can stop or rewrite logs. Hash chains detect inconsistency, not a determined administrator.",
      "AI-text detectors and writing-style scores are not treated as authorship proof.",
      "TeX Authorship markers are self-declarations: undeclared AI text is invisible to them.",
      "Overleaf Workshop remote-mode edits are logged in that VS Code profile's extension storage unless writingProvenance.evidenceRoot points at this project.",
      "inlinr heartbeats are stored on inlinr.com, not locally; this report does not import them."
    ]
    return {
      "generated_at_utc":datetime.now(timezone.utc).isoformat(),"verdict":verdict,
      "integrity":{"logs_present":present,"logs_invalid":invalid,"per_log":{n:{k:v for k,v in x.items() if k!="records"} for n,x in logs.items()},"snapshot_hashes_checked":checked,"snapshot_failures":failures},
      "activity":{"total_observed_events":sum(x["events"] for x in logs.values()),"event_types":dict(sorted(types.items())),"evidence_classes":dict(sorted(classes.items())),"file_extensions_observed":dict(sorted(exts.items())),"first_observed_utc":min(times) if times else None,"last_observed_utc":max(times) if times else None},
      "editor_signals":editor_signals([e for n,x in logs.items() if n.startswith("VS Code") for e in x["records"]]),
      "latex_authorship_declarations":latex,
      "automatic_ai_attribution":attribution,
      "ai_tool_observations":{"cursor_event_types":dict(sorted(cursor_types.items())),"cursor_model_labels":dict(sorted(models.items())),"cursor_ai_related_event_count":cursor_ai,"interpretation":"A Cursor hook event shows that Cursor emitted that event. It does not quantify AI-generated text. No matching event means only that none appears in the available Cursor log."},
      "coverage_gaps":gaps,
      "scope":"Metadata-only audit. No document contents, prompts, responses, snapshots, absolute paths, or usernames are included."
    }

def ai_review(summary,model):
    key=os.environ.get("OPENAI_API_KEY")
    if not key: raise RuntimeError("--ai-review requires OPENAI_API_KEY")
    prompt=("Act as an independent, cautious research-provenance reviewer. Review only the metadata below. "
      "Never infer non-use from missing events. Return Markdown with executive assessment, AI-use observations, "
      "integrity, coverage gaps, and a qualified verdict. Allowed verdicts: AI-tool activity observed; "
      "No AI-tool activity observed in instrumented logs; non-use not established; Inconclusive. "
      "Do not assign probabilities or accuse the researcher. This is not proof of authorship or universal non-use.\n\n"
      "CONTENT-FREE EVIDENCE SUMMARY:\n"+json.dumps(summary,ensure_ascii=False))
    payload=json.dumps({"model":model,"messages":[{"role":"system","content":"You are a cautious evidence-limited auditor."},{"role":"user","content":prompt}],"temperature":0.1}).encode()
    req=urllib.request.Request("https://api.openai.com/v1/chat/completions",data=payload,headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"},method="POST")
    with urllib.request.urlopen(req,timeout=90) as response: data=json.loads(response.read().decode())
    return data["choices"][0]["message"]["content"]

def render(s,ai_text=None,model=None):
    a,i=s["activity"],s["integrity"]
    lines=["# Research Process & AI-Use Evidence Report","","> **Evidence assessment:** "+s["verdict"],"",
      "- Generated (UTC): "+s["generated_at_utc"],"- Observed events: "+str(a["total_observed_events"]),
      "- Observed period: "+str(a["first_observed_utc"])+" to "+str(a["last_observed_utc"]),
      "- Snapshot hashes checked: "+str(i["snapshot_hashes_checked"]),"- Snapshot failures: "+str(len(i["snapshot_failures"])),"",
      "## 1. Executive assessment","",
      "This report summarizes machine-observed research-workspace metadata. It helps reviewers understand the evidence without reading raw JSONL logs. It is not a certification of authorship or proof that AI was never used.","",
      "## 2. Integrity checks","","| Log source | Present | Hash chain | Events |","|---|---:|---:|---:|"]
    for name,x in i["per_log"].items():
        status="Pass" if x["valid"] is True else "Fail" if x["valid"] is False else "Not available"
        lines.append(f"| {name} | {'Yes' if x['present'] else 'No'} | {status} | {x['events']} |")
    lines += ["","## 3. Research activity observed","",
      "- Event categories: "+json.dumps(a["event_types"],sort_keys=True),
      "- Evidence classes: "+json.dumps(a["evidence_classes"],sort_keys=True),
      "- File types observed: "+json.dumps(a["file_extensions_observed"],sort_keys=True),
      "","Counts describe recorded events, not intellectual contribution, quality, or authorship.",
      "","## 4. AI-tool activity assessment","",
      "- Cursor-related event count: **"+str(s["ai_tool_observations"]["cursor_ai_related_event_count"])+"**",
      "- Cursor event types: "+json.dumps(s["ai_tool_observations"]["cursor_event_types"],sort_keys=True),
      "- Model labels observed: "+json.dumps(s["ai_tool_observations"]["cursor_model_labels"],sort_keys=True),
      "",s["ai_tool_observations"]["interpretation"]]
    es=s.get("editor_signals") or {}
    lines += ["","### Editor edit shapes (VS Code extension v0.2+)","",
      "- Change shapes: "+json.dumps(es.get("edit_shapes",{}),sort_keys=True),
      "- Inserted characters by shape: "+json.dumps(es.get("inserted_characters_by_shape",{}),sort_keys=True),
      "- Bulk inserts matching clipboard (opt-in): "+json.dumps(es.get("bulk_insert_clipboard_matches",{}),sort_keys=True),
      "- Inserts that carried TeX Authorship markers: "+json.dumps(es.get("inserts_carrying_authorship_markers",{}),sort_keys=True),
      "- Document sources: "+json.dumps(es.get("document_sources",{}),sort_keys=True)]
    env=es.get("latest_environment")
    if env:
        lines += ["- Latest editor environment ("+str(env.get("observed_at_utc"))+"): app "+str(env.get("editor_app"))
          +"; AI assistants present "+json.dumps(env.get("ai_extensions_installed"))
          +(("; built-in AI "+env["editor_builtin_ai"]) if env.get("editor_builtin_ai") else "")
          +"; companions "+json.dumps(env.get("companions"),sort_keys=True)]
    if es: lines += ["",es.get("interpretation","")]
    lines += ["","## 5. Automatic AI attribution (no markers in the documents)",""]
    at=s.get("automatic_ai_attribution")
    if not at: lines.append("Automatic attribution (scripts/ai_attribution.py) is not installed in this project.")
    elif at.get("error"): lines.append("Automatic attribution failed: "+at["error"])
    else: lines.append(ai_attribution.render_markdown(at))
    lines += ["","## 6. LaTeX authorship declarations (TeX Authorship, optional)",""]
    lx=s.get("latex_authorship_declarations")
    if not lx: lines.append("The LaTeX auditor (scripts/tex_authorship_audit.py) is not installed in this project.")
    elif lx.get("error"): lines.append("LaTeX audit failed: "+lx["error"])
    else: lines.append(tex_authorship_audit.render_markdown(lx).split("\n",2)[2].rstrip())
    lines += ["","## 7. Coverage limitations",""]
    lines.extend("- "+x for x in s["coverage_gaps"])
    lines += ["","## 8. Verdict and interpretation","", "**"+s["verdict"]+"**","",
      "The conclusion is limited to the instrumented logs available at audit time. A valid hash chain supports internal consistency; it does not prove completeness, immutability, or authorship.",
      "","## 9. Reproducibility","",
      "Run python3 scripts/analyze_research_evidence.py. The machine-readable summary is public-evidence/research-evidence-audit.json. Keep raw logs and snapshots private; inspect generated files before publishing."]
    if ai_text:
        lines += ["","## 10. Independent AI reviewer assessment","","Reviewer model: "+str(model),"",
          "> The optional reviewer receives aggregate event counts and integrity metadata only. It does not receive raw logs, paths, prompts, responses, document contents, or snapshots.","",ai_text]
    return "\n".join(lines)+"\n"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output-dir",default="public-evidence")
    p.add_argument("--ai-review",action="store_true",help="send content-free aggregate metadata to the OpenAI API")
    p.add_argument("--model",default=os.environ.get("OPENAI_MODEL","gpt-4.1-mini"))
    p.add_argument("--tex-timeline",type=int,default=20,metavar="N",help="declared AI share for the last N commits touching .tex files (0 disables)")
    p.add_argument("--overleaf-workshop-log",metavar="PATH",help="also verify and summarize a VS Code log written outside this project (Overleaf Workshop remote mode)")
    p.add_argument("--no-overleaf-autodiscover",action="store_true",help="do not include Overleaf Workshop remote-mode logs found in VS Code storage")
    args=p.parse_args()
    if args.overleaf_workshop_log:
        LOGS["VS Code extension (Overleaf Workshop remote)"]=(Path(args.overleaf_workshop_log).expanduser(),"insertion")
    elif not args.no_overleaf_autodiscover:
        for app,log in overleaf_remote_logs():
            LOGS[f"VS Code extension (Overleaf Workshop remote, {app})"]=(log,"insertion")
    summary=summarize(args.tex_timeline); review=None
    if args.ai_review:
        try: review=ai_review(summary,args.model)
        except Exception as exc: print(f"AI review failed: {type(exc).__name__}: {exc}",file=sys.stderr); raise SystemExit(2)
    out=ROOT/args.output_dir; out.mkdir(parents=True,exist_ok=True)
    (out/"research-evidence-audit.json").write_text(json.dumps(summary,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    (out/"research-evidence-report.md").write_text(render(summary,review,args.model if review else None),encoding="utf-8")
    print("Wrote",out/"research-evidence-report.md"); print("Wrote",out/"research-evidence-audit.json"); print(summary["verdict"])

if __name__=="__main__": main()
