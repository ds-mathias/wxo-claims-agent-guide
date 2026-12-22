"""Build docs/index.html (GitHub Pages) from site-src/. Code shown on the site is read from
the repo at build time, so the site can never drift from the code it describes.

  python site-src/build.py            # build; fails if a quoted line range has changed
  python site-src/build.py --check    # the same check, without writing (make unit runs it)
  python site-src/build.py --accept   # after reviewing the guide text, record the new ranges

A {{code:path#Lx-Ly}} reference quotes part of a file. Lines move when the code changes,
so every range is recorded in site-src/code_refs.json with a hash of what it quoted.
"""
import glob, hashlib, html, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

CONFIG = {   # edit these three before publishing
    "AUTHOR": "Mathias Dsouza",
    "REPO_URL": "https://github.com/ds-mathias/wxo-claims-agent-guide",
    "LINKEDIN_URL": "https://www.linkedin.com/in/mathiasdsouza/",
    "SITE_TITLE": "Ship agents without regressions · a watsonx Orchestrate field guide",
    "SITE_DESC": "Evals, regression gating in CI and productionisation for a claims agent on watsonx Orchestrate: pass^k, outcome grading, tool-contract snapshots and per-case regression gates.",
}

IMPACT = {  # mirrors evals/manifest.py IMPACT, with the explanation shown on the site
    "model": {"couples": ["prompt", "tool_contract", "knowledge", "guardrails", "eval_suite"],
              "why": "A new model reinterprets every instruction, docstring and retrieved chunk, and the judge may grade it differently.",
              "suites": ["unit", "contract", "regression k=5", "capability", "rubric", "red-team", "latency + cost"]},
    "prompt": {"couples": ["tool_contract", "guardrails"],
               "why": "Instructions compete with tool docstrings; a line added for a new capability can override a rule the tools describe.",
               "suites": ["regression k=3", "rubric", "red-team smoke"]},
    "tool_contract": {"couples": ["prompt", "model", "flows"],
                      "why": "Names, parameters and docstrings are a prompt delivered as a schema. The snapshot test fails until the change is approved.",
                      "suites": ["contract (re-approve)", "regression k=3"]},
    "tool_code": {"couples": ["flows", "eval_suite"],
                  "why": "This is where the money rules live. Unit tests catch most changes in a second; the outcome suite catches the rest.",
                  "suites": ["unit", "regression k=3"]},
    "flows": {"couples": ["tool_code", "prompt"],
              "why": "Flows are called as tools and their outputs feed the model's reply, so a renamed output field changes what the agent says.",
              "suites": ["unit", "regression k=3"]},
    "knowledge": {"couples": ["prompt", "model"],
                  "why": "Retrieved text enters the context; a new document can outrank the clause the answer depends on.",
                  "suites": ["RAG faithfulness", "unanswerable refusals"]},
    "guardrails": {"couples": ["prompt", "eval_suite"],
                   "why": "Plugins rewrite input and output. Too loose lets attacks through; too strict blocks real customers, which is a regression too.",
                   "suites": ["red-team", "regression k=3 (over-blocking)"]},
    "eval_suite": {"couples": ["tool_code", "prompt", "model"],
                   "why": "The suite defines what 'regressed' means. Land test changes on their own, against current main, never with the behaviour they test.",
                   "suites": ["run on main first", "separate PR"]},
}


def code_figure(src: str, lang: str, caption: str) -> str:
    return (f'<figure class="code" data-lang="{lang}"><figcaption><span>{html.escape(caption)}</span>'
            f'<button type="button">Copy</button></figcaption><pre>{html.escape(src.rstrip())}</pre></figure>')


REFS_FILE = os.path.join(HERE, "code_refs.json")
QUOTED = {}      # "path#Lx-Ly" -> sha256 of the quoted lines, filled while expanding pages
PROBLEMS = []


def expand(body: str) -> str:
    def file_ref(m):
        spec, lang, caption, mode = m.group(1), m.group(2), m.group(3), m.group(4)
        path, _, rng = spec.partition("#")
        full = os.path.join(ROOT, path)
        if not os.path.exists(full):
            PROBLEMS.append(f"{spec}: file not found")
            return ""
        lines = open(full).read().splitlines()
        if rng:
            a, b = (int(x) for x in re.findall(r"\d+", rng))
            if not 1 <= a <= b <= len(lines):
                PROBLEMS.append(f"{spec}: {path} has {len(lines)} lines")
            lines = lines[a - 1:b]
            if not lines or not lines[0].strip() or not lines[-1].strip():
                PROBLEMS.append(f"{spec}: range starts or ends on a blank line")
            QUOTED[spec] = hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]
        fig = code_figure("\n".join(lines), lang, caption)
        if mode == "hidden":   # whole file behind a toggle: {{code:path|lang|caption|hidden}}
            return (f'<details class="file"><summary>Show full file: {html.escape(path)} '
                    f'({len(lines)} lines)</summary>{fig}</details>')
        return fig
    body = re.sub(r"\{\{code:([^|}]+)\|([^|}]+)\|([^|}]+)(?:\|(\w+))?\}\}", file_ref, body)

    def log_ref(m):
        name, caption, mode = m.group(1), m.group(2), m.group(3) or "full"
        txt = open(os.path.join(HERE, "logs", name + ".log")).read()
        txt = re.sub(r"(?s)\{\n  \"model\".*?\n\}\n", "", txt)          # drop the manifest dump
        txt = txt.replace("/tmp/sim_" + name, "evals/results/ci")
        lines = [l for l in txt.splitlines() if not l.startswith("make: [")]   # make's "Error 2 (ignored)"
        if mode == "gate":       # just the report a reviewer reads
            lines = lines[next(i for i, l in enumerate(lines) if l.startswith("## Agent")):]
        elif mode == "harness":  # trials and pass^k, before the gate is introduced
            a = next(i for i, l in enumerate(lines) if l.startswith("trial"))
            b = next(i for i, l in enumerate(lines) if l.startswith("(journey"))
            lines = lines[a:b + 1]
        return code_figure("\n".join(lines), "text", caption)
    body = re.sub(r"\{\{log:([^|}]+)\|([^|}]+)(?:\|(\w+))?\}\}", log_ref, body)

    def block(m):
        return code_figure(m.group(3), m.group(1), m.group(2).strip() or m.group(1))
    body = re.sub(r"(?s)<<<(\w+)([^\n]*)\n(.*?)\n>>>", block, body)
    return body


