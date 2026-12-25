import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
const CodeEditor = React.lazy(() => import('./CodeEditor'));
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, formatDate, formatTime, get, label, post, put } from './api';
import { Badge, Card, Empty, ErrorBox, Field, KeyValue, Loading, Modal, Notice, StatusBadge, useToast } from './ui';

function PortalShell({ me, children, navigate, onLogout, title }: { me: any; children: React.ReactNode; navigate: (p: string) => void; onLogout?: () => void; title?: string }) {
  return (
    <div className="min-h-screen">
      <header className="border-b border-neutral-200 bg-white">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-3 px-4 py-3">
          <a className="flex items-center gap-2" href="#/portal">
            <span className="inline-block h-5 w-5 rounded-sm bg-blue-700" aria-hidden="true" />
            <span className="text-[15px] font-semibold tracking-tight">TheNewHR</span>
            <span className="text-[12px] text-neutral-500">Candidate Portal</span>
          </a>
          <div className="ml-auto flex items-center gap-2 text-[12.5px]">
            {me && <span className="text-neutral-600">{me.name}</span>}
            {onLogout && <button className="btn" onClick={onLogout}>Sign out</button>}
          </div>
          {title && <div className="w-full text-[12px] text-neutral-500">{title}</div>}
        </div>
      </header>
      <main className="mx-auto max-w-5xl px-4 py-6">{children}</main>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Public openings & application
// ---------------------------------------------------------------------------

export function PublicOpenings({ me, navigate, onLogout }: { me?: any; navigate: (p: string) => void; onLogout?: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({ queryKey: ['portal-openings'], queryFn: () => get('/portal/openings') });
  const [selected, setSelected] = useState<any>(null);
  const [form, setForm] = useState({ name: '', email: '', phone: '', institution: '', accommodations: '', github_handle: '', resume_text: '' });
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [formError, setFormError] = useState('');

  function openApply(opening: any) {
    setSelected(opening); setResult(null); setFormError(''); setFile(null);
    const stored = localStorage.getItem('thenewhr_candidate_email') || '';
    setForm({ name: '', email: stored, phone: '', institution: '', accommodations: '', github_handle: '', resume_text: '' });
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setFormError('');
    try {
      const fd = new FormData();
      fd.set('campaign_id', selected.id);
      Object.entries(form).forEach(([k, v]) => fd.set(k, v));
      if (file) fd.set('resume', file);
      const res = await api('/portal/applications', { method: 'POST', form: fd });
      localStorage.setItem('thenewhr_candidate_email', form.email);
      setResult(res);
      toast(`Application received. Your reference is ${res.reference}.`);
      qc.invalidateQueries();
    } catch (err: any) { setFormError(err.message || 'The application could not be submitted.'); } finally { setBusy(false); }
  }

  return (
    <PortalShell me={me} onLogout={onLogout} navigate={navigate}>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Open roles</h1>
          <p className="mt-0.5 text-[13px] text-neutral-600">Apply with your résumé. You receive an acknowledgement and a reference by email. No account or password is needed.</p>
        </div>
        {!me && <a className="btn" href="#/login">Candidate sign in</a>}
        {me?.kind === 'candidate' && <a className="btn" href="#/portal">My dashboard</a>}
      </div>
      {error && <ErrorBox message={(error as Error).message} />}
      {isLoading ? <Loading /> : (data?.openings || []).length === 0 ? (
        <Empty title="No open roles right now">A role appears here while a campaign is accepting applications.</Empty>
      ) : (
        <div className="grid gap-3">
          {data.openings.map((o: any) => (
            <Card key={o.id} title={<span className="flex flex-wrap items-center gap-2">{o.job_title} <Badge>{o.company_name}</Badge></span>} actions={<button className="btn btn-primary" onClick={() => openApply(o)}>Apply</button>}>
              <p className="text-[13px] text-neutral-700">{o.description || 'No description provided.'}</p>
              <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-[12.5px] text-neutral-600">
                <span>Openings: {o.openings}</span>
                <span>Apply by: {o.application_deadline || '—'}</span>
                <span>Skills: {(o.required_skills || []).join(', ') || 'Not specified'}</span>
              </div>
            </Card>
          ))}
        </div>
      )}
      {selected && (
        <Modal title={`Apply · ${selected.job_title}`} onClose={() => setSelected(null)} footer={
          result ? <button className="btn btn-primary" onClick={() => setSelected(null)}>Close</button> : (
            <>
              <button className="btn" onClick={() => setSelected(null)}>Cancel</button>
              <button className="btn btn-primary" form="apply-form" type="submit" disabled={busy}>{busy ? 'Submitting…' : 'Submit application'}</button>
            </>
          )
        }>
          {result ? (
            <div className="space-y-3">
              <Notice tone="blue">Application received. Keep your reference safe — you need it to sign in to the candidate portal.</Notice>
              <div className="rounded border border-neutral-200 bg-neutral-50 px-4 py-3 text-center">
                <div className="text-[11px] font-medium uppercase tracking-wide text-neutral-500">Your application reference</div>
                <div className="font-mono text-xl font-semibold tracking-wide">{result.reference}</div>
              </div>
              <p className="text-[13px]">An acknowledgement email is in the outbox. You can now sign in as a candidate with <strong>{form.email}</strong> and this reference.</p>
              <button className="btn btn-primary" onClick={() => { setSelected(null); navigate('login'); }}>Go to candidate sign in</button>
            </div>
          ) : (
            <form id="apply-form" className="space-y-3" onSubmit={submit}>
              {formError && <ErrorBox message={formError} />}
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Full name"><input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
                <Field label="Email"><input className="input" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required /></Field>
                <Field label="Phone (optional)"><input className="input" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} /></Field>
                <Field label="Institution (optional, removed from analysis)"><input className="input" value={form.institution} onChange={(e) => setForm({ ...form, institution: e.target.value })} /></Field>
              </div>
              <Field label="Accommodation request (optional)" hint="Tell us what you need to take the assessments."><input className="input" value={form.accommodations} onChange={(e) => setForm({ ...form, accommodations: e.target.value })} /></Field>
              <Field label="GitHub handle (optional)" hint="Used only for a read-only public source check after shortlisting. Missing work is never penalised."><input className="input" value={form.github_handle} onChange={(e) => setForm({ ...form, github_handle: e.target.value })} /></Field>
              <Field label="Résumé text (one achievement per line)" hint="Do not include identity details such as your address, date of birth or photo.">
                <textarea className="input min-h-[130px]" value={form.resume_text} onChange={(e) => setForm({ ...form, resume_text: e.target.value })} required={!file} />
              </Field>
              <Field label="Or upload résumé (PDF, DOCX or TXT, max 5 MB)"><input className="input" type="file" accept=".pdf,.docx,.txt,.md" onChange={(e) => setFile(e.target.files?.[0] || null)} /></Field>
              <p className="text-[12px] text-neutral-500">The résumé is treated as untrusted data. Prompt-injection lines and identity details are removed from the analysis copy. A human reviews every shortlist decision.</p>
            </form>
          )}
        </Modal>
      )}
    </PortalShell>
  );
}

// ---------------------------------------------------------------------------
// Candidate portal app
// ---------------------------------------------------------------------------

export function PortalApp({ me, route, navigate, onLogout }: { me: any; route: string; navigate: (p: string) => void; onLogout: () => void }) {
  const parts = route.split('/').filter(Boolean);
  const sub = parts[1] || '';
  const subId = parts[2] || '';
  if (sub === 'openings') return <PublicOpenings me={me} navigate={navigate} onLogout={onLogout} />;
  if (sub === 'exam' && subId) return <PortalShell me={me} navigate={navigate} onLogout={onLogout} title="Online examination"><ExamPage sessionId={subId} navigate={navigate} /></PortalShell>;
  if (sub === 'gd' && subId) return <PortalShell me={me} navigate={navigate} onLogout={onLogout} title="Group discussion"><GdPage groupId={subId} navigate={navigate} /></PortalShell>;
  return <PortalShell me={me} navigate={navigate} onLogout={onLogout}><Dashboard me={me} navigate={navigate} /></PortalShell>;
}

function Dashboard({ me, navigate }: { me: any; navigate: (p: string) => void }) {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ['portal-dashboard'], queryFn: () => get('/portal/dashboard'), refetchInterval: 15000 });
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox message={(error as Error).message} />;
  const apps = data.applications || [];
  const sessions = data.sessions || [];
  const groups = data.discussion_groups || [];
  const messages = data.messages || [];

  async function startExam(session: any) {
    try {
      if (session.status === 'scheduled') await post(`/portal/sessions/${session.id}/start`);
      navigate(`portal/exam/${session.id}`);
    } catch (e: any) { alert(e.message); }
  }

  return (
    <>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Welcome, {data.candidate.name}</h1>
          <p className="mt-0.5 text-[13px] text-neutral-600">Your applications, assessments, group discussions and messages appear here.</p>
        </div>
        <div className="flex gap-2">
          <button className="btn" onClick={() => refetch()}>Refresh</button>
          <a className="btn" href="#/portal/openings">Open roles</a>
        </div>
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card title="My applications">
            {apps.length === 0 ? <Empty title="No applications yet">Use Open roles to apply to a published opening.</Empty> : apps.map((a: any) => (
              <div key={a.id} className="mb-3 rounded border border-neutral-200 p-3 last:mb-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{a.campaign_title || 'Application'}</span>
                  <StatusBadge status={a.status} />
                  <span className="ml-auto font-mono text-[12px] text-neutral-500">{a.reference}</span>
                </div>
                <div className="mt-1 text-[12px] text-neutral-500">Applied {formatDate(a.created_at)}</div>
                <p className="mt-2 text-[13px] text-neutral-700">{candidateNextStep(a.status)}</p>
              </div>
            ))}
          </Card>
          <Card title="Assessments">
            {sessions.length === 0 ? <Empty title="No assessments assigned yet">You receive an invitation message when HR invites you after résumé review.</Empty> : sessions.map((s: any) => (
              <div key={s.id} className="mb-3 rounded border border-neutral-200 p-3 last:mb-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{s.title}</span>
                  <Badge>{s.kind}</Badge>
                  <StatusBadge status={s.status} />
                </div>
                <div className="mt-1 text-[12.5px] text-neutral-600">Duration: {s.duration_minutes} minutes (includes any approved extra time).</div>
                {s.status === 'scheduled' && <button className="btn btn-primary mt-2" onClick={() => { if (window.confirm(`Start "${s.title}" now? The ${s.duration_minutes}-minute timer starts and cannot be paused.`)) startExam(s); }}>Start assessment</button>}
                {s.status === 'in_progress' && <button className="btn btn-primary mt-2" onClick={() => navigate(`portal/exam/${s.id}`)}>Continue assessment</button>}
                {(s.status === 'graded' || s.status === 'submitted') && s.review_pending && (
                  <div className="mt-2 text-[13px]">Submitted. Your written answers are being read by the hiring team; your score appears after that.</div>
                )}
                {(s.status === 'graded' || s.status === 'submitted') && !s.review_pending && (
                  <div className="mt-2 text-[13px]"><strong>Score:</strong> {s.score} / {s.max_score} <span className="text-[12px] text-neutral-500">(objective sections; coding is reported separately)</span></div>
                )}
              </div>
            ))}
          </Card>
          <PortalInterviews />
          <Card title="Group discussions">
            {groups.length === 0 ? <Empty title="No group discussion assigned" /> : groups.map((g: any) => (
              <div key={g.id} className="mb-3 rounded border border-neutral-200 p-3 last:mb-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{g.name}</span>
                  <StatusBadge status={g.status} />
                  <span className="ml-auto text-[12px] text-neutral-500">{formatDate(g.scheduled_at)} · {g.duration_minutes} min · text room</span>
                </div>
                <div className="mt-1 text-[13px] italic text-neutral-700">{g.topic}</div>
                <button className="btn btn-primary mt-2" onClick={() => navigate(`portal/gd/${g.id}`)}>{g.status === 'ended' ? 'View transcript' : 'Join discussion room'}</button>
              </div>
            ))}
          </Card>
        </div>
        <div className="space-y-4">
          <Card title="Messages">
            {messages.length === 0 ? <Empty title="No messages" /> : messages.map((m: any) => (
              <div key={m.id} className="mb-3 rounded border border-neutral-200 p-3 last:mb-0">
                <div className="flex items-center gap-2"><Badge>{label(m.kind)}</Badge><span className="ml-auto text-[12px] text-neutral-500">{formatDate(m.created_at)}</span></div>
                <div className="mt-1 text-[13px] font-medium">{m.subject}</div>
                <pre className="mt-1 whitespace-pre-wrap font-sans text-[12.5px] text-neutral-700">{m.body}</pre>
              </div>
            ))}
          </Card>
          <Notice tone="blue">Accommodations: contact the recruiter or add a request when you apply. Extra time is added to your assessment sessions when HR applies it.</Notice>
        </div>
      </div>
    </>
  );
}

