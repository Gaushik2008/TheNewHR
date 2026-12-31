import React, { useCallback, useEffect, useState } from 'react';
import { clearSession, get, getKind, getToken, post, setSession } from './api';
import { Card, ErrorBox, Field, Loading, Notice, useToast } from './ui';
import { HrApp } from './hr';
import { PortalApp, PublicOpenings } from './portal';

function Login({ navigate, onDone }: { navigate: (path: string) => void; onDone: () => void }) {
  const toast = useToast();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [localDemo, setLocalDemo] = useState(false);
  const [codingDisabled, setCodingDisabled] = useState(false);
  const [publicDemo, setPublicDemo] = useState(false);
  const [candEmail, setCandEmail] = useState('');
  const [reference, setReference] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    get<{ local_demo: boolean; coding_disabled: boolean; public_demo?: boolean }>('/public-config')
      .then((config) => { if (!cancelled) { setLocalDemo(config.local_demo === true); setCodingDisabled(config.coding_disabled === true); setPublicDemo(config.public_demo === true); } })
      .catch(() => {}); // Fail closed: do not reveal or prefill the local demo credentials.
    return () => { cancelled = true; };
  }, []);

  async function hrLogin(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      const res = publicDemo ? await post('/auth/demo-login', {}) : await post('/auth/login', { email, password });
      setSession(res.token, 'user');
      toast('Signed in as HR.');
      onDone();
      navigate('hr/overview');
    } catch (err: any) {
      setError(err.message || 'Sign in failed.');
    } finally {
      setBusy(false);
    }
  }

  async function candidateLogin(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      const res = await post('/auth/candidate-login', { email: candEmail, reference });
      setSession(res.token, 'candidate');
      toast('Signed in to the candidate portal.');
      onDone();
      navigate('portal');
    } catch (err: any) {
      setError(err.message || 'Sign in failed.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto grid min-h-screen w-full max-w-5xl items-start gap-6 px-4 py-10 md:grid-cols-2">
      <div className="md:col-span-2">
        <div className="flex items-center gap-2">
          <span className="inline-block h-6 w-6 rounded-sm bg-blue-700" aria-hidden="true" />
          <h1 className="text-xl font-semibold tracking-tight">TheNewHR</h1>
          <span className="text-[12px] text-neutral-500">Recruitment operations platform</span>
        </div>
        <p className="mt-2 max-w-3xl text-[13px] text-neutral-600">
          Multi-agent recruitment: evidence review with exact citations, validated assessments, online examinations,
          group discussions, authorized communication and reply monitoring. Consequential decisions stay with human HR.
        </p>
      </div>
      {error && <div className="md:col-span-2"><ErrorBox message={error} /></div>}
      <Card title="HR sign in">
        {publicDemo ? (
          <form onSubmit={hrLogin} className="space-y-3">
            <Notice tone="blue">
              Public demonstration. You get a private, isolated synthetic workspace: other visitors cannot see your
              campaigns, candidates, assessments or messages. Do not enter real personal information. Emails are
              simulated, sessions are short, and unused workspaces expire automatically.
            </Notice>
            <button className="btn btn-primary w-full" disabled={busy} type="submit">{busy ? 'Opening…' : 'Enter the demo as a recruiter'}</button>
            <p className="text-[12px] text-neutral-500">
              To try the candidate side, apply to an open role on the right; you receive an application reference to sign in with.
            </p>
          </form>
        ) : (
        <form onSubmit={hrLogin} className="space-y-3">
          <Field label="Work email">
            <input className="input" type="email" value={email} autoComplete="username" onChange={(e) => setEmail(e.target.value)} required />
          </Field>
          <Field label="Password">
            <input className="input" type="password" value={password} autoComplete="current-password" onChange={(e) => setPassword(e.target.value)} required />
          </Field>
          <button className="btn btn-primary w-full" disabled={busy} type="submit">{busy ? 'Signing in…' : 'Sign in to HR Command Center'}</button>
          {localDemo ? <Notice tone="blue">
            Local demo account: <code>hr@thenewhr.local</code> / <code>demo1234</code>.
            <button className="link ml-2" type="button" onClick={() => { setEmail('hr@thenewhr.local'); setPassword('demo1234'); }}>Use demo login</button>
          </Notice> : <p className="text-[12px] text-neutral-500">Use the private credentials supplied by your administrator.</p>}
        </form>
        )}
      </Card>
      <Card title="Candidate portal sign in">
        <form onSubmit={candidateLogin} className="space-y-3">
          <Field label="Email address used in your application">
            <input className="input" type="email" value={candEmail} onChange={(e) => setCandEmail(e.target.value)} required />
          </Field>
          <Field label="Application reference" hint="For example NH-4F2A9C. You receive it in the acknowledgement email.">
            <input className="input font-mono uppercase" value={reference} onChange={(e) => setReference(e.target.value.toUpperCase())} required />
          </Field>
          <button className="btn btn-primary w-full" disabled={busy} type="submit">{busy ? 'Signing in…' : 'Open candidate portal'}</button>
          <p className="text-[12px] text-neutral-500">
            New candidate? <a className="link" href="#/portal/openings" onClick={() => navigate('portal/openings')}>View open roles and apply</a>.
          </p>
        </form>
      </Card>
      <div className="md:col-span-2">
        <Notice tone="amber">
          Demonstration build: use synthetic data only. Do not upload actual applicant resumes or personal information.
          External services are labelled local, simulated or configured. Consequential decisions require human approval.
          {codingDisabled && ' Coding execution is disabled in this hosted demo; isolated code judging requires the full VM deployment.'}
        </Notice>
      </div>
    </main>
  );
}

