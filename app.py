import json, os, re, sqlite3, smtplib, ssl, secrets
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import urlopen
from pathlib import Path
from contextlib import nullcontext
from fi.evals import evaluate
from sklearn.pipeline import make_pipeline
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

db = sqlite3.connect(os.getenv("THENEWHR_DB", "thenewhr.sqlite"))
db.execute("create table if not exists cases(id text primary key, data text)")
db.execute("create table if not exists busy(start text primary key)")
provider = None
if os.getenv("FI_API_KEY") and os.getenv("FI_SECRET_KEY"):
    from fi_instrumentation import register
    from fi_instrumentation.fi_types import ProjectType

    provider = register(project_name="TheNewHR", project_type=ProjectType.OBSERVE)


def span(name):
    return (
        provider.get_tracer("thenewhr").start_as_current_span(
            name, record_exception=False, set_status_on_exception=False
        )
        if provider
        else nullcontext()
    )


examples = {
    "Interview": [
        "schedule an interview",
        "book a meeting",
        "move my interview",
        "reschedule please",
        "new time",
        "change time",
        "invite to interview",
        "find another slot",
        "can we meet tomorrow",
    ],
    "Update": [
        "send a status update",
        "follow up",
        "what is the status",
        "still reviewing",
        "share progress",
        "application update",
        "any news",
    ],
    "Decline": [
        "reject application",
        "decline candidate",
        "send rejection",
        "not moving forward",
        "unsuccessful application",
        "close application",
    ],
}
model = make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), LogisticRegression(C=8)).fit(
    sum(examples.values(), []), [k for k, v in examples.items() for _ in v]
)
skills = "Python Java JavaScript TypeScript React SQL PostgreSQL Docker Kubernetes Git Linux AWS Node.js HTML CSS FastAPI Django Flask GraphQL Rust Go C++ C# Swift Kotlin Redis Azure Terraform MongoDB Excel Tableau Pandas PyTorch Figma GitHub REST".split()


def has(s, t):
    return bool(re.search(r"(?<!\w)" + re.escape(s) + r"(?!\w)", t, re.I))


def screen(d):
    wanted = [s for s in skills if has(s, d["jd"])]
    if not wanted:
        raise ValueError("No supported skills in the role. Try Python or React.")
    clean = []
    for i, l in enumerate(d["resume"].splitlines(), 1):
        if re.search(
            r"@|https?://|www\.|\b(name|age|gender|dob|male|female|born|years old|college|university|school|institute|iit|nit|education|pronouns|photo|ignore|instructions|award points|score)\b|\d{7}",
            l,
            re.I,
        ):
            continue
        if not re.match(
            r"^[\s•*-]*(built|created|developed|implemented|used|wrote|designed|tested|deployed|maintained|managed|worked|led|skills|technologies|automated|migrated|delivered|programmed|optimized|integrated|experience)\b",
            l,
            re.I,
        ):
            continue
        if re.search(
            r"\b(no|not|never|without|learning|beginner in|plan to|want to|unfamiliar|didn't|haven't|cannot|lack)\b",
            l,
            re.I,
        ):
            continue
        for field in ("name", "school"):
            if d.get(field, "").strip():
                if re.search(re.escape(d[field].strip()), l, flags=re.I):
                    l = ""
                    break
        clean.append((i, l.strip()))
    return [
        {"skill": s, "quote": next(([i, l] for i, l in clean if has(s, l)), None)}
        for s in wanted
    ]


def github(handle):
    if not isinstance(handle, str) or not re.fullmatch("[a-zA-Z0-9-]{1,39}", handle):
        raise ValueError("Enter a GitHub username.")
    with urlopen(
        "https://api.github.com/users/" + handle + "/repos?sort=pushed&per_page=100",
        timeout=6,
    ) as f:
        return [
            r["language"]
            for r in json.load(f)
            if not r["fork"] and r["owner"]["login"].lower() == handle.lower()
            and isinstance(r.get("language"), str)
        ]


def cases():
    return [
        json.loads(r[0])
        for r in db.execute("select data from cases order by rowid desc")
    ]


def save(c, event):
    c["events"].insert(0, datetime.now(timezone.utc).strftime("%H:%M UTC · ") + event)
    c["version"] += 1
    db.execute("insert or replace into cases values(?,?)", (c["id"], json.dumps(c)))


def slot(s):
    t = datetime.strptime(s, "%Y-%m-%dT%H:%M")
    if t <= datetime.now(timezone.utc).replace(tzinfo=None):
        raise ValueError("Choose a future time in UTC.")
    return t


def free(s, exclude=""):
    t = slot(s)
    busy = [r[0] for r in db.execute("select start from busy")] + [
        c["time"] for c in cases() if c["id"] != exclude and c["time"]
    ]
    return all(
        abs(t - datetime.fromisoformat(x)) >= timedelta(minutes=45) for x in busy
    )


def deliver(to, body):
    if not os.getenv("SMTP_HOST"):
        return "Local outbox"
    if not re.fullmatch(r"[\w.+-]+@[\w.-]+\.\w+", to):
        raise ValueError("One valid recipient required.")
    msg = EmailMessage()
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = to
    msg["Subject"] = "Your application update"
    msg.set_content(body)
    with smtplib.SMTP_SSL(
        os.environ["SMTP_HOST"],
        int(os.getenv("SMTP_PORT", "465")),
        timeout=10,
        context=ssl.create_default_context(),
    ) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(msg)
    return "Accepted by SMTP"