function candidateNextStep(status: string) {
  switch (status) {
    case 'submitted': return 'Your application was received. HR will review your résumé evidence.';
    case 'evidence_review': return 'Your résumé is under human review. No action is needed.';
    case 'shortlisted': return 'You are shortlisted. Assessment invitations appear here after HR authorizes them.';
    case 'assessments_in_progress': return 'Complete the assessments in this dashboard. Each assessment can be started once.';
    case 'final_review': return 'All assessments are complete. HR is doing the final review.';
    case 'selected': return 'You are selected. Check your messages for next steps and reply to the recruiter email.';
    case 'offer_accepted': return 'You accepted the offer. The recruiter will contact you.';
    case 'offer_declined': return 'You declined the offer. Thank you for your time.';
    case 'not_selected': return 'This application is closed. Thank you for applying.';
    case 'withdrawn': return 'Your application was withdrawn.';
    default: return 'HR is reviewing your application.';
  }
}

// ---------------------------------------------------------------------------
// Exam page
// ---------------------------------------------------------------------------

function ExamPage({ sessionId, navigate }: { sessionId: string; navigate: (p: string) => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ['exam-session', sessionId], queryFn: () => get(`/portal/sessions/${sessionId}`) });
  const [idx, setIdx] = useState(0);
  const [answers, setAnswers] = useState<Record<string, any>>({});
  const [marked, setMarked] = useState<Record<string, boolean>>({});
  const [saveState, setSaveState] = useState<Record<string, 'saving' | 'saved' | 'error'>>({});
  const [remaining, setRemaining] = useState<number | null>(null);
  const [starting, setStarting] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const deadlineRef = useRef<number | null>(null);
  const autoSubmitted = useRef(false);
  const statusRef = useRef<string>('');
  const [codeValues, setCodeValues] = useState<Record<string, string>>({});
  const [customInput, setCustomInput] = useState<Record<string, string>>({});
  const [runResult, setRunResult] = useState<Record<string, any>>({});
  const [codeResult, setCodeResult] = useState<Record<string, any>>({});
  const [running, setRunning] = useState(false);

  // Initialise local answers once when the session becomes active.
  useEffect(() => {
    if (!data) return;
    statusRef.current = data.status;
    if (data.status === 'in_progress' && !deadlineRef.current) {
      deadlineRef.current = Date.now() + (data.remaining_seconds || 0) * 1000;
      setRemaining(data.remaining_seconds || 0);
    }
    if (data.status === 'in_progress' && data.answers) {
      setAnswers((prev) => {
        const next = { ...prev };
        for (const [qid, a] of Object.entries<any>(data.answers)) {
          if (!(qid in next)) next[qid] = a.answer;
          if (a.marked_for_review) setMarked((m) => ({ ...m, [qid]: true }));
        }
        return next;
      });
      setIdx((cur) => cur);
    }
  }, [data]);

  // Countdown from the server-authoritative remaining time.
  useEffect(() => {
    if (data?.status !== 'in_progress') return;
    const tick = () => {
      if (deadlineRef.current === null) return;
      const left = Math.max(0, Math.round((deadlineRef.current - Date.now()) / 1000));
      setRemaining(left);
      if (left <= 0 && !autoSubmitted.current) {
        autoSubmitted.current = true;
        submitExam(true);
      }
    };
    tick();
    const handle = window.setInterval(tick, 500);
    return () => window.clearInterval(handle);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.status]);

  // Periodic resync with the server (for auto-submit from the server side or expiry).
  useEffect(() => {
    if (data?.status !== 'in_progress') return;
    const handle = window.setInterval(async () => {
      try {
        const fresh = await get(`/portal/sessions/${sessionId}`);
        if (fresh.status !== 'in_progress') {
          deadlineRef.current = null;
          await refetch();
          qc.invalidateQueries({ queryKey: ['portal-dashboard'] });
        } else if (typeof fresh.remaining_seconds === 'number') {
          setRemaining(fresh.remaining_seconds);
          deadlineRef.current = Date.now() + fresh.remaining_seconds * 1000;
        }
      } catch { /* keep the local timer running */ }
    }, 15000);
    return () => window.clearInterval(handle);
  }, [data?.status, sessionId, refetch, qc]);

  // Warn before leaving an active exam and log visibility changes for human review.
  useEffect(() => {
    if (data?.status !== 'in_progress') return;
    const beforeUnload = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    const onVisibility = () => {
      if (document.visibilityState === 'hidden' && statusRef.current === 'in_progress') {
        post(`/portal/sessions/${sessionId}/integrity-events`, { event_type: 'tab_hidden', detail: { at: new Date().toISOString() } }).catch(() => {});
      }
    };
    window.addEventListener('beforeunload', beforeUnload);
    document.addEventListener('visibilitychange', onVisibility);
    return () => { window.removeEventListener('beforeunload', beforeUnload); document.removeEventListener('visibilitychange', onVisibility); };
  }, [data?.status, sessionId]);

  const questions: any[] = data?.questions || [];
  const current = questions[idx];

  async function startExam() {
    setStarting(true);
    try {
      const fresh = await post(`/portal/sessions/${sessionId}/start`);
      deadlineRef.current = Date.now() + (fresh.remaining_seconds || 0) * 1000;
      setRemaining(fresh.remaining_seconds || 0);
      await refetch();
    } catch (e: any) { toast(e.message, 'error'); } finally { setStarting(false); }
  }

  async function persistAnswer(questionId: string, value: any, isMarked: boolean) {
    setSaveState((s) => ({ ...s, [questionId]: 'saving' }));
    try {
      await put(`/portal/sessions/${sessionId}/answers`, { question_id: questionId, answer: value, marked_for_review: isMarked });
      setSaveState((s) => ({ ...s, [questionId]: 'saved' }));
    } catch (e: any) {
      setSaveState((s) => ({ ...s, [questionId]: 'error' }));
      if (/time is up/i.test(e.message)) { deadlineRef.current = null; await refetch(); }
      else toast(e.message, 'error');
    }
  }

  function setAnswer(q: any, value: any) {
    setAnswers((a) => ({ ...a, [q.id]: value }));
    persistAnswer(q.id, value, !!marked[q.id]);
  }

  function toggleMark(q: any) {
    const next = !marked[q.id];
    setMarked((m) => ({ ...m, [q.id]: next }));
    if (q.qtype !== 'coding') persistAnswer(q.id, answers[q.id] ?? null, next);
  }

  async function runCode(q: any) {
    setRunning(true);
    try {
      const res = await post(`/portal/sessions/${sessionId}/code/run`, {
        question_id: q.id, language: q.language || 'python', code: codeValues[q.id] ?? answers[q.id] ?? q.starter_code ?? '',
        custom_input: customInput[q.id] ?? (q.public_cases?.[0]?.input ?? ''),
      });
      setRunResult((r) => ({ ...r, [q.id]: res }));
    } catch (e: any) { toast(e.message, 'error'); } finally { setRunning(false); }
  }

  async function submitCode(q: any) {
    setSubmitting(true);
    try {
      const code = codeValues[q.id] ?? answers[q.id] ?? q.starter_code ?? '';
      const res = await post(`/portal/sessions/${sessionId}/code/submit`, { question_id: q.id, language: q.language || 'python', code });
      setCodeResult((r) => ({ ...r, [q.id]: res }));
      toast(`Code submitted: ${res.tests_passed}/${res.tests_total} tests passed.`);
    } catch (e: any) { toast(e.message, 'error'); } finally { setSubmitting(false); }
  }

  async function submitExam(auto = false) {
    if (submitting) return;
    if (!auto) {
      const unanswered = questions.filter((q) => q.qtype !== 'coding' && (answers[q.id] === undefined || answers[q.id] === null || answers[q.id] === '')).length;
      if (!window.confirm(`Submit the examination now?${unanswered ? ` ${unanswered} objective question(s) are unanswered.` : ''} You cannot change answers after submission.`)) return;
    }
    setSubmitting(true);
    try {
      await post(`/portal/sessions/${sessionId}/submit`);
      deadlineRef.current = null;
      await refetch();
      qc.invalidateQueries({ queryKey: ['portal-dashboard'] });
      if (auto) toast('Time is up. Your examination was submitted automatically.');
      else toast('Examination submitted.');
    } catch (e: any) { toast(e.message, 'error'); } finally { setSubmitting(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }

  if (isLoading) return <Loading />;
  if (error) return <ErrorBox message={(error as Error).message} />;

  const mins = Math.floor((remaining ?? 0) / 60);
  const secs = (remaining ?? 0) % 60;

  if (data.status === 'scheduled') {
    return (
      <Card title={data.title}>
        <div className="space-y-3">
          <KeyValue rows={[['Assessment', data.title], ['Questions', `${questions.length} question(s)`], ['Duration', `${data.duration_minutes} minutes${data.accommodation_minutes ? ` (includes ${data.accommodation_minutes} min approved extra time)` : ''}`], ['Kind', label(data.kind)]]} />
          <Notice tone="blue">The timer starts when you press Start and cannot be paused. The server records the deadline. Answers save automatically. If time expires, the examination submits automatically.</Notice>
          <Notice tone="amber">Integrity signals such as switching tabs are recorded for human review only. They never cause automatic disqualification. Do not use external help.</Notice>
          <button className="btn btn-primary" disabled={starting} onClick={startExam}>{starting ? 'Starting…' : 'Start assessment'}</button>
        </div>
      </Card>
    );
  }

  if (data.status !== 'in_progress') {
    const receipt = data.receipt || {};
    return (
      <Card title={data.title} actions={<StatusBadge status={data.status} />}>
        <div className="space-y-3">
          <Notice tone="blue">This assessment is submitted. You cannot change your answers.</Notice>
          <KeyValue rows={[
            ['Submitted', formatDate(data.submitted_at)],
            ['Objective score', receipt.review_pending ? 'After your written answers are reviewed' : receipt.score === null || receipt.score === undefined ? '—' : `${receipt.score} / ${receipt.max_score}`],
            ['Note', 'Coding submissions are graded separately and appear in HR review. A human makes all decisions.'],
          ]} />
          <button className="btn btn-primary" onClick={() => navigate('portal')}>Back to dashboard</button>
        </div>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <div className="sticky top-0 z-20 flex flex-wrap items-center gap-3 rounded border border-neutral-200 bg-white px-4 py-2.5">
        <div className="font-medium">{data.title}</div>
        <div className={`ml-auto font-mono text-[15px] font-semibold tabular-nums ${(remaining ?? 0) < 300 ? 'text-red-700' : 'text-neutral-900'}`} aria-live="polite">
          {mins}:{String(secs).padStart(2, '0')} remaining
        </div>
        <button className="btn btn-primary" disabled={submitting} onClick={() => submitExam(false)}>{submitting ? 'Submitting…' : 'Submit assessment'}</button>
      </div>
      <div className="grid gap-4 lg:grid-cols-[220px_1fr]">
        <Card title="Questions">
          <div className="grid grid-cols-5 gap-1.5 lg:grid-cols-4">
            {questions.map((q, i) => {
              const answered = q.qtype === 'coding' ? !!codeResult[q.id] || !!answers[q.id] : (answers[q.id] !== undefined && answers[q.id] !== null && answers[q.id] !== '');
              return (
                <button
                  key={q.id}
                  onClick={() => setIdx(i)}
                  aria-current={i === idx ? 'true' : undefined}
                  className={`rounded border px-1 py-1.5 text-[12px] font-medium tabular-nums ${i === idx ? 'border-blue-700 bg-blue-700 text-white' : answered ? 'border-emerald-300 bg-emerald-50 text-emerald-900' : 'border-neutral-300 bg-white text-neutral-700'} ${marked[q.id] ? 'ring-2 ring-amber-400' : ''}`}
                  title={`Question ${i + 1}${marked[q.id] ? ' · marked for review' : ''}${answered ? ' · answered' : ' · not answered'}`}
                >
                  {i + 1}
                </button>
              );
            })}
          </div>
          <div className="mt-3 space-y-1 text-[11.5px] text-neutral-500">
            <div><span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm border border-emerald-300 bg-emerald-50 align-middle" /> answered</div>
            <div><span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm border border-neutral-300 bg-white align-middle" /> not answered</div>
            <div><span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm border border-amber-400 align-middle" /> marked for review</div>
          </div>
          <div className="mt-3 text-[12px] text-neutral-600">Answered: {Object.values(answers).filter((v) => v !== null && v !== undefined && v !== '').length} / {questions.length}</div>
        </Card>
        {current && (
          <Card title={<span className="flex flex-wrap items-center gap-2">Question {idx + 1} <Badge>{current.qtype.replace('_', ' ')}</Badge> {current.topic && <Badge>{current.topic}</Badge>} <Badge>{current.marks} mark(s)</Badge></span>}>
            <div className="space-y-4">
              {current.qtype === 'coding' ? (
                <>
                  {current.title && <h3 className="text-[14px] font-semibold">{current.title}</h3>}
                  <pre className="whitespace-pre-wrap font-sans text-[13.5px] leading-relaxed">{current.text}</pre>
                  {current.public_cases?.length > 0 && (
                    <div className="rounded border border-neutral-200 bg-neutral-50 p-3 text-[12.5px]">
                      <div className="mb-1 font-medium text-neutral-700">Example cases</div>
                      {current.public_cases.map((c: any, i: number) => (
                        <div key={i} className="font-mono text-[12px]">Input: <span className="whitespace-pre-wrap">{c.input}</span> → Output: <span className="whitespace-pre-wrap">{c.expected_output}</span></div>
                      ))}
                    </div>
                  )}
                  <div>
                    <div className="label">Your solution ({current.language || 'python'})</div>
                    <div className="overflow-hidden rounded border border-neutral-300" aria-label="Code editor" role="group">
                      <React.Suspense fallback={<div className="px-3 py-6 text-[12.5px] text-neutral-500">Loading code editor…</div>}>
                        <CodeEditor
                          language={current.language || 'python'}
                          value={codeValues[current.id] ?? answers[current.id] ?? current.starter_code ?? ''}
                          onChange={(value) => setCodeValues((c) => ({ ...c, [current.id]: value }))}
                        />
                      </React.Suspense>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-[12px] text-neutral-500">
                      <span>Syntax highlighting, diagnostics and language selection come from Monaco Editor. Autosave stores your code with your answers.</span>
                      {saveState[current.id] === 'saving' && <span>Saving code…</span>}
                      {saveState[current.id] === 'saved' && <span className="text-emerald-700">Code saved</span>}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button className="btn" onClick={() => persistAnswer(current.id, codeValues[current.id] ?? answers[current.id] ?? current.starter_code ?? '', false)}>Save code</button>
                    <button className="btn" disabled={running} onClick={() => runCode(current)}>{running ? 'Running…' : 'Run with custom input'}</button>
                    <button className="btn btn-primary" disabled={submitting} onClick={() => { if (window.confirm('Submit this solution for grading? You may submit again before the exam ends; the latest submission counts.')) submitCode(current); }}>{submitting ? 'Submitting…' : 'Submit solution'}</button>
                  </div>
                  <Field label="Custom input for Run (stdin)">
                    <textarea className="input min-h-[60px] font-mono text-[12.5px]" value={customInput[current.id] ?? (current.public_cases?.[0]?.input ?? '')} onChange={(e) => setCustomInput((c) => ({ ...c, [current.id]: e.target.value }))} />
                  </Field>
                  {runResult[current.id] && (
                    <div className="rounded border border-neutral-200 bg-neutral-50 p-3 text-[12.5px]">
                      <div className="mb-1 font-medium">Run result <StatusBadge status={runResult[current.id].status} /></div>
                      <pre className="whitespace-pre-wrap font-mono text-[12px]">stdout: {runResult[current.id].stdout || '(empty)'}</pre>
                      {runResult[current.id].stderr && <pre className="whitespace-pre-wrap font-mono text-[12px] text-red-700">stderr: {runResult[current.id].stderr}</pre>}
                      {runResult[current.id].error && <div className="text-red-700">{runResult[current.id].error}</div>}
                      <div className="mt-1 text-[11.5px] text-neutral-500">{runResult[current.id].runtime_ms} ms · memory {runResult[current.id].memory_kb} KB · network isolated: {String(runResult[current.id].network_isolated)}{runResult[current.id].notes ? ` · ${runResult[current.id].notes}` : ''}</div>
                    </div>
                  )}
                  {codeResult[current.id] && (
                    <div className="rounded border border-neutral-200 bg-neutral-50 p-3 text-[12.5px]">
                      <div className="mb-1 font-medium">Submission result <StatusBadge status={codeResult[current.id].status} /></div>
                      <div>Tests passed: {codeResult[current.id].tests_passed} / {codeResult[current.id].tests_total}</div>
                      {codeResult[current.id].compile_output && <pre className="whitespace-pre-wrap font-mono text-[12px] text-red-700">{codeResult[current.id].compile_output}</pre>}
                      <div className="mt-1 text-[11.5px] text-neutral-500">Hidden test inputs and expected outputs are never shown.</div>
                    </div>
                  )}
                </>
              ) : (
                <>
                  <pre className="whitespace-pre-wrap font-sans text-[14px] leading-relaxed">{current.text}</pre>
                  {current.qtype === 'single_choice' && (
                    <div role="radiogroup" aria-label="Answer options" className="space-y-2">
                      {current.options.map((o: any) => (
                        <label key={o.id} className={`flex cursor-pointer items-start gap-2 rounded border px-3 py-2 text-[13.5px] ${answers[current.id] === o.id ? 'border-blue-600 bg-blue-50' : 'border-neutral-200 hover:bg-neutral-50'}`}>
                          <input type="radio" name={`q-${current.id}`} className="mt-1" checked={answers[current.id] === o.id} onChange={() => setAnswer(current, o.id)} />
                          <span><span className="mr-1 font-semibold">{o.label}.</span>{o.text}</span>
                        </label>
                      ))}
                    </div>
                  )}
                  {current.qtype === 'multiple_select' && (
                    <div role="group" aria-label="Answer options" className="space-y-2">
                      {current.options.map((o: any) => {
                        const list: number[] = Array.isArray(answers[current.id]) ? answers[current.id] : [];
                        const checked = list.includes(o.id);
                        return (
                          <label key={o.id} className={`flex cursor-pointer items-start gap-2 rounded border px-3 py-2 text-[13.5px] ${checked ? 'border-blue-600 bg-blue-50' : 'border-neutral-200 hover:bg-neutral-50'}`}>
                            <input type="checkbox" className="mt-1" checked={checked} onChange={() => setAnswer(current, checked ? list.filter((x) => x !== o.id) : [...list, o.id])} />
                            <span><span className="mr-1 font-semibold">{o.label}.</span>{o.text}</span>
                          </label>
                        );
                      })}
                      <div className="text-[12px] text-neutral-500">Select all options that apply. Partial credit may apply.</div>
                    </div>
                  )}
                  {current.qtype === 'numerical' && (
                    <Field label="Your answer (number)" hint="Enter a number only, for example 12 or 3.5.">
                      <input
                        className="input max-w-xs text-[15px] tabular-nums"
                        type="text"
                        inputMode="decimal"
                        value={answers[current.id] ?? ''}
                        onChange={(e) => {
                          const raw = e.target.value.trim();
                          const parsed = raw === '' ? '' : Number(raw);
                          setAnswer(current, raw === '' ? '' : (Number.isFinite(parsed) ? parsed : raw));
                        }}
                      />
                    </Field>
                  )}
                  {current.qtype === 'subjective' && (
                    <Field label="Your answer">
                      <textarea className="input min-h-[160px]" value={answers[current.id] ?? ''} onChange={(e) => setAnswer(current, e.target.value)} />
                    </Field>
                  )}
                  {['single_choice', 'multiple_select', 'numerical'].includes(current.qtype) && (
                    <div className="min-h-[60px] rounded border border-dashed border-neutral-200 p-3 text-[12.5px] text-neutral-500">
                      {current.qtype === 'multiple_select' && answers[current.id]?.length > 0 && (
                        <div className="mb-1 text-neutral-700">
                          Selected: {current.options.filter((o: any) => (answers[current.id] || []).includes(o.id)).map((o: any) => `${o.label}. ${o.text}`).join(' · ')}
                        </div>
                      )}
                      {current.qtype === 'numerical' && <span>Answer in the field above.</span>}
                    </div>
                  )}
                </>
              )}
              <div className="flex flex-wrap items-center gap-2 border-t border-neutral-200 pt-3">
                <button className="btn" disabled={idx === 0} onClick={() => setIdx(idx - 1)}>Previous</button>
                <button className="btn" disabled={idx >= questions.length - 1} onClick={() => setIdx(idx + 1)}>Next</button>
                <button className="btn" onClick={() => toggleMark(current)} aria-pressed={!!marked[current.id]}>{marked[current.id] ? 'Unmark for review' : 'Mark for review'}</button>
                <span className="ml-auto text-[12px] text-neutral-500" aria-live="polite">
                  {saveState[current.id] === 'saving' ? 'Saving…' : saveState[current.id] === 'saved' ? 'Answer saved' : saveState[current.id] === 'error' ? 'Save failed — try again' : 'Answers save automatically'}
                </span>
              </div>
            </div>
          </Card>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Group discussion room
// ---------------------------------------------------------------------------

function GdPage({ groupId, navigate }: { groupId: string; navigate: (p: string) => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ['gd', groupId], queryFn: () => get(`/portal/gd/${groupId}`), refetchInterval: 2500 });
  const [joined, setJoined] = useState(false);
  const [joining, setJoining] = useState(false);
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [micOn, setMicOn] = useState(true);
  const [cameraOn, setCameraOn] = useState(true);
  const [localStream, setLocalStream] = useState<MediaStream | null>(null);
  const [remoteStreams, setRemoteStreams] = useState<Record<string, MediaStream>>({});
  const [consent, setConsent] = useState(false);
  const [handRaised, setHandRaised] = useState(false);
  const [remaining, setRemaining] = useState<number | null>(null);
  const [followup, setFollowup] = useState('');
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const localVideoRef = useRef<HTMLVideoElement | null>(null);
  const pcs = useRef<Record<string, RTCPeerConnection>>({});
  const signalCursor = useRef('');
  const pendingIce = useRef<Record<string, any[]>>({});
  const processedSignals = useRef<Set<string>>(new Set());
  const localStreamRef = useRef<MediaStream | null>(null);
  const localId = data?.me?.candidate_id || data?.me?.id || '';

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [data?.transcript?.length]);

  useEffect(() => {
    localStreamRef.current = localStream;
    if (localVideoRef.current && localStream) localVideoRef.current.srcObject = localStream;
  }, [localStream]);

  useEffect(() => {
    if (!data?.started_at || !data?.duration_minutes) return;
    const end = new Date(data.started_at).getTime() + data.duration_minutes * 60 * 1000;
    const tick = () => setRemaining(Math.max(0, Math.round((end - Date.now()) / 1000)));
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [data?.started_at, data?.duration_minutes]);

  async function join() {
    setJoining(true);
    try {
      await post(`/portal/gd/${groupId}/join`);
      // Skip signalling history, then announce ourselves so peers open a fresh connection (also after a reload).
      try {
        const history = (await get(`/portal/gd/${groupId}/signals`)).signals || [];
        if (history.length) signalCursor.current = history[history.length - 1].id;
      } catch {}
      await post(`/portal/gd/${groupId}/signals`, { kind: 'control', payload: { hello: true } }).catch(() => {});
      let stream: MediaStream | null = null;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: true });
      } catch {
        try { stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false }); setCameraOn(false); } catch { stream = new MediaStream(); }
      }
      if (stream) {
        stream.getAudioTracks().forEach((t) => { t.enabled = true; });
        stream.getVideoTracks().forEach((t) => { t.enabled = cameraOn; });
        setLocalStream(stream);
      }
      setJoined(true);
      await refetch();
    } catch (e: any) { toast(e.message, 'error'); } finally { setJoining(false); }
  }

  function ensurePeer(remoteId: string) {
    if (pcs.current[remoteId]) return pcs.current[remoteId];
    const pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] });
    pcs.current[remoteId] = pc;
    const stream = localStreamRef.current;
    if (stream) stream.getTracks().forEach((track) => pc.addTrack(track, stream));
    pc.ontrack = (event) => {
      const [remote] = event.streams;
      if (remote) setRemoteStreams((prev) => ({ ...prev, [remoteId]: remote }));
    };
    pc.onicecandidate = (event) => {
      if (event.candidate) {
        post(`/portal/gd/${groupId}/signals`, { to: remoteId, kind: 'ice', payload: { candidate: event.candidate } }).catch(() => {});
      }
    };
    if (localId && remoteId && localId < remoteId) {
      pc.createOffer().then((offer) => pc.setLocalDescription(offer)).then(() => {
        if (pc.localDescription) post(`/portal/gd/${groupId}/signals`, { to: remoteId, kind: 'offer', payload: { sdp: pc.localDescription } }).catch(() => {});
      }).catch(() => {});
    }
    return pc;
  }

  useEffect(() => {
    if (!joined || !localStream || !data?.participants) return;
    const remotes = data.participants.map((p: any) => p.candidate_id).filter((id: string) => id && id !== localId);
    remotes.forEach(ensurePeer);
  }, [joined, localStream, data?.participants, localId]);

  useEffect(() => {
    if (!joined) return;
    let active = true;
    const poll = async () => {
      try {
        const result = await get(`/portal/gd/${groupId}/signals?after=${encodeURIComponent(signalCursor.current)}`);
        const signals = result.signals || [];
        for (const signal of signals) {
          if (processedSignals.current.has(signal.id)) continue;
          processedSignals.current.add(signal.id);
          if (!localId || signal.from === localId) continue; // never connect to ourselves
          if (signal.to && signal.to !== localId) continue;
          if (signal.kind === 'control' && signal.payload?.hello) {
            pcs.current[signal.from]?.close(); // the peer (re)joined: start a fresh connection
            delete pcs.current[signal.from];
            pendingIce.current[signal.from] = [];
            ensurePeer(signal.from);
            continue;
          }
          if (!['offer', 'answer', 'ice'].includes(signal.kind)) continue;
          const pc = pcs.current[signal.from] || ensurePeer(signal.from);
          if (!pc) continue;
          const flushIce = () => {
            (pendingIce.current[signal.from] || []).forEach((c) => pc.addIceCandidate(new RTCIceCandidate(c)).catch(() => {}));
            pendingIce.current[signal.from] = [];
          };
          if (signal.kind === 'offer') {
            pc.setRemoteDescription(new RTCSessionDescription(signal.payload.sdp)).then(() => { flushIce(); return pc.createAnswer(); }).then((answer) => pc.setLocalDescription(answer)).then(() => {
              if (pc.localDescription) post(`/portal/gd/${groupId}/signals`, { to: signal.from, kind: 'answer', payload: { sdp: pc.localDescription } }).catch(() => {});
            }).catch(() => {});
          } else if (signal.kind === 'answer') {
            pc.setRemoteDescription(new RTCSessionDescription(signal.payload.sdp)).then(flushIce).catch(() => {});
          } else if (signal.kind === 'ice' && signal.payload.candidate) {
            // Candidates can arrive before the description; keep them until it is set.
            if (pc.remoteDescription) pc.addIceCandidate(new RTCIceCandidate(signal.payload.candidate)).catch(() => {});
            else (pendingIce.current[signal.from] ||= []).push(signal.payload.candidate);
          }
        }
        if (signals.length) signalCursor.current = signals[signals.length - 1].id;
      } catch {}
    };
    poll();
    const id = window.setInterval(() => { if (active) poll(); }, 1500);
    return () => { active = false; window.clearInterval(id); };
  }, [joined, localId, groupId]);

  useEffect(() => {
    return () => {
      Object.values(pcs.current).forEach((pc) => pc.close());
      localStreamRef.current?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  function toggleMic() {
    const next = !micOn;
    localStream?.getAudioTracks().forEach((t) => { t.enabled = next; });
    setMicOn(next);
    post(`/portal/gd/${groupId}/signals`, { kind: 'state', payload: { mic: next } }).catch(() => {});
  }

  function toggleCamera() {
    const next = !cameraOn;
    localStream?.getVideoTracks().forEach((t) => { t.enabled = next; });
    setCameraOn(next);
  }

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const value = text.trim();
    if (!value) return;
    setSending(true);
    try {
      await post(`/portal/gd/${groupId}/messages`, { text: value });
      setText('');
      await refetch();
      qc.invalidateQueries({ queryKey: ['portal-dashboard'] });
    } catch (err: any) { toast(err.message, 'error'); } finally { setSending(false); }
  }

  async function toggleConsent(next: boolean) {
    try {
      await post(`/portal/gd/${groupId}/transcription-consent`, { consented: next });
      setConsent(next);
      await refetch();
    } catch (e: any) { toast(e.message, 'error'); }
  }

  async function toggleHand() {
    const next = !handRaised;
    try {
      await post(`/portal/gd/${groupId}/speaking-turn`, { action: next ? 'raise' : 'lower' });
      setHandRaised(next);
      await refetch();
    } catch (e: any) { toast(e.message, 'error'); }
  }

  async function takeTurn() {
    try {
      await post(`/portal/gd/${groupId}/speaking-turn`, { action: 'grant', candidate_id: localId });
      await refetch();
    } catch (e: any) { toast(e.message, 'error'); }
  }

  async function requestFollowup() {
    try {
      const res = await post(`/portal/gd/${groupId}/followup`, { use_llm: false });
      setFollowup(res.question || '');
      await refetch();
    } catch (e: any) { toast(e.message, 'error'); }
  }

  if (isLoading) return <Loading />;
  if (error) return <ErrorBox message={(error as Error).message} />;

  const status = data.status;
  const transcript = data.transcript || [];
  const participants = data.participants || [];
  const activeSpeaker = data.active_speaker;
  const raised = data.raised_hands || [];

  return (
    <div className="space-y-4">
      <Card title={<span className="flex flex-wrap items-center gap-2">{data.group_name} <StatusBadge status={status} /></span>} actions={<button className="btn" onClick={() => navigate('portal')}>Back to dashboard</button>}>
        <div className="text-[13px] italic text-neutral-700">{data.topic}</div>
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-neutral-500">
          <span>Mode: text + optional WebRTC audio/video</span>
          <span>Duration: {data.duration_minutes} minutes</span>
          {remaining !== null && <span>Time remaining: {Math.floor(remaining / 60)}:{String(remaining % 60).padStart(2, '0')}</span>}
        </div>
        {data.limitations && <div className="mt-2"><Notice tone="amber">{data.limitations}</Notice></div>}
      </Card>

      {/* Anyone who has not joined in this tab can join until the session ends, including after a reload. */}
      {!joined && !['ended', 'completed'].includes(status) && (
        <Card title="Join the discussion">
          <p className="text-[13px] text-neutral-700">Join the room. Text chat is always available. Audio/video requires browser permission and uses peer-to-peer WebRTC when supported.</p>
          <button className="btn btn-primary mt-3" disabled={joining} onClick={join}>{joining ? 'Joining…' : 'Join discussion room'}</button>
        </Card>
      )}

      {(status === 'in_progress' || status === 'ended' || joined) && (
        <>
          <Card title="Media and participants">
            <div className="flex flex-wrap items-center gap-2">
              <button className="btn" disabled={!joined || !localStream} onClick={toggleMic}>{micOn ? 'Mute microphone' : 'Unmute microphone'}</button>
              <button className="btn" disabled={!joined || !localStream || !localStream.getVideoTracks().length} onClick={toggleCamera}>{cameraOn ? 'Turn camera off' : 'Turn camera on'}</button>
              <button className="btn" disabled={!joined} onClick={toggleHand}>{handRaised ? 'Lower hand' : 'Raise hand'}</button>
              <button className="btn" disabled={!joined} onClick={takeTurn}>Take speaking turn</button>
              <button className="btn" disabled={!joined} onClick={requestFollowup}>Request follow-up question</button>
            </div>
            <div className="mt-2 flex flex-wrap gap-2 text-[12px] text-neutral-600">
              {participants.map((p: any) => (
                <span key={p.candidate_id} className={`rounded border px-2 py-1 ${p.candidate_id === localId ? 'border-blue-300 bg-blue-50' : 'border-neutral-200 bg-white'}`}>
                  {p.name}{p.candidate_id === localId ? ' (you)' : ''}{activeSpeaker === p.candidate_id ? ' · speaking' : ''}{raised.includes(p.candidate_id) ? ' · hand raised' : ''}
                </span>
              ))}
            </div>
            <label className="mt-3 flex items-center gap-2 text-[12.5px] text-neutral-700">
              <input type="checkbox" checked={consent} onChange={(e) => toggleConsent(e.target.checked)} />
              I consent to transcription of my discussion contributions for the recruitment record.
            </label>
            {followup && <div className="mt-2"><Notice tone="blue">{followup}</Notice></div>}
          </Card>

          <Card title="Audio and video">
            <div className="grid gap-3 md:grid-cols-2">
              <div className="rounded border border-neutral-200 bg-neutral-950 p-2">
                <div className="mb-1 text-[12px] text-neutral-300">You</div>
                <video ref={localVideoRef} autoPlay muted playsInline className="aspect-video w-full rounded bg-neutral-900" />
              </div>
              {Object.entries(remoteStreams).map(([id, stream]) => {
                const participant = participants.find((p: any) => p.candidate_id === id);
                return (
                  <div key={id} className="rounded border border-neutral-200 bg-neutral-950 p-2">
                    <div className="mb-1 text-[12px] text-neutral-300">{participant?.name || id}</div>
                    <video autoPlay playsInline className="aspect-video w-full rounded bg-neutral-900" ref={(el) => { if (el) el.srcObject = stream; }} />
                  </div>
                );
              })}
            </div>
            {!localStream && <div className="mt-2 text-[12.5px] text-neutral-500">Media is not available. Text chat remains available.</div>}
          </Card>

          <Card title={status === 'ended' ? 'Transcript (session ended)' : 'Discussion room'}>
            <div className="mb-3 max-h-[420px] space-y-2 overflow-y-auto rounded border border-neutral-200 bg-neutral-50 p-3" aria-live="polite">
              {transcript.length === 0 ? <div className="text-[13px] text-neutral-500">No messages yet. The moderator opens the discussion.</div> : transcript.map((line: any) => {
                const mine = localId && line.candidate_id === localId;
                const moderator = line.role === 'moderator';
                return (
                  <div key={line.seq} className={`rounded px-2.5 py-1.5 text-[13px] ${moderator ? 'border border-blue-200 bg-blue-50 text-blue-950' : mine ? 'ml-8 border border-neutral-200 bg-white' : 'mr-8 border border-neutral-200 bg-white'}`}>
                    <div className="flex flex-wrap items-center gap-2 text-[11.5px]">
                      <span className={`font-semibold ${moderator ? 'text-blue-800' : 'text-neutral-800'}`}>{moderator ? 'Moderator' : line.speaker}{mine ? ' (you)' : ''}</span>
                      <span className="text-neutral-400">{formatTime(line.at)}</span>
                    </div>
                    <div className="mt-0.5 whitespace-pre-wrap">{line.text}</div>
                  </div>
                );
              })}
              <div ref={bottomRef} />
            </div>
            {status === 'ended' ? (
              <Notice tone="blue">This session has ended. The transcript is read-only. A factual participation summary is available to HR. No emotion, accent or personality inference is done.</Notice>
            ) : (
              <form onSubmit={send} className="space-y-2">
                <label className="sr-only" htmlFor="gd-message">Your message</label>
                <textarea id="gd-message" className="input min-h-[72px]" value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} placeholder="Write your point for the group…" />
                <div className="flex flex-wrap items-center gap-2">
                  <button className="btn btn-primary" type="submit" disabled={sending || !text.trim()}>{sending ? 'Sending…' : 'Send message'}</button>
                  <span className="text-[12px] text-neutral-500">{text.length}/2000 · messages are visible to everyone in the group.</span>
                </div>
              </form>
            )}
          </Card>
        </>
      )}
    </div>
  );
}


function PortalInterviews() {
  const toast = useToast();
  const list = useQuery({ queryKey: ['portal-interviews'], queryFn: () => get('/portal/interviews') });
  const rows = list.data?.interviews || [];
  if (!rows.length) return null;
  async function ask(id: string) {
    const note = window.prompt('Why do you need another time? HR will choose a new slot.');
    if (note === null) return;
    try { await post(`/portal/interviews/${id}/reschedule-request`, { note }); toast('Request sent. Your interview stays as it is until HR confirms a new time.'); list.refetch(); } catch (e: any) { toast(e.message, 'error'); }
  }
  return (
    <Card title="Interviews">
      {rows.map((r: any) => (
        <div key={r.id} className="border-b border-neutral-200 py-2 last:border-b-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-[13px] font-medium">{r.starts_local}</div>
            <StatusBadge status={r.status} />
          </div>
          <div className="text-[12.5px] text-neutral-700">{r.duration_minutes} minutes with {r.interviewer.name}</div>
          {r.status === 'scheduled' && <button className="btn mt-1.5" onClick={() => ask(r.id)}>Request another time</button>}
        </div>
      ))}
    </Card>
  );
}
