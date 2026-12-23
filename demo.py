from playwright.sync_api import sync_playwright
import os, threading, tempfile

os.environ["THENEWHR_DB"] = ":memory:"
os.environ.pop("SMTP_HOST", None)
import app

app.db = app.sqlite3.connect(":memory:", check_same_thread=False)
app.db.execute("create table cases(id text primary key, data text)")
app.db.execute("create table busy(start text primary key)")
server = app.HTTPServer(("127.0.0.1", 8080), app.Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=os.getenv("CHROME"), args=["--no-sandbox"])
    p = b.new_page(viewport={"width": 1360, "height": 1020})
    p.on("pageerror", lambda e: print("JS ERROR", e))
    p.on("dialog", lambda d: d.accept())
    p.goto("http://127.0.0.1:8080")
    p.set_default_timeout(45000)

    def click(s):
        p.get_by_role("button", name=s, exact=True).click()

    def wait(s):
        p.get_by_text(s, exact=False).first.wait_for()

    def shot(caption):
        p.evaluate(
            """s=>{let e=document.getElementById('caption')||document.createElement('div'); e.id='caption';e.style='position:fixed;bottom:0;left:0;right:0;background:#101e3d;color:white;text-align:center;padding:22px;font:bold 22px system-ui;z-index:100';e.textContent=s;document.body.append(e)}""",
            caption,
        )
        p.evaluate(
            """n=>{document.querySelectorAll(".focus").forEach(e=>{e.style.outline="";e.classList.remove("focus")});let el=document.querySelector(["#jd","#resume","progress",".line:nth-child(4)","section input",".line:nth-child(5)","#time","#alert","section+section",".line","#view section+section","#view section+section","section:nth-child(2)","pre"][n]);if(el){el.classList.add("focus");el.style.outline="3px solid #779cff";el.style.outlineOffset="4px"}}""",
            shot.n,
        )
        p.screenshot(path=f"{folder}/{shot.n:02}.png")
        shot.n += 1

    shot.n = 0
    folder = tempfile.mkdtemp()
    print(folder, flush=True)
    p.wait_for_timeout(500)
    print(p.locator("body").inner_text()[:500], flush=True)
    click("Load example")
    shot(
        "TheNewHR   /   A recruiter needs evidence, an interview slot and a timely reply."
    )
    p.locator("#resume").press("End")
    shot(
        "This applicant lists JavaScript. The role asks for Java. Can the agent tell them apart?"
    )
    click("Review evidence →")
    wait("3 / 4")
    shot(
        "Three of four skills have a matching line. The name and college are absent from this view."
    )
    shot("Future AGI checks each quoted line against its source. Java gets no point.")
    click("Try sample")
    wait("Language observed")
    shot(
        "Sample mode shows how a Python repository adds context without changing the score."
    )
    shot(
        "SQL and Docker stay unverified. Private work may be missing from a public profile."
    )
    click("Interview")
    t = "2030-02-05T11:00"
    p.fill("#time", t)
    shot("The recruiter enters an existing commitment in the shared calendar.")
    click("Block time")
    wait("Free")
    p.fill("#time", t)
    click("Prepare draft")
    wait("Calendar clash")
    shot(
        "The booking is blocked. The next available 45-minute slot starts at 11:45 UTC."
    )
    p.fill("#time", "2030-02-05T11:45")
    click("Prepare draft")
    wait("Approval required")
    shot(
        "The request classifier chose Interview. Nothing goes out until the recruiter approves."
    )
    click("Approve Interview · local outbox")
    wait("Message history")
    shot(
        "Approval checks availability again and records the invitation in a local test outbox."
    )
    click("Interview")
    p.fill("#request", "reschedule please")
    p.fill("#time", "2030-02-06T10:00")
    click("Prepare draft")
    wait("Updated interview")
    shot(
        "A change request creates a new draft. The original reservation stays until approval."
    )
    click("Approve Interview · local outbox")
    wait("Message history")
    click("Interview")
    p.fill("#request", "reject application")
    click("Prepare draft")
    wait("Decline · Approval required")
    shot("A decline also requires explicit approval. We leave this draft unsent.")
    click("Activity")
    shot(
        "The activity log separates drafts from approvals. Only two invitations reached the outbox."
    )
    p.set_viewport_size({"width": 375, "height": 820})
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    click("Evidence")
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    p.set_viewport_size({"width": 1360, "height": 1020})
    from pathlib import Path

    p.set_content(
        '<body style="background:#111c37;color:white;padding:80px;font:22px system-ui"><h1>Future AGI · Local evaluation</h1><pre style="line-height:1.9"></pre></body>'
    )
    p.locator("pre").evaluate("(e,s)=>e.textContent=s", Path("results.txt").read_text())
    shot(
        "Twelve synthetic checks. The keyword baseline passed six. TheNewHR passed all twelve."
    )
    print("PASS", shot.n, flush=True)
    b.close()
server.shutdown()