def run(d):
    if not isinstance(d, dict):
        raise ValueError("Expected a JSON object.")
    a = d.get("action")
    if a not in ("list", "screen", "busy", "clear", "delete", "verify", "plan", "approve"):
        raise ValueError("Unknown action.")
    with db, span("TheNewHR." + a):
        if a == "list":
            pass
        elif a == "screen":
            with span("Blind evidence extraction") as tr:
                rows = screen(d)
                for row in rows:
                    if row["quote"]:
                        i, line = row["quote"]
                        lines = d["resume"].splitlines()
                        if type(i) is not int or not 1 <= i <= len(lines):
                            row["quote"] = None
                            continue
                        original = lines[i - 1].strip()
                        if (
                            not evaluate(
                                "equals",
                                engine="local",
                                output=line,
                                expected_output=original,
                            ).passed
                            or line != original
                        ):
                            row["quote"] = None
                count = sum(bool(r["quote"]) for r in rows)
                if tr:
                    tr.set_attributes({"criteria": len(rows), "quoted": count})
            c = dict(
                id=secrets.token_hex(3).upper(),
                rows=rows,
                time="",
                draft=None,
                events=[],
                outbox=[],
                version=0,
                status="In review",
                source="Unchecked",
            )
            save(
                c, f"{count} of {len(rows)} requirements cited · Future AGI line check"
            )
        elif a == "busy":
            if not free(d["time"]):
                raise ValueError("Already occupied.")
            db.execute("insert into busy values(?)", (d["time"],))
        elif a == "clear":
            db.execute("delete from busy where start=?", (d["time"],))
        else:
            c = next((x for x in cases() if x["id"] == d["id"]), None)
            if not c or c["version"] != d["version"]:
                raise ValueError("Case changed. Refresh before continuing.")
            if a == "delete":
                db.execute("delete from cases where id=?", (c["id"],))
            elif a == "verify":
                with span("Check repository languages"):
                    demo = d["handle"] == "fixture:demo"
                    try:
                        langs = (
                            ["Python", "JavaScript"] if demo else github(d["handle"])
                        )
                        c["source"] = (
                            "Sample repositories"
                            if demo
                            else "GitHub · recent originals"
                        )
                    except (OSError, json.JSONDecodeError, KeyError, TypeError):
                        langs = []
                        c["source"] = "GitHub unavailable"
                    for r in c["rows"]:
                        r["signal"] = bool(r["quote"] and r["skill"].casefold() in {
                            lang.casefold() for lang in langs if isinstance(lang, str)
                        })
                        r["verification"] = "Public language signal" if r["signal"] else "Unverified"
                    save(c, c["source"] + " · coverage unchanged")
            elif a == "plan":
                with span("Classify request") as tr:
                    p = model.predict_proba([d["request"]])[0]
                    kind = (
                        model.classes_[p.argmax()].item()
                        if max(p) > 0.52
                        else "Clarify"
                    )
                    if tr:
                        tr.set_attribute("intent", kind)
                if kind == "Clarify":
                    raise ValueError(
                        "Unclear request. Try “schedule an interview” or “send a status update”."
                    )
                if c["status"] == "Closed":
                    raise ValueError("Case already closed.")
                t = ""
                if kind == "Interview":
                    t = d["time"]
                    with span("Calendar conflict check") as tr:
                        if not free(t, c["id"]):
                            if tr:
                                tr.set_attribute("conflict", True)
                            alt = slot(t)
                            while not free(alt.strftime("%Y-%m-%dT%H:%M"), c["id"]):
                                alt += timedelta(minutes=15)
                            raise ValueError(
                                "Calendar clash. Next opening at "
                                + str(alt)[:16]
                                + " UTC."
                            )
                body = {
                    "Interview": (
                        "Updated interview" if c["time"] else "Interview invitation"
                    )
                    + " for "
                    + t.replace("T", " ")
                    + " UTC (45 minutes). Please reply to confirm or suggest another time.",
                    "Update": "Your application is still under review. We will contact you about next steps.",
                    "Decline": "Thank you for your application. We have decided not to proceed with it. We appreciate your time.",
                }[kind]
                c["draft"] = dict(kind=kind, time=t, body=body)
                save(c, kind + " draft awaiting recruiter")
            elif a == "approve":
                m = c["draft"]
                if c["status"] == "Closed" or not m or d.get("confirm") != m["kind"]:
                    raise ValueError("Explicit approval required.")
                if m["time"] and not free(m["time"], c["id"]):
                    raise ValueError("Calendar changed. Choose a new time.")
                with span("Recruiter approved delivery"):
                    m["delivery"] = deliver(d.get("to", ""), m["body"])
                if m["kind"] == "Interview":
                    c.update(time=m["time"], status="Interview")
                if m["kind"] == "Decline":
                    c.update(time="", status="Closed")
                c["outbox"].insert(0, m)
                c["draft"] = None
                save(c, m["kind"] + " approved · " + m["delivery"])
            else:
                raise ValueError("Unknown action.")
        return dict(
            cases=cases(),
            busy=[x[0] for x in db.execute("select start from busy")],
            live=bool(os.getenv("SMTP_HOST")),
            trace=bool(provider),
        )


class Handler(BaseHTTPRequestHandler):
    def reply(self, data, kind="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(Path(__file__).with_name("index.html").read_bytes(), "text/html")

    def do_POST(self):
        if (
            self.headers.get("Host") != "127.0.0.1:8080"
            or self.headers.get("Origin") != "http://127.0.0.1:8080"
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.send_error(403)
        try:
            n = int(self.headers["Content-Length"])
            if not 0 < n <= 100000:
                raise ValueError("Input too long.")
            result = run(json.loads(self.rfile.read(n)))
        except ValueError as e:
            result = {"error": str(e)}
        except Exception:
            result = {"error": "Action failed. Check input and provider configuration."}
        self.reply(json.dumps(result).encode())


if __name__ == "__main__":
    try:
        HTTPServer(("127.0.0.1", 8080), Handler).serve_forever()
    finally:
        if provider:
            provider.shutdown()