export default function App() {
  const [route, setRoute] = useState(window.location.hash.replace(/^#\/?/, ''));
  const [me, setMe] = useState<any>(null);
  const [checking, setChecking] = useState(true);

  useEffect(() => {
    const onHash = () => setRoute(window.location.hash.replace(/^#\/?/, ''));
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  useEffect(() => {
    let cancelled = false;
    if (!getToken()) {
      setMe(null);
      setChecking(false);
      return;
    }
    get('/auth/me')
      .then((data) => { if (!cancelled) setMe(data); })
      // api.ts clears the session on a real 401. An aborted or failed request must not sign the user out.
      .catch(() => { if (!cancelled) setMe(null); })
      .finally(() => { if (!cancelled) setChecking(false); });
    return () => { cancelled = true; };
  }, [route, checking]);

  const navigate = useCallback((path: string) => {
    window.location.hash = '#/' + path.replace(/^#?\/?/, '');
  }, []);

  const refreshAuth = useCallback(() => {
    setChecking(true);
    if (getToken()) {
      get('/auth/me').then(setMe).catch(() => setMe(null)).finally(() => setChecking(false));
    }
  }, []);

  const logout = useCallback(() => {
    // Revoke the token on the server; the browser copy is cleared either way.
    post('/auth/logout').catch(() => {}).finally(() => clearSession());
    clearSession();
    setMe(null);
    navigate('login');
  }, [navigate]);

  if (checking) return <Loading />;
  if (route.startsWith('portal/openings') && (!me || me.kind === 'candidate')) {
    return <PublicOpenings me={me} navigate={navigate} onLogout={me ? logout : undefined} />;
  }
  if (!me || route.startsWith('login')) {
    return <Login navigate={navigate} onDone={() => { setChecking(true); }} />;
  }
  if (me.kind === 'user') {
    return <HrApp me={me} route={route} navigate={navigate} onLogout={logout} />;
  }
  if (me.kind === 'candidate') {
    return <PortalApp me={me} route={route} navigate={navigate} onLogout={logout} />;
  }
  clearSession();
  return <Login navigate={navigate} onDone={() => setChecking(true)} />;
}
