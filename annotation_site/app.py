"""
Annotation website — three routes:
  GET  /                           list all traces
  GET  /traces/<case_id>           view one trace + current annotation
  POST /traces/<case_id>/annotate  save / update human annotation

Run: python annotation_site/app.py
     → http://localhost:5050
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from flask import Flask, redirect, request, url_for

sys.path.insert(0, str(Path(__file__).parent.parent))
from traces import HumanAnnotation, load_trace, load_traces, save_trace

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Minimal shared styles
# ---------------------------------------------------------------------------

_CSS = """
body  { font-family: system-ui; max-width: 960px; margin: 2rem auto;
        padding: 0 1rem; color: #222; }
a     { color: #0066cc; text-decoration: none; }
a:hover { text-decoration: underline; }
h1    { font-size: 1.3rem; margin-bottom: .2rem; }
h2    { font-size: 1rem; border-bottom: 1px solid #e0e0e0; padding-bottom: .25rem;
        margin-top: 1.4rem; }
table { border-collapse: collapse; width: 100%; font-size: .88rem; }
th, td { border: 1px solid #ddd; padding: .35rem .6rem; text-align: left;
         vertical-align: top; }
th    { background: #f5f5f5; }
pre   { background: #f8f8f8; border: 1px solid #eee; padding: .7rem;
        overflow-x: auto; font-size: .82rem; max-height: 500px;
        white-space: pre-wrap; word-break: break-word; }
code  { font-size: .82rem; background: #f0f0f0; padding: .1rem .3rem; border-radius: 3px; }
.badge { display: inline-block; padding: .15rem .45rem; border-radius: 3px;
         font-size: .8rem; font-weight: bold; }
.good { background: #d4edda; color: #155724; }
.bad  { background: #f8d7da; color: #721c24; }
.none { background: #e9ecef; color: #495057; }
.kv   { display: grid; grid-template-columns: max-content 1fr;
        gap: .2rem .8rem; font-size: .88rem; margin: .4rem 0; }
.kv b { color: #555; }
form.ann { display: flex; flex-direction: column; gap: .5rem; max-width: 520px; }
form.ann label { font-size: .88rem; font-weight: bold; }
form.ann textarea { padding: .4rem; font-size: .88rem; }
form.ann .btns { display: flex; gap: .5rem; }
form.ann button { padding: .35rem .9rem; cursor: pointer; border: 1px solid #aaa;
                  border-radius: 3px; font-size: .9rem; background: #fff; }
.up   { border-color: #28a745 !important; color: #28a745; }
.down { border-color: #dc3545 !important; color: #dc3545; }
nav   { font-size: .88rem; color: #666; margin-bottom: 1rem; }
small { color: #888; font-size: .8rem; }
"""


def _page(title: str, body: str, back: bool = True) -> str:
    nav = '<nav><a href="/">← all traces</a></nav>' if back else ""
    return (
        f'<!doctype html><html><head><meta charset=utf-8>'
        f'<title>{title}</title><style>{_CSS}</style></head>'
        f'<body>{nav}{body}</body></html>'
    )


# ---------------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------------

def _badge(trace) -> str:
    ann = trace.human_annotation
    if ann is None:
        return '<span class="badge none">—</span>'
    thumb, cls = ("👍", "good") if ann.thumbs else ("👎", "bad")
    score = f" {ann.score:.2f}" if ann.score is not None else ""
    return f'<span class="badge {cls}">{thumb}{score}</span>'


def _key_facts(inp: dict) -> dict:
    facts: dict[str, str] = {}
    if p := inp.get("profile"):
        facts["Learner"] = p.get("name", "?")
        facts["Domain"] = (p.get("domain") or "")[:80]
    if m := inp.get("module"):
        facts["Module"] = m.get("title") or m.get("id", "?")
    if c := inp.get("concept"):
        facts["Concept"] = c.get("name", "?")
    if "concepts" in inp:
        facts["Concepts"] = f"{len(inp['concepts'])} provided"
    if "resource_candidates" in inp:
        facts["Candidates"] = str(len(inp["resource_candidates"]))
    return facts


def _kv(d: dict) -> str:
    rows = "".join(f"<b>{k}</b><span>{v}</span>" for k, v in d.items())
    return f'<div class="kv">{rows}</div>' if rows else "<p><em>—</em></p>"


def _render_output(trace) -> str:
    out = trace.output
    if "markdown" in out:
        try:
            import markdown as md_lib
            html = md_lib.markdown(out["markdown"], extensions=["tables", "fenced_code"])
        except ImportError:
            html = f"<pre>{out['markdown']}</pre>"
        meta = ""
        if "resource_urls" in out:
            meta += f"<p><small>Resource URLs: {len(out['resource_urls'])}</small></p>"
        if "vfs_files" in out:
            meta += f"<p><small>VFS files: {len(out['vfs_files'])}</small></p>"
        return meta + html

    return f"<pre>{json.dumps(out, indent=2, ensure_ascii=False)}</pre>"


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/")
def list_traces():
    traces = load_traces()
    rows = ""
    for t in traces:
        prov = t.case.metadata.get("provenance", "")
        agent = prov.split(".")[-1] if prov else "—"
        ann = t.human_annotation
        comment = ann.comment[:70] + "…" if ann and len(ann.comment) > 70 else (ann.comment if ann else "")
        rows += (
            f"<tr>"
            f"<td><a href='/traces/{t.case.id}'>{t.case.id}</a></td>"
            f"<td>{t.case.description}</td>"
            f"<td><code>{agent}</code></td>"
            f"<td>{_badge(t)}</td>"
            f"<td>{comment}</td>"
            f"</tr>"
        )
    body = (
        f"<h1>Production Traces ({len(traces)})</h1>"
        f"<table><tr><th>ID</th><th>Description</th><th>Agent</th>"
        f"<th>Annotation</th><th>Comment</th></tr>"
        f"{rows or '<tr><td colspan=5><em>No traces yet. Run the orchestrator first.</em></td></tr>'}"
        f"</table>"
    )
    return _page("Traces", body, back=False)


@app.get("/traces/<case_id>")
def view_trace(case_id: str):
    try:
        trace = load_trace(case_id)
    except FileNotFoundError:
        return _page("Not found", f"<p>Trace <code>{case_id}</code> not found.</p>"), 404

    prov  = trace.case.metadata.get("provenance", "—")
    ann   = trace.human_annotation

    ann_block = ""
    if ann:
        score_txt = f" · score {ann.score:.2f}" if ann.score is not None else ""
        ann_block = (
            f"<h2>Current Annotation</h2>"
            f"<p>{_badge(trace)} {'Good' if ann.thumbs else 'Bad'}{score_txt}</p>"
            + (f"<p>{ann.comment}</p>" if ann.comment else "")
        )

    score_val = ann.score if ann and ann.score is not None else ""
    comment_val = ann.comment if ann else ""

    body = f"""
<h1>{trace.case.description}</h1>
<small>ID: <code>{case_id}</code> &nbsp;·&nbsp;
Provenance: <code>{prov.split('.')[-1]}</code> &nbsp;·&nbsp;
Prompts: <code>{trace.registry_hash[:8]}</code></small>

<h2>Input</h2>
{_kv(_key_facts(trace.case.input))}

<h2>Output</h2>
{_render_output(trace)}

{ann_block}

<h2>Annotate</h2>
<form class=ann method=post action="/traces/{case_id}/annotate">
  <label>Comment</label>
  <textarea name=comment rows=3 placeholder="What's good or bad about this output?">{comment_val}</textarea>
  <label>Score (optional, 0–1)</label>
  <input name=score type=number step=0.05 min=0 max=1 value="{score_val}"
         style="width:80px;padding:.3rem">
  <div class=btns>
    <button class=up   name=thumbs value=up>👍 Good</button>
    <button class=down name=thumbs value=down>👎 Bad</button>
  </div>
</form>
"""
    return _page(case_id, body)


@app.post("/traces/<case_id>/annotate")
def annotate_trace(case_id: str):
    try:
        trace = load_trace(case_id)
    except FileNotFoundError:
        return _page("Not found", f"<p>Trace <code>{case_id}</code> not found.</p>"), 404

    raw_score = request.form.get("score", "").strip()
    updated = trace.model_copy(update={"human_annotation": HumanAnnotation(
        thumbs=request.form.get("thumbs") == "up",
        score=float(raw_score) if raw_score else None,
        comment=request.form.get("comment", "").strip(),
    )})
    save_trace(updated)
    return redirect(url_for("view_trace", case_id=case_id))


if __name__ == "__main__":
    app.run(debug=True, port=5050)
