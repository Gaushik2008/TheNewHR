# Coding sandbox

`thenewhr/sandbox.py` runs candidate code in a separate process for each execution.

## Languages

| Language | Runtime used | Status in this environment |
| --- | --- | --- |
| Python | `python3 -I` | Available, tested |
| JavaScript | `node --max-old-space-size=128` | Node available, tested |
| C | `gcc` | Compiler available |
| C++ | `g++` | Compiler available |
| Java | `javac` / `java` | Available |

Coding problems in the built-in bank are Python. The API rejects a submission whose language does not
match the problem's language.

## Limits and isolation

* Runs in a fresh temporary working directory; source is written to a file; no shell is used.
* `RLIMIT_CPU`, `RLIMIT_AS` (with extra virtual-address headroom for Node.js, whose heap is capped by V8),
  `RLIMIT_FSIZE` and wall-clock timeout (`THENEWHR_SANDBOX_TIMEOUT`, default 5 seconds; the interactive
  "Run" uses 3 seconds; grading uses the configured timeout).
* Output is captured and truncated; memory usage is measured with the runtime's peak RSS minus a
  baseline, and reported with runtime milliseconds.
* Network namespace isolation is attempted with `unshare -n`. On this host that is not permitted for an
  unprivileged process, so results report `network_isolated: false` together with the note
  "Network namespace isolation is not available on this host; production uses a container with network
  disabled." The UI and API surface this flag and note.
* Custom runs only execute the candidate's own custom input. Hidden test inputs and expected outputs are
  never sent to the candidate or used in custom runs.

## Grading

`CodingEvaluationAgent` runs the submitted code against public and hidden test cases. It stores a
`coding_submissions` row with language, status (`passed`, `failed`, `compile_error`, `runtime_error`,
`timeout`, `memory_exceeded`, etc.), tests passed/total, runtime and memory, plus compile output when
relevant. A failed or missing coding submission is shown to HR as evidence; it is not auto-rejected.
Candidates can run custom input and submit again while the exam session is active; the latest submission
counts.

## Production guidance

Process limits protect against accidental loops and memory blow-ups; they are not a hard security
boundary against hostile code. Deploy the sandbox in a dedicated container or microVM with `--network
none`, read-only root filesystem, a non-root user, seccomp/AppArmor profiles and cgroup limits. Keep the
database and secrets out of that container.