def parse(path):
    head, _, body = open(path).read().partition("\n---\n")
    meta = {}
    for line in head.splitlines():
        k, _, v = line.partition(":")
        meta[k.strip()] = v.strip()
    meta["body"] = body
    return meta


def check_refs(accept: bool) -> bool:
    recorded = json.load(open(REFS_FILE)) if os.path.exists(REFS_FILE) else {}
    if accept:
        json.dump(dict(sorted(QUOTED.items())), open(REFS_FILE, "w"), indent=1)
        print(f"recorded {len(QUOTED)} quoted ranges in {os.path.relpath(REFS_FILE, ROOT)}")
    else:
        for spec, digest in sorted(QUOTED.items()):
            if spec not in recorded:
                PROBLEMS.append(f"{spec}: new range; check it, then run build.py --accept")
            elif recorded[spec] != digest:
                PROBLEMS.append(f"{spec}: the quoted code changed; fix the range or the text around it, then --accept")
    for p in PROBLEMS:
        print("code reference:", p, file=sys.stderr)
    return not PROBLEMS


def main():
    accept, check_only = "--accept" in sys.argv, "--check" in sys.argv
    pages = [parse(p) for p in sorted(glob.glob(os.path.join(HERE, "pages", "*.html")))]
    docs = [p for p in pages if p["route"]]
    nav = "".join(f'<a href="#{p["route"]}">{p["nav"]}</a>' for p in docs)
    cards = []
    for p in docs:
        feature = " feature" if p["route"] in ("coupling", "ci") else ""
        cards.append(f'<a class="card{feature}" href="#{p["route"]}"><div class="n">{html.escape(p["kicker"])}</div>'
                     f'<h3>{html.escape(p["title"])}</h3><p>{html.escape(p["lede"])}</p></a>')
    out = []
    for i, p in enumerate(pages):
        body = expand(p["body"])
        if not p["route"]:
            out.append(f'<section data-route="">{body.replace("{{CARDS}}", "".join(cards))}</section>')
            continue
        j = docs.index(p)
        prev = docs[j - 1] if j > 0 else None
        nxt = docs[j + 1] if j + 1 < len(docs) else None
        pager = '<div class="pager">'
        pager += (f'<a href="#{prev["route"]}"><small>← Previous</small>{prev["title"]}</a>' if prev else '<a href="#"><small>← Home</small>Overview</a>')
        pager += (f'<a class="next" href="#{nxt["route"]}"><small>Next →</small>{nxt["title"]}</a>' if nxt else '<a class="next" href="#"><small>Home →</small>Overview</a>')
        pager += '</div>'
        meta = f'<div class="meta">{html.escape(p["meta"])}</div>' if p.get("meta") else ""
        out.append(
            f'<section data-route="{p["route"]}"><div class="doc">'
            f'<div class="doc-head"><span class="badge">{p["num"]}</span><span class="kicker">{html.escape(p["kicker"])}</span>'
            f'<h1>{html.escape(p["title"])}</h1><p>{html.escape(p["lede"])}</p>{meta}</div>'
            f'<aside class="toc"><b>ON THIS PAGE</b></aside><article class="prose">{body}{pager}</article></div></section>')

    term = []
    for line in open(os.path.join(HERE, "logs", "limit50k.log")).read().splitlines():
        if line.startswith(("trial 1", "trial 2", "suite pass", "## Agent", "Regression suite", "| clm", "(journey")):
            term.append(line)
    term = ["$ make sim BUG=limit50k   # approval limit raised in tool code"] + term[:6] + ["…"] + \
           [l for l in term if not l.startswith("trial")]
    extra = (f'<script type="application/json" id="term-data">{json.dumps(term)}</script>'
             f'<script type="application/json" id="impact-data">{json.dumps(IMPACT)}</script>')

    shell = open(os.path.join(HERE, "shell.html")).read()
    page = shell.replace("{{PAGES}}", "\n".join(out) + extra).replace("{{NAV}}", nav)
    page = page.replace("{{SCRIPT}}", open(os.path.join(HERE, "app.js")).read())
    for k, v in CONFIG.items():
        page = page.replace("{{" + k + "}}", html.escape(v))
    left = re.findall(r"\{\{[A-Z_:]+[^}]*\}\}", page)
    assert not left, f"unexpanded placeholders: {left[:5]}"
    if not check_refs(accept):
        sys.exit(1)
    if check_only:
        print(f"code references OK ({len(QUOTED)} quoted ranges)")
        return
    os.makedirs(os.path.join(ROOT, "docs"), exist_ok=True)
    open(os.path.join(ROOT, "docs", "index.html"), "w").write(page)
    open(os.path.join(ROOT, "docs", ".nojekyll"), "w").write("")
    print(f"wrote docs/index.html ({len(page)//1024} KB, {len(docs)} pages)")


if __name__ == "__main__":
    main()
