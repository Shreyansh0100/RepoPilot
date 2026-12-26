"""Self-contained public example. No request data, storage or provider calls."""

from fastapi.responses import HTMLResponse

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RepoPilot · Python repair walkthrough</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#101116;color:#f5f4fd;font:16px/1.55 system-ui,sans-serif}
main{width:min(960px,91%);margin:auto;padding:28px 0 64px}nav,header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
nav{padding-bottom:20px;border-bottom:1px solid #393846}a,summary{color:#c4afff}a{text-underline-offset:5px}
b{color:#79e2bd}h1{font-size:clamp(34px,6vw,62px);line-height:1.07;letter-spacing:-.045em;margin:14px 0 24px;max-width:760px}
p{max-width:710px;color:#c1c3d3}small,code,pre,em{font:14px/1.6 ui-monospace,monospace}small{display:block;margin-top:44px;letter-spacing:.08em;color:#baabf5}
article,details{background:#191a24;border:1px solid #343543;border-radius:15px;padding:20px;margin:16px 0}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#101116;padding:15px;border-radius:8px}del{color:#ffa9a9;text-decoration:none}ins{color:#83eac4;text-decoration:none}
summary{cursor:pointer;font-weight:600}summary:focus-visible{outline:2px solid white}td,th{text-align:left;border-bottom:1px solid #383a46;padding:9px 5px}table{width:100%;font-size:clamp(13px,2vw,16px)}
</style></head>
<body><main><nav><strong>◈ &nbsp; RepoPilot</strong>
<a href="https://github.com/Shreyansh0100/RepoPilot">Explore source ↗</a></nav>
<small>PYTHON &nbsp; / &nbsp; SCRIPTED WALKTHROUGH</small>
<h1>When does a session expire?</h1>
<p>A session expires at time 100. The validator still accepts it at exactly 100.
Follow the evidence from the first failed search through a rejected patch and a corrected proposal.</p>
<article><header><code>sessions.py · line 7</code><b>Proposed change</b></header>
<pre><del>− return now &lt;= expires_at</del>
<ins>+ return now &lt; expires_at</ins></pre>
<table><thead><tr><th>Time</th><th>Original</th><th>First try</th><th>Final</th></tr></thead>
<tbody><tr><td>99</td><td>Valid</td><td>Valid</td><td>Valid</td></tr>
<tr><td>100</td><td><del>Valid</del></td><td>Expired</td><td>Expired</td></tr>
<tr><td>101</td><td>Expired</td><td><del>Valid</del></td><td>Expired</td></tr></tbody></table></article>
<details open><summary>01 &nbsp; Find the evidence</summary><p>The investigator looks for an
<code>is_expired</code> helper, finds none, then reads the committed validator. It checks revocation first and compares the current time with the expiry timestamp.</p></details>
<details><summary>02 &nbsp; Reject the first patch</summary><p>The first edit uses <code>!=</code>.
It handles equality but accepts every later timestamp. The regression test checks all three times and a revoked session.</p></details>
<details><summary>03 &nbsp; Verify the correction</summary><p>The strict comparison passes the boundary cases. In the local Docker workflow the regression must fail on the original and pass on the candidate. A reviewer still decides whether to merge.</p></details>
<small>IMPLEMENTATION</small>
<p>LangGraph coordinates planning, repository inspection, diagnosis, edits, testing and review.
The experimental local investigator can use Gemini, Python syntax trees and optional GrepAI tools over MCP.</p>
<p>This page illustrates a fixed fixture with scripted model replies. It runs no code, consumes no model quota and exposes no operator history. It does not measure accuracy on unfamiliar repositories.</p>
<a href="https://github.com/Shreyansh0100/RepoPilot/blob/main/docs/investigation.md">Review investigation limits ↗</a>
</main></body></html>"""


def showcase(head: bool):
    response = HTMLResponse(
        PAGE,
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        },
    )
    if head:
        response.body = b""
    return response
