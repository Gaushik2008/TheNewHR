"""Question generation, independent verification and versioned question bank helpers."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

from .config import settings
from .sandbox import run_code
from .utils import dumps, normalise_text

ROLE_PROFILES: dict[str, dict] = {
    "software_developer": {
        "label": "Software Developer",
        "topics": ["Python", "SQL", "Docker", "Git", "Data structures", "REST APIs", "Testing"],
    },
    "frontend_developer": {
        "label": "Frontend Developer",
        "topics": ["React", "JavaScript", "TypeScript", "HTML/CSS", "Accessibility", "Web performance"],
    },
    "backend_developer": {
        "label": "Backend Developer",
        "topics": ["Python", "SQL", "REST APIs", "Docker", "Databases", "Authentication", "Caching"],
    },
    "full_stack_developer": {
        "label": "Full Stack Developer",
        "topics": ["React", "JavaScript", "Python", "SQL", "REST APIs", "Docker", "Testing"],
    },
    "ai_engineer": {
        "label": "AI Engineer",
        "topics": ["Python", "Machine Learning", "PyTorch", "Data Engineering", "Evaluation", "APIs"],
    },
    "data_analyst": {
        "label": "Data Analyst",
        "topics": ["SQL", "Excel", "Python", "Statistics", "Data visualisation", "Pandas"],
    },
    "data_scientist": {
        "label": "Data Scientist",
        "topics": ["Python", "Statistics", "Machine Learning", "Pandas", "SQL", "Experimentation"],
    },
    "devops_engineer": {
        "label": "DevOps Engineer",
        "topics": ["Docker", "Kubernetes", "Linux", "CI/CD", "Terraform", "AWS", "Monitoring"],
    },
    "cybersecurity_engineer": {
        "label": "Cybersecurity Engineer",
        "topics": ["Security", "Linux", "Networking", "Cryptography", "OAuth", "SIEM", "Threat modelling"],
    },
}

APTITUDE_TOPICS = ["percentages", "ratios", "time_speed_distance", "time_and_work", "averages", "interest", "series", "probability"]


def role_profile(role: str) -> dict:
    key = re.sub(r"[^a-z]+", "_", (role or "").lower()).strip("_")
    if key in ROLE_PROFILES:
        return ROLE_PROFILES[key]
    for k, v in ROLE_PROFILES.items():
        if k in key or key in k or v["label"].lower() in (role or "").lower():
            return v
    return ROLE_PROFILES["software_developer"]


def build_blueprint(campaign, kind: str) -> dict:
    cfg = campaign.config_json if hasattr(campaign, "config_json") else {}
    import json

    cfg = json.loads(campaign.config or "{}")
    section = cfg.get(kind, {}) if isinstance(cfg, dict) else {}
    profile = role_profile(campaign.job_title)
    if kind == "aptitude":
        count = int(section.get("question_count", 10))
        duration = int(section.get("duration_minutes", 45))
        return {
            "kind": "aptitude",
            "job_role": campaign.job_title,
            "topics": APTITUDE_TOPICS,
            "difficulty_distribution": {"easy": 0.3, "medium": 0.5, "hard": 0.2},
            "question_count": max(3, min(count, 40)),
            "duration_minutes": max(5, min(duration, 180)),
            "marks_per_question": float(section.get("marks_per_question", 1.0)),
            "negative_marking": float(section.get("negative_marking", 0.0)),
            "question_types": ["single_choice", "numerical"],
        }
    count = int(section.get("question_count", 8))
    duration = int(section.get("duration_minutes", 90))
    coding_count = 0 if settings.coding_disabled else int(section.get("coding_count", 2))
    return {
        "kind": "technical",
        "job_role": campaign.job_title,
        "role_profile": profile["label"],
        "topics": profile["topics"],
        "difficulty_distribution": {"easy": 0.25, "medium": 0.5, "hard": 0.25},
        "question_count": max(3, min(count, 30)),
        "coding_count": max(0, min(coding_count, 4)),
        "duration_minutes": max(10, min(duration, 240)),
        "marks_per_question": float(section.get("marks_per_question", 2.0)),
        "marks_per_coding": float(section.get("marks_per_coding", 10.0)),
        "negative_marking": float(section.get("negative_marking", 0.0)),
        "question_types": ["single_choice", "multiple_select", "numerical"] + (["coding"] if coding_count else []),
    }


# ---------------------------------------------------------------------------
# Deterministic aptitude generators
# ---------------------------------------------------------------------------

def _fmt(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _num_option_question(rng: random.Random, topic: str, difficulty: str, prompt: str, value: float,
                         params: dict) -> dict:
    correct = _fmt(value)
    distractors: list[str] = []  # a list: set order changes between runs, and a seeded paper must not
    candidates = [value + 1, value - 1, value * 2, value / 2 if value else 1, value + 5, value - 2]
    for c in candidates:
        text = _fmt(round(c, 2))
        if text != correct and text not in distractors and float(text or 0) >= 0:
            distractors.append(text)
        if len(distractors) >= 3:
            break
    options = [correct] + distractors[:3]
    rng.shuffle(options)
    return {
        "topic": topic,
        "difficulty": difficulty,
        "qtype": "single_choice",
        "text": prompt,
        "options": options,
        "answer": options.index(correct),
        "explanation": f"The correct value is {correct}.",
        "params": {**params, "expected_value": correct},
    }


def generate_aptitude_question(rng: random.Random, topic: str, difficulty: str) -> dict:
    if topic == "percentages":
        price = rng.randint(2, 40) * 100
        pct = rng.choice([10, 15, 20, 25] if difficulty == "easy" else [12, 18, 24, 35])
        value = price * pct / 100
        q = _num_option_question(
            rng, topic, difficulty,
            f"A product costs {price}. A discount of {pct}% is applied. What is the discount amount?",
            value, {"kind": "percentage", "price": price, "pct": pct},
        )
        q["text"] += " (in price units)"
        return q
    if topic == "ratios":
        a, b = rng.randint(2, 6), rng.randint(2, 6)
        if a == b:
            b += 1
        total = (a + b) * rng.randint(5, 20)
        value = total * a / (a + b)
        return _num_option_question(
            rng, topic, difficulty,
            f"{a + b} parts of a mixture are in the ratio {a}:{b} and the total is {total} units. What is the larger share?",
            total * max(a, b) / (a + b), {"kind": "ratio", "a": a, "b": b, "total": total},
        )
    if topic == "time_speed_distance":
        speed = rng.choice([30, 40, 50, 60, 80])
        hours = rng.choice([2, 3, 4, 5])
        value = speed * hours
        return _num_option_question(
            rng, topic, difficulty,
            f"A train travels at {speed} km/h for {hours} hours. What distance does it cover in km?",
            value, {"kind": "distance", "speed": speed, "hours": hours},
        )
    if topic == "time_and_work":
        a, b = rng.choice([(4, 6), (6, 12), (5, 20), (10, 15), (12, 24)])
        value = (a * b) / (a + b)
        return _num_option_question(
            rng, topic, difficulty,
            f"A worker completes a task in {a} days and another completes the same task in {b} days. "
            "Working together, how many days do they need?",
            value, {"kind": "work", "a": a, "b": b},
        )
    if topic == "averages":
        nums = [rng.randint(10, 60) for _ in range(rng.choice([3, 4, 5]))]
        value = sum(nums) / len(nums)
        if abs(value - round(value)) > 1e-9:
            nums[-1] += int(round(value) * len(nums) - sum(nums))
            value = sum(nums) / len(nums)
        return _num_option_question(
            rng, topic, difficulty,
            f"What is the average of these numbers: {', '.join(map(str, nums))}?",
            value, {"kind": "average", "nums": nums},
        )
    if topic == "interest":
        principal = rng.randint(1, 20) * 1000
        rate = rng.choice([4, 5, 6, 8, 10])
        years = rng.choice([2, 3, 4])
        value = principal * rate * years / 100
        return _num_option_question(
            rng, topic, difficulty,
            f"Find the simple interest on {principal} at {rate}% per year for {years} years.",
            value, {"kind": "interest", "principal": principal, "rate": rate, "years": years},
        )
    if topic == "series":
        start = rng.randint(2, 9)
        step = rng.choice([3, 4, 5, 6])
        seq = [start + step * i for i in range(4)]
        value = seq[-1] + step
        return _num_option_question(
            rng, topic, difficulty,
            f"Find the next number in the series: {', '.join(map(str, seq))}, ?",
            value, {"kind": "series", "start": start, "step": step, "count": 4},
        )
    # probability
    sides = rng.choice([6, 10])
    target = rng.randint(1, sides)
    value = round(1 / sides, 4)
    return _num_option_question(
        rng, topic, difficulty,
        f"A fair {sides}-sided die is rolled once. What is the probability of rolling {target}? (decimal, 4 places)",
        value, {"kind": "probability", "sides": sides, "target": target},
    )


def solve_aptitude(params: dict) -> float | None:
    """Independent solver used by the verifier to recalculate answers from parameters."""
    kind = params.get("kind")
    try:
        if kind == "percentage":
            return float(params["price"]) * float(params["pct"]) / 100
        if kind == "ratio":
            a, b, total = float(params["a"]), float(params["b"]), float(params["total"])
            return total * max(a, b) / (a + b)
        if kind == "distance":
            return float(params["speed"]) * float(params["hours"])
        if kind == "work":
            a, b = float(params["a"]), float(params["b"])
            return (a * b) / (a + b)
        if kind == "average":
            nums = [float(n) for n in params["nums"]]
            return sum(nums) / len(nums)
        if kind == "interest":
            return float(params["principal"]) * float(params["rate"]) * float(params["years"]) / 100
        if kind == "series":
            start, step, count = float(params["start"]), float(params["step"]), int(params["count"])
            return start + step * count
        if kind == "probability":
            return round(1 / float(params["sides"]), 4)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    return None


# ---------------------------------------------------------------------------
# Technical question bank and coding problems
# ---------------------------------------------------------------------------

TECHNICAL_BANK: list[dict] = [
    {"topic": "Python", "difficulty": "easy", "text": "Which Python structure stores an ordered, mutable sequence?", "options": ["tuple", "list", "set", "frozenset"], "answer": 1, "explanation": "A list is ordered and mutable."},
    {"topic": "Python", "difficulty": "medium", "text": "What does a Python context manager (the with statement) guarantee?", "options": ["Faster execution", "Cleanup runs on exit even after an error", "Automatic threading", "Immutable variables"], "answer": 1, "explanation": "The __exit__ method runs on normal and exceptional exit."},
    {"topic": "JavaScript", "difficulty": "easy", "text": "Which operator checks equality without type coercion in JavaScript?", "options": ["==", "===", "=", "!="], "answer": 1, "explanation": "=== compares value and type."},
    {"topic": "JavaScript", "difficulty": "medium", "text": "What does Array.prototype.map return?", "options": ["The original array", "A new array with transformed items", "A single value", "undefined"], "answer": 1, "explanation": "map returns a new array of the same length."},
    {"topic": "React", "difficulty": "easy", "text": "Which hook stores state in a function component?", "options": ["useEffect", "useState", "useMemo", "useRef"], "answer": 1, "explanation": "useState returns a state value and setter."},
    {"topic": "React", "difficulty": "medium", "text": "Why does a React list need stable keys?", "options": ["To style items", "To identify items across re-renders", "To sort the list", "To fetch data"], "answer": 1, "explanation": "Keys let React match elements between renders."},
    {"topic": "SQL", "difficulty": "easy", "text": "Which SQL clause filters grouped results?", "options": ["WHERE", "HAVING", "ORDER BY", "JOIN"], "answer": 1, "explanation": "HAVING filters after GROUP BY."},
    {"topic": "SQL", "difficulty": "medium", "text": "What does a LEFT JOIN return when there is no match on the right table?", "options": ["No row", "The left row with NULL right columns", "An error", "A duplicated left row"], "answer": 1, "explanation": "LEFT JOIN keeps all left rows and fills unmatched right columns with NULL."},
    {"topic": "SQL", "difficulty": "medium", "text": "Which index type best supports exact lookups on a unique email column?", "options": ["Full-text index", "Unique B-tree index", "No index", "Bitmap index only"], "answer": 1, "explanation": "A unique B-tree index enforces and speeds up exact lookup."},
    {"topic": "Docker", "difficulty": "easy", "text": "What does a Dockerfile FROM instruction define?", "options": ["The exposed port", "The base image", "The working directory", "The entrypoint command"], "answer": 1, "explanation": "FROM selects the base image."},
    {"topic": "Docker", "difficulty": "medium", "text": "Why use a multi-stage Docker build?", "options": ["To run tests in production", "To keep build tools out of the final image", "To avoid containers", "To store secrets in layers"], "answer": 1, "explanation": "Multi-stage builds copy only needed artefacts into the final image."},
    {"topic": "Git", "difficulty": "easy", "text": "Which Git command creates a new branch and switches to it?", "options": ["git merge", "git checkout -b", "git rebase", "git clone"], "answer": 1, "explanation": "git checkout -b creates and switches (or git switch -c)."},
    {"topic": "Git", "difficulty": "medium", "text": "What does git rebase do?", "options": ["Deletes history", "Replays commits on top of another base", "Merges repositories", "Creates a tag"], "answer": 1, "explanation": "Rebase reapplies commits on a new base."},
    {"topic": "REST APIs", "difficulty": "easy", "text": "Which HTTP status code means a resource was created?", "options": ["200", "201", "204", "400"], "answer": 1, "explanation": "201 Created."},
    {"topic": "REST APIs", "difficulty": "medium", "text": "Which method is idempotent by HTTP semantics?", "options": ["POST", "PUT", "PATCH always", "CONNECT"], "answer": 1, "explanation": "PUT is defined as idempotent."},
    {"topic": "Testing", "difficulty": "easy", "text": "What is a unit test?", "options": ["A test of the whole system", "A test of a small isolated unit", "A manual check", "A load test"], "answer": 1, "explanation": "Unit tests isolate one unit of behaviour."},
    {"topic": "Data structures", "difficulty": "medium", "text": "What is the average time complexity of a hash table lookup?", "options": ["O(n)", "O(log n)", "O(1)", "O(n log n)"], "answer": 2, "explanation": "Average hash lookup is constant time."},
    {"topic": "Data structures", "difficulty": "easy", "text": "Which structure follows last-in, first-out order?", "options": ["Queue", "Stack", "Heap", "Graph"], "answer": 1, "explanation": "A stack is LIFO."},
    {"topic": "Linux", "difficulty": "easy", "text": "Which command shows running processes?", "options": ["ls", "ps", "cd", "chmod"], "answer": 1, "explanation": "ps lists processes."},
    {"topic": "Linux", "difficulty": "medium", "text": "What does chmod 600 on a secret file allow?", "options": ["Everyone reads it", "Owner reads and writes only", "Everyone executes it", "Group writes only"], "answer": 1, "explanation": "600 grants read/write to owner only."},
    {"topic": "Kubernetes", "difficulty": "easy", "text": "What is a Kubernetes Pod?", "options": ["A physical server", "The smallest deployable unit with one or more containers", "A database", "A network policy"], "answer": 1, "explanation": "A Pod wraps containers that share network and storage."},
    {"topic": "Kubernetes", "difficulty": "medium", "text": "Which object restarts pods to match a desired replica count?", "options": ["ConfigMap", "Deployment", "Service", "Ingress"], "answer": 1, "explanation": "A Deployment manages replica sets."},
    {"topic": "CI/CD", "difficulty": "medium", "text": "Why run tests in CI before deployment?", "options": ["To increase build size", "To catch regressions before release", "To remove version control", "To skip code review"], "answer": 1, "explanation": "CI gates reduce regression risk."},
    {"topic": "Machine Learning", "difficulty": "medium", "text": "Why split data into train and held-out test sets?", "options": ["To make training slower", "To estimate generalisation on unseen data", "To increase labels", "To avoid features"], "answer": 1, "explanation": "A held-out set gives an unbiased performance estimate."},
    {"topic": "Evaluation", "difficulty": "medium", "text": "Which metric measures precision on a binary classifier?", "options": ["True positives / (true positives + false positives)", "True positives / all samples", "False negatives / true positives", "Total errors"], "answer": 0, "explanation": "Precision = TP / (TP + FP)."},
    {"topic": "Machine Learning", "difficulty": "easy", "text": "What is overfitting?", "options": ["Low training error and poor unseen-data performance", "High bias only", "A data entry error", "Fast training"], "answer": 0, "explanation": "The model memorises training noise."},
    {"topic": "Security", "difficulty": "easy", "text": "What does password hashing protect?", "options": ["Network speed", "Stored passwords if the database leaks", "CSS styles", "Disk size"], "answer": 1, "explanation": "Hashing makes stored passwords hard to reverse."},
    {"topic": "Security", "difficulty": "medium", "text": "Which practice reduces SQL injection?", "options": ["String concatenation", "Parameterised queries", "Disabling logs", "Client-side validation only"], "answer": 1, "explanation": "Parameterised queries separate code from data."},
    {"topic": "Authentication", "difficulty": "medium", "text": "What is a short-lived signed token used for session auth?", "options": ["JWT", "CSV", "HTML", "YAML"], "answer": 0, "explanation": "JSON Web Tokens carry signed claims."},
    {"topic": "Caching", "difficulty": "medium", "text": "What is a cache invalidation risk?", "options": ["Serving stale data", "Using too little RAM", "Slow writes only", "No risk"], "answer": 0, "explanation": "Entries can outlive the source data."},
    {"topic": "Statistics", "difficulty": "easy", "text": "Which measure is the middle value of sorted data?", "options": ["Mean", "Median", "Mode", "Range"], "answer": 1, "explanation": "The median is the middle value."},
    {"topic": "Statistics", "difficulty": "medium", "text": "What does a correlation of 0.9 between two variables show?", "options": ["Causation", "Strong positive association, not causation", "No relationship", "A measurement error"], "answer": 1, "explanation": "Correlation does not establish causation."},
    {"topic": "Pandas", "difficulty": "easy", "text": "Which pandas method returns the first rows of a DataFrame?", "options": ["head()", "tail()", "describe()", "drop()"], "answer": 0, "explanation": "head() returns the first rows."},
    {"topic": "Data visualisation", "difficulty": "easy", "text": "Which chart best shows a trend over time?", "options": ["Pie chart", "Line chart", "Word cloud", "Treemap only"], "answer": 1, "explanation": "A line chart shows change over time."},
    {"topic": "Accessibility", "difficulty": "medium", "text": "What contrast ratio does WCAG 2.2 AA require for normal text?", "options": ["2:1", "3:1", "4.5:1", "8:1"], "answer": 2, "explanation": "Normal text needs 4.5:1."},
    {"topic": "Web performance", "difficulty": "medium", "text": "Which metric measures visual stability?", "options": ["CLS", "TTFB", "DNS", "CPU"], "answer": 0, "explanation": "Cumulative Layout Shift."},
    {"topic": "Threat modelling", "difficulty": "medium", "text": "What does STRIDE describe?", "options": ["A database schema", "Categories of security threats", "A test framework", "A CI server"], "answer": 1, "explanation": "STRIDE categorises threat types."},
    {"topic": "Monitoring", "difficulty": "medium", "text": "Why add request IDs to logs?", "options": ["To trace a request across services", "To compress logs", "To encrypt logs", "To remove timestamps"], "answer": 0, "explanation": "Correlation IDs tie events together."},
]

CODING_PROBLEMS: list[dict] = [
    {
        "topic": "Python", "difficulty": "medium", "text": "Sum of even numbers",
        "prompt": (
            "Read a line of space-separated integers and print the sum of the even numbers.\n"
            "Input: one line of integers. Output: one integer."
        ),
        "starter_code": "import sys\n\nnums = list(map(int, sys.stdin.read().split()))\n# print the sum of even numbers\n",
        "reference_code": "import sys\nnums = list(map(int, sys.stdin.read().split()))\nprint(sum(n for n in nums if n % 2 == 0))\n",
        "cases": [
            {"input": "1 2 3 4 5", "expected": "6", "hidden": False},
            {"input": "-2 7 8", "expected": "6", "hidden": False},
            {"input": "1 3 5", "expected": "0", "hidden": True},
            {"input": "10 11 12 13 14", "expected": "36", "hidden": True},
        ],
    },
    {
        "topic": "Python", "difficulty": "medium", "text": "Reverse words",
        "prompt": (
            "Read a line of words and print the words in reverse order separated by single spaces.\n"
            "Input: one line of words. Output: reversed words."
        ),
        "starter_code": "import sys\n\nwords = sys.stdin.read().split()\n# print reversed words\n",
        "reference_code": "import sys\nwords = sys.stdin.read().split()\nprint(' '.join(reversed(words)))\n",
        "cases": [
            {"input": "hello world", "expected": "world hello", "hidden": False},
            {"input": "the new hr platform", "expected": "platform hr new the", "hidden": False},
            {"input": "solo", "expected": "solo", "hidden": True},
            {"input": "a b c d", "expected": "d c b a", "hidden": True},
        ],
    },
    {
        "topic": "Python", "difficulty": "easy", "text": "Count vowels",
        "prompt": "Read a line of text and print how many vowels (a, e, i, o, u) it contains, case-insensitive.\nInput: one line. Output: one integer.",
        "starter_code": "import sys\n\ntext = sys.stdin.read().strip()\n# print the vowel count\n",
        "reference_code": "import sys\ntext = sys.stdin.read().strip().lower()\nprint(sum(1 for c in text if c in 'aeiou'))\n",
        "cases": [
            {"input": "hello", "expected": "2", "hidden": False},
            {"input": "AEIOU xyz", "expected": "5", "hidden": False},
            {"input": "rhythm", "expected": "0", "hidden": True},
            {"input": "TheNewHR", "expected": "2", "hidden": True},
        ],
    },
]


TECHNICAL_BANK += [
    {"topic": "SQL", "difficulty": "medium", "text": "Which SQL clause filters groups after aggregation?", "options": ["WHERE", "HAVING", "ORDER BY", "LIMIT"], "answer": 1, "explanation": "HAVING filters aggregated groups; WHERE filters rows before grouping."},
    {"topic": "SQL", "difficulty": "medium", "text": "Which join returns matched rows plus unmatched rows from both tables?", "options": ["INNER JOIN", "FULL OUTER JOIN", "CROSS JOIN", "LEFT JOIN"], "answer": 1, "explanation": "A full outer join keeps unmatched rows from both sides."},
    {"topic": "React", "difficulty": "medium", "text": "Which React hook synchronizes a component with an external system after render?", "options": ["useState", "useMemo", "useEffect", "useContext"], "answer": 2, "explanation": "useEffect runs side effects after render and can clean them up."},
    {"topic": "React", "difficulty": "easy", "text": "Why does React ask for a stable key on list items?", "options": ["To style items", "To identify items during reconciliation", "To sort items automatically", "To cache API responses"], "answer": 1, "explanation": "Keys give list children a stable identity across renders."},
    {"topic": "Accessibility", "difficulty": "easy", "text": "Which attribute gives an image an accessible text alternative?", "options": ["title", "alt", "aria-hidden", "role"], "answer": 1, "explanation": "The alt attribute is the text alternative for an image."},
    {"topic": "TypeScript", "difficulty": "easy", "text": "Which TypeScript type allows a string or null?", "options": ["string & null", "string | null", "string[]", "any[]"], "answer": 1, "explanation": "A union type string | null allows either value."},
    {"topic": "Docker", "difficulty": "easy", "text": "Which Dockerfile instruction copies files into the image?", "options": ["RUN", "COPY", "CMD", "EXPOSE"], "answer": 1, "explanation": "COPY adds files from the build context into the image."},
    {"topic": "Docker", "difficulty": "easy", "text": "Which docker run flag publishes a container port to the host?", "options": ["-v", "-p", "-e", "--rm"], "answer": 1, "explanation": "-p maps host and container ports."},
    {"topic": "Kubernetes", "difficulty": "medium", "text": "Which object gives a stable network identity to a set of pods?", "options": ["Deployment", "Service", "ConfigMap", "Namespace"], "answer": 1, "explanation": "A Service exposes a stable virtual address for selected pods."},
    {"topic": "Kubernetes", "difficulty": "medium", "text": "Which probe decides whether a container may receive traffic?", "options": ["livenessProbe", "readinessProbe", "startupProbe", "preStop"], "answer": 1, "explanation": "A readiness probe gates traffic until the container is ready."},
    {"topic": "Linux", "difficulty": "medium", "text": "Which signal requests graceful termination by default?", "options": ["SIGKILL", "SIGTERM", "SIGHUP", "SIGSTOP"], "answer": 1, "explanation": "SIGTERM asks a process to terminate and can be handled."},
    {"topic": "Networking", "difficulty": "easy", "text": "Which TCP port does HTTPS use by default?", "options": ["80", "443", "22", "8080"], "answer": 1, "explanation": "HTTPS uses TCP port 443 by default."},
    {"topic": "Security", "difficulty": "medium", "text": "How should passwords be stored?", "options": ["Plain text", "Reversible encryption only", "Salted, slow password hashes", "Base64 encoding"], "answer": 2, "explanation": "Salted slow hashes such as Argon2 resist cracking and rainbow tables."},
    {"topic": "OAuth", "difficulty": "medium", "text": "What does an OAuth access token grant?", "options": ["The user's password", "Limited scoped access", "Database root access", "Permanent admin rights"], "answer": 1, "explanation": "Access tokens grant scoped, time-limited access."},
    {"topic": "Authentication", "difficulty": "easy", "text": "Which HTTP status means valid credentials are missing or wrong?", "options": ["403", "401", "404", "500"], "answer": 1, "explanation": "401 Unauthorized means authentication is required or failed."},
    {"topic": "Caching", "difficulty": "medium", "text": "Which response header controls cache lifetime?", "options": ["Content-Length", "Cache-Control", "Accept", "Host"], "answer": 1, "explanation": "Cache-Control sets freshness and revalidation rules."},
    {"topic": "Testing", "difficulty": "easy", "text": "Which test checks one function in isolation?", "options": ["End-to-end test", "Unit test", "Load test", "Smoke test"], "answer": 1, "explanation": "A unit test exercises a small unit without external systems."},
    {"topic": "Data structures", "difficulty": "easy", "text": "Which structure gives average O(1) lookup by key?", "options": ["Sorted list", "Hash table", "Linked list", "Binary tree"], "answer": 1, "explanation": "A hash table gives average constant-time key lookup."},
    {"topic": "Git", "difficulty": "easy", "text": "Which command records staged changes in the local repository?", "options": ["git add", "git commit", "git push", "git fetch"], "answer": 1, "explanation": "git commit creates a commit from the staged snapshot."},
    {"topic": "REST APIs", "difficulty": "medium", "text": "Which HTTP method is idempotent and replaces a resource?", "options": ["POST", "PUT", "PATCH", "CONNECT"], "answer": 1, "explanation": "PUT replaces a resource and repeated calls have the same effect."},
    {"topic": "Statistics", "difficulty": "easy", "text": "Which measure of centre is robust to outliers?", "options": ["Mean", "Median", "Variance", "Range"], "answer": 1, "explanation": "The median is less affected by extreme values than the mean."},
    {"topic": "Machine Learning", "difficulty": "medium", "text": "Which split helps detect overfitting?", "options": ["Training set only", "Held-out validation or test set", "Duplicate training rows", "Feature scaling"], "answer": 1, "explanation": "Held-out data measures generalisation rather than memorisation."},
]

CODING_PROBLEMS += [
    {
        "topic": "Python", "difficulty": "medium", "text": "Maximum subarray sum",
        "prompt": "Read a line of space-separated integers and print the maximum sum of a non-empty contiguous subarray.\nInput: one line of integers. Output: one integer.",
        "starter_code": "import sys\nnums = list(map(int, sys.stdin.read().split()))\n# print the maximum subarray sum\n",
        "reference_code": "import sys\nnums = list(map(int, sys.stdin.read().split()))\nbest = cur = nums[0]\nfor n in nums[1:]:\n    cur = max(n, cur + n)\n    best = max(best, cur)\nprint(best)\n",
        "cases": [
            {"input": "-2 1 -3 4 -1 2 1 -5 4", "expected": "6", "hidden": False},
            {"input": "1 2 3", "expected": "6", "hidden": False},
            {"input": "-5", "expected": "-5", "hidden": True},
            {"input": "-3 -1 -7", "expected": "-1", "hidden": True},
        ],
    },
    {
        "topic": "Python", "difficulty": "easy", "text": "Palindrome check",
        "prompt": "Read one line and print true when it is a palindrome ignoring case and non-alphanumeric characters, otherwise false.\nInput: one line. Output: true or false.",
        "starter_code": "import sys\ntext = sys.stdin.read().strip()\n# print true or false\n",
        "reference_code": "import sys\ns = ''.join(c.lower() for c in sys.stdin.read() if c.isalnum())\nprint('true' if s == s[::-1] else 'false')\n",
        "cases": [
            {"input": "A man, a plan, a canal: Panama", "expected": "true", "hidden": False},
            {"input": "hello", "expected": "false", "hidden": False},
            {"input": "No 'x' in Nixon", "expected": "true", "hidden": True},
            {"input": "", "expected": "true", "hidden": True},
        ],
    },
    {
        "topic": "Python", "difficulty": "medium", "text": "Balanced brackets",
        "prompt": "Read one line of brackets ()[]{} and print yes when every bracket is balanced, otherwise no.\nInput: one line. Output: yes or no.",
        "starter_code": "import sys\ntext = sys.stdin.read().strip()\n# print yes or no\n",
        "reference_code": "import sys\ns = sys.stdin.read().strip()\npairs = {')': '(', ']': '[', '}': '{'}\nstack = []\nok = True\nfor c in s:\n    if c in '([{':\n        stack.append(c)\n    elif c in pairs:\n        if not stack or stack.pop() != pairs[c]:\n            ok = False\n            break\nprint('yes' if ok and not stack else 'no')\n",
        "cases": [
            {"input": "([]{})", "expected": "yes", "hidden": False},
            {"input": "([)]", "expected": "no", "hidden": False},
            {"input": "(((", "expected": "no", "hidden": True},
            {"input": "", "expected": "yes", "hidden": True},
        ],
    },
    {
        "topic": "Python", "difficulty": "medium", "text": "Second largest distinct value",
        "prompt": "Read a line of integers and print the second largest distinct value, or none when it does not exist.\nInput: one line of integers. Output: one integer or none.",
        "starter_code": "import sys\nnums = list(map(int, sys.stdin.read().split()))\n# print the second largest distinct value\n",
        "reference_code": "import sys\nnums = sorted(set(map(int, sys.stdin.read().split())), reverse=True)\nprint(nums[1] if len(nums) > 1 else 'none')\n",
        "cases": [
            {"input": "5 1 9 9 3", "expected": "5", "hidden": False},
            {"input": "4 4 4", "expected": "none", "hidden": False},
            {"input": "-1", "expected": "none", "hidden": True},
            {"input": "10 9 8", "expected": "9", "hidden": True},
        ],
    },
    {
        "topic": "Python", "difficulty": "medium", "text": "Anagram check",
        "prompt": "Read two lines of text and print yes when they are anagrams ignoring case and spaces, otherwise no.\nInput: two lines. Output: yes or no.",
        "starter_code": "import sys\nlines = sys.stdin.read().splitlines()\n# print yes or no\n",
        "reference_code": "import sys\nlines = sys.stdin.read().splitlines()\na, b = lines[0] if lines else '', lines[1] if len(lines) > 1 else ''\nkey = lambda s: sorted(c.lower() for c in s if not c.isspace())\nprint('yes' if key(a) == key(b) else 'no')\n",
        "cases": [
            {"input": "Listen\nSilent", "expected": "yes", "hidden": False},
            {"input": "abc\nabd", "expected": "no", "hidden": False},
            {"input": "Dormitory\ndirty room", "expected": "yes", "hidden": True},
            {"input": "a\nb", "expected": "no", "hidden": True},
        ],
    },
]


@dataclass
class GeneratedPaper:
    blueprint: dict
    questions: list[dict] = field(default_factory=list)


def _difficulty_sequence(blueprint: dict, rng: random.Random) -> list[str]:
    dist = blueprint.get("difficulty_distribution", {"easy": 0.3, "medium": 0.5, "hard": 0.2})
    count = blueprint["question_count"]
    seq = []
    for level in ("easy", "medium", "hard"):
        seq.extend([level] * int(round(dist.get(level, 0.0) * count)))
    while len(seq) < count:
        seq.append("medium")
    seq = seq[:count]
    rng.shuffle(seq)
    return seq


def generate_paper(blueprint: dict, seed: str, *, inject_fault: bool = False) -> GeneratedPaper:
    """Generate questions that follow the blueprint. Optional labelled fault for the self-correction demo."""
    rng = random.Random(seed)
    paper = GeneratedPaper(blueprint=blueprint)
    kind = blueprint["kind"]
    if kind == "aptitude":
        topics = blueprint["topics"]
        used_signatures: set[tuple] = set()
        for i, difficulty in enumerate(_difficulty_sequence(blueprint, rng)):
            topic = topics[i % len(topics)]
            q = None
            for _attempt in range(30):
                candidate = generate_aptitude_question(rng, topic, difficulty)
                params = {k: v for k, v in (candidate.get("params") or {}).items() if k != "expected_value"}
                signature = (topic, dumps(sorted(params.items())))
                if signature not in used_signatures:
                    used_signatures.add(signature)
                    q = candidate
                    break
            if q is None:
                q = candidate
            q["marks"] = blueprint.get("marks_per_question", 1.0)
            q["negative_marks"] = blueprint.get("negative_marking", 0.0)
            q["generation"] = {"generator": "aptitude_v1", "topic": topic, "seed": seed}
            paper.questions.append(q)
        if inject_fault and paper.questions:
            # Clearly labelled adversarial fixture: one answer key is deliberately wrong.
            faulty = paper.questions[0]
            correct = faulty["answer"]
            faulty["answer"] = next(i for i in range(len(faulty["options"])) if i != correct)
            faulty["validation_fault"] = "injected_wrong_answer_key"
        return paper

    # Technical paper
    profile = role_profile(blueprint.get("job_role", ""))
    topics = blueprint["topics"] or profile["topics"]
    count = blueprint["question_count"]
    coding_count = blueprint.get("coding_count", 0)
    mcq_count = max(0, count - coding_count)
    selected: list[dict] = []
    banks = [q for q in TECHNICAL_BANK if q["topic"] in topics] or TECHNICAL_BANK
    rng.shuffle(banks)
    seen_topics: set[str] = set()
    for q in banks:
        if len(selected) >= mcq_count:
            break
        if q["text"] in {s["text"] for s in selected}:
            continue
        seen_topics.add(q["topic"])
        item = dict(q)
        item["qtype"] = "single_choice"
        item["marks"] = blueprint.get("marks_per_question", 2.0)
        item["negative_marks"] = blueprint.get("negative_marking", 0.0)
        item["generation"] = {"generator": "technical_bank_v1", "seed": seed}
        selected.append(item)
    for q in banks:
        if len(selected) >= mcq_count:
            break
        if q["text"] not in {s["text"] for s in selected}:
            item = dict(q)
            item["qtype"] = "single_choice"
            item["marks"] = blueprint.get("marks_per_question", 2.0)
            item["negative_marks"] = blueprint.get("negative_marking", 0.0)
            item["generation"] = {"generator": "technical_bank_v1", "seed": seed}
            selected.append(item)
    coding_pool = list(CODING_PROBLEMS)
    rng.shuffle(coding_pool)
    used_prompts = {s["text"] for s in selected}
    for problem in coding_pool:
        if len([s for s in selected if s["qtype"] == "coding"]) >= coding_count:
            break
        if problem["prompt"] in used_prompts:
            continue
        used_prompts.add(problem["prompt"])
        selected.append(
            {
                "topic": problem["topic"],
                "difficulty": problem["difficulty"],
                "qtype": "coding",
                "text": problem["prompt"],
                "title": problem["text"],
                "options": [],
                "answer": None,
                "explanation": "Graded by executing public and hidden test cases in an isolated sandbox.",
                "starter_code": problem["starter_code"],
                "reference_code": problem["reference_code"],
                "language": "python",
                "cases": problem["cases"],
                "marks": blueprint.get("marks_per_coding", 10.0),
                "negative_marks": 0.0,
                "generation": {"generator": "coding_bank_v1", "seed": seed},
            }
        )
    paper.questions = selected
    return paper


def _jaccard(a: str, b: str) -> float:
    ta = set(re.findall(r"[a-z0-9]+", a.lower()))
    tb = set(re.findall(r"[a-z0-9]+", b.lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _param_signature(q: dict) -> str:
    params = dict(q.get("params") or {})
    params.pop("expected_value", None)
    return dumps(sorted(params.items()))


def validate_question(q: dict, existing: list[dict] | None = None) -> dict:
    """Independent verification of one generated question.

    ``existing`` is the list of the other question specifications in the paper.
    Two questions are duplicates when the normalised text is equal, or when the
    text is near-identical and the parameters (or static content) are identical.
    Parametric questions that reuse a template with different numbers are
    distinct equivalent variants, not duplicates.
    """
    issues: list[str] = []
    checks: dict = {}
    text = str(q.get("text") or "").strip()
    qtype = q.get("qtype", "single_choice")
    options = q.get("options") or []
    if len(text) < 10:
        issues.append("Question text is too short or missing.")
    checks["text_length"] = len(text)
    if qtype in {"single_choice", "multiple_select"}:
        if not isinstance(options, list) or len(options) < 2:
            issues.append("Choice question needs at least two options.")
        if len(set(map(str, options))) != len(options):
            issues.append("Duplicate options detected.")
        answer = q.get("answer")
        if qtype == "single_choice":
            if not isinstance(answer, int) or isinstance(answer, bool) or not 0 <= answer < len(options):
                issues.append("Answer key is missing or out of range.")
        elif qtype == "multiple_select":
            if not isinstance(answer, list) or not answer or any(
                not isinstance(a, int) or not 0 <= a < len(options) for a in answer
            ):
                issues.append("Multiple-select answer key is invalid.")
    elif qtype == "numerical":
        raw = q.get("answer")
        try:
            float(raw)
        except (TypeError, ValueError):
            issues.append("Numerical answer key is not a number.")
    elif qtype == "coding":
        if not q.get("reference_code"):
            issues.append("Coding problem has no reference solution.")
    if q.get("marks") is None or float(q.get("marks", 0)) <= 0:
        issues.append("Marks must be positive.")

    # Duplicate check against the other questions in the paper.
    if existing:
        existing_specs = [e for e in existing if isinstance(e, dict)]
        texts = [e.get("text", "") for e in existing_specs] if existing_specs else [str(e) for e in existing]
        worst = max((_jaccard(text, other) for other in texts if normalise_text(other) != normalise_text(text)), default=0.0)
        checks["max_similarity"] = round(worst, 3)
        exact_text_duplicate = any(normalise_text(t) == normalise_text(text) for t in texts)
        same_param_near = any(
            e.get("text", "") != text
            and _jaccard(text, e.get("text", "")) >= 0.85
            and (_param_signature(e) == _param_signature(q))
            for e in existing_specs
        )
        if exact_text_duplicate or same_param_near:
            issues.append("Question is a duplicate of another question in the paper.")

    # Independent recalculation for parametric aptitude questions.
    params = q.get("params") or {}
    if params and q.get("qtype") in {"single_choice", "numerical"}:
        expected = solve_aptitude(params)
        checks["recalculated_answer"] = None if expected is None else _fmt(expected)
        if expected is None:
            issues.append("Question parameters could not be independently solved.")
        else:
            expected_text = _fmt(expected)
            answer = q.get("answer")
            if q.get("qtype") == "single_choice":
                chosen = options[answer] if isinstance(answer, int) and 0 <= answer < len(options) else None
                checks["answer_key_value"] = chosen
                if _fmt(float(chosen)) != expected_text if _is_number(chosen) else chosen != expected_text:
                    issues.append(
                        f"Answer key does not match the independently recalculated answer ({expected_text})."
                    )
                if sum(1 for o in options if _is_number(o) and _fmt(float(o)) == expected_text) != 1:
                    issues.append("Correct answer must appear in exactly one option.")
            else:
                checks["answer_key_value"] = str(answer)
                try:
                    if abs(float(answer) - expected) > 1e-6:
                        issues.append(
                            f"Answer key does not match the independently recalculated answer ({expected_text})."
                        )
                except (TypeError, ValueError):
                    issues.append("Numerical answer key is not comparable to the recalculated value.")

    # Execute coding reference solution against all test cases.
    if qtype == "coding":
        cases = q.get("cases") or []
        if not cases:
            issues.append("Coding problem has no test cases.")
        else:
            passed = 0
            for case in cases:
                run = run_code("python", q.get("reference_code", ""), stdin=case.get("input", ""), timeout=3)
                if run.status == "ok" and run.stdout.strip() == str(case.get("expected", "")).strip():
                    passed += 1
            checks["reference_tests_passed"] = passed
            checks["reference_tests_total"] = len(cases)
            if passed != len(cases):
                issues.append(f"Reference solution passed {passed} of {len(cases)} test cases.")
    checks["duplicate_options"] = len(set(map(str, options))) != len(options) if options else False
    return {"valid": not issues, "issues": issues, "checks": checks}


def _is_number(value) -> bool:
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


def make_future_agi_check(q: dict) -> dict | None:
    """Deterministic Future AGI local evaluation of the answer key (no cloud calls)."""
    from .evaluation import evaluate_equals

    params = q.get("params") or {}
    if not params or q.get("qtype") not in {"single_choice", "numerical"}:
        return None
    expected = solve_aptitude(params)
    if expected is None:
        return None
    expected_text = _fmt(expected)
    answer = q.get("answer")
    options = q.get("options") or []
    if q.get("qtype") == "single_choice":
        output = str(options[answer]) if isinstance(answer, int) and 0 <= answer < len(options) else ""
    else:
        output = _fmt(float(answer)) if _is_number(answer) else ""
    return evaluate_equals(output, expected_text)
