import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, formatDate, formatTime, get, label, post, patch } from './api';
import { InterviewsPage, ObservabilityPage, WrittenAnswers } from './hrExtra';
import { Badge, Card, Empty, ErrorBox, Field, KeyValue, Loading, Modal, Notice, Stat, StatusBadge, Tabs, useToast } from './ui';

const NAV: [string, string][] = [
  ['overview', 'Overview'],
  ['campaigns', 'Campaigns'],
  ['candidates', 'Candidates'],
  ['workspace', 'Supervisor'],
  ['evaluations', 'Evaluations'],
  ['assessments', 'Assessments'],
  ['interviews', 'Interviews'],
  ['communications', 'Communications'],
  ['agents', 'Agent Operations'],
  ['observability', 'Observability'],
  ['settings', 'Settings'],
];

export function HrApp({ me, route, navigate, onLogout }: { me: any; route: string; navigate: (p: string) => void; onLogout: () => void }) {
  const parts = route.split('/').filter(Boolean);
  const section = parts[1] || 'overview';
  const subId = parts[2] || '';
  const overview = useQuery({ queryKey: ['overview'], queryFn: () => get('/overview') });
  const frontend = overview.data?.frontend || {};
  return (
    <div className="min-h-screen lg:pl-[212px]">
      {/* Sidebar on laptop and desktop; a compact top bar with a scrolling nav below that. */}
      <header className="sticky top-0 z-30 border-b border-neutral-300 bg-white lg:fixed lg:inset-y-0 lg:left-0 lg:w-[212px] lg:border-b-0 lg:border-r">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-3 py-2 lg:h-full lg:flex-col lg:flex-nowrap lg:items-stretch lg:gap-0 lg:px-0 lg:py-0">
          <button className="flex items-center gap-2 text-left lg:border-b lg:border-neutral-300 lg:px-4 lg:py-3" onClick={() => navigate('hr/overview')}>
            <span className="inline-block h-4 w-4 bg-blue-700" aria-hidden="true" />
            <span className="text-[14px] font-semibold tracking-tight">TheNewHR</span>
            <span className="hidden text-[12px] text-neutral-600 sm:inline lg:hidden">HR Command Center</span>
          </button>
          <nav aria-label="Primary" className="order-last -mx-1 flex w-full gap-0.5 overflow-x-auto pb-0.5 lg:order-none lg:mx-0 lg:flex-1 lg:flex-col lg:overflow-y-auto lg:overflow-x-visible lg:px-2 lg:py-2">
            {NAV.map(([id, text]) => (
              <a
                key={id}
                href={`#/hr/${id}`}
                aria-current={section === id ? 'page' : undefined}
                className={`whitespace-nowrap rounded-[3px] px-2.5 py-1.5 text-[13px] font-medium lg:border-l-2 lg:rounded-none ${section === id ? 'bg-neutral-100 text-neutral-950 lg:border-blue-700' : 'text-neutral-700 hover:bg-neutral-100 hover:text-neutral-950 lg:border-transparent'}`}
              >
                {text}
              </a>
            ))}
          </nav>
          <div className="ml-auto flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] lg:ml-0 lg:flex-col lg:items-start lg:gap-1.5 lg:border-t lg:border-neutral-300 lg:px-4 lg:py-3">
            <Badge tone={frontend.smtp_live ? 'badge-green' : 'badge-amber'}>{frontend.smtp_live ? 'SMTP live' : 'Local outbox (simulated)'}</Badge>
            <Badge tone={frontend.future_agi_observe ? 'badge-green' : 'badge-blue'}>{frontend.future_agi_observe ? 'Future AGI Observe on' : 'Future AGI local evaluation'}</Badge>
            <span className="text-neutral-700">{me.name} <span className="text-neutral-600">({me.role.replace('_', ' ')})</span></span>
            <button className="btn" onClick={onLogout}>Sign out</button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-[1400px] px-4 py-4 lg:px-6">
        {section === 'overview' && <OverviewPage navigate={navigate} />}
        {section === 'campaigns' && (subId ? <CampaignPage id={subId} navigate={navigate} /> : <CampaignsPage navigate={navigate} />)}
        {section === 'candidates' && (subId ? <CandidatePage id={subId} navigate={navigate} /> : <CandidatesPage navigate={navigate} />)}
        {section === 'workspace' && <WorkspacePage />}
        {section === 'evaluations' && <EvaluationsPage />}
        {section === 'assessments' && <AssessmentsPage />}
        {section === 'interviews' && <InterviewsPage />}
        {section === 'observability' && <ObservabilityPage />}
        {section === 'communications' && <CommunicationsPage />}
        {section === 'agents' && <AgentsPage />}
        {section === 'settings' && <SettingsPage />}
      </main>
    </div>
  );
}

function PageHead({ title, subtitle, children }: { title: string; subtitle?: string; children?: React.ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-[16px] font-semibold tracking-tight text-neutral-950">{title}</h1>
        {subtitle && <p className="max-w-3xl text-[12.5px] text-neutral-600">{subtitle}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

function useCampaignList() {
  return useQuery({ queryKey: ['campaigns'], queryFn: () => get('/campaigns') });
}

function CampaignSelect({ value, onChange, allowAll = false }: { value: string; onChange: (id: string) => void; allowAll?: boolean }) {
  const list = useCampaignList();
  const campaigns = list.data?.campaigns || [];
  useEffect(() => {
    if (!value && campaigns.length && !allowAll) onChange(campaigns[0].id);
  }, [campaigns, value, allowAll, onChange]);
  return (
    <label className="flex min-w-0 max-w-full items-center gap-2 text-[12.5px] text-neutral-600">
      Campaign
      <select className="input !w-auto min-w-0 max-w-[calc(100vw-8rem)] sm:max-w-full sm:min-w-[220px]" value={value} onChange={(e) => onChange(e.target.value)} aria-label="Select campaign">
        {allowAll && <option value="">All campaigns</option>}
        {campaigns.map((c: any) => (
          <option key={c.id} value={c.id}>{c.job_title} · {c.company_name} ({label(c.state)})</option>
        ))}
      </select>
    </label>
  );
}

// ---------------------------------------------------------------------------
// Overview
// ---------------------------------------------------------------------------

function OverviewPage({ navigate }: { navigate: (p: string) => void }) {
  const { data, isLoading, error } = useQuery({ queryKey: ['overview'], queryFn: () => get('/overview') });
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox message={(error as Error).message} />;
  return (
    <>
      <PageHead title="Overview" subtitle="Live recruitment operations across your organisation." />
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-7">
        <Stat label="Active campaigns" value={data.active_campaigns.length} />
        <Stat label="Applications" value={data.applications_received} />
        <Stat label="Assessments completed" value={data.assessments_completed} />
        <Stat label="Upcoming sessions" value={data.upcoming_sessions} />
        <Stat label="Pending human decisions" value={data.pending_human_decisions} />
        <Stat label="Candidate replies" value={data.candidate_replies} />
        <Stat label="Remaining openings" value={data.remaining_openings} />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card title="Active campaigns" actions={<button className="btn btn-primary" onClick={() => navigate('hr/campaigns')}>Open campaigns</button>}>
          {data.active_campaigns.length === 0 ? (
            <Empty title="No active campaigns">Create a campaign from a natural-language objective in Campaigns.</Empty>
          ) : (
            <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content"><table className="w-full">
              <thead><tr><th className="th">Role</th><th className="th">State</th><th className="th">Applications</th><th className="th">Openings</th><th className="th">Replies</th><th className="th" /></tr></thead>
              <tbody>
                {data.active_campaigns.map((c: any) => (
                  <tr key={c.id}>
                    <td className="td"><a className="link font-medium" href={`#/hr/campaigns/${c.id}`}>{c.job_title}</a><div className="text-[12px] text-neutral-500">{c.name}</div></td>
                    <td className="td"><StatusBadge status={c.state} /></td>
                    <td className="td tabular-nums">{c.applications}</td>
                    <td className="td tabular-nums">{c.openings}</td>
                    <td className="td tabular-nums">{c.candidate_replies}</td>
                    <td className="td"><button className="btn" onClick={() => navigate(`hr/campaigns/${c.id}`)}>Open</button></td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}
        </Card>
        <Card title="Recent agent runs">
          {data.recent_runs.length === 0 ? <Empty title="No agent runs yet" /> : (
            <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content"><table className="w-full">
              <thead><tr><th className="th">Trigger</th><th className="th">Status</th><th className="th">Started</th><th className="th">Finished</th></tr></thead>
              <tbody>
                {data.recent_runs.map((r: any) => (
                  <tr key={r.id}>
                    <td className="td">{label(r.trigger)}</td>
                    <td className="td"><StatusBadge status={r.status} /></td>
                    <td className="td">{formatTime(r.started_at)}</td>
                    <td className="td">{r.finished_at ? formatTime(r.finished_at) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}
          <div className="mt-3 text-[12px] text-neutral-500">Agent activity comes from the database. Open a campaign to see the full execution trace in Agent Operations.</div>
        </Card>
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------
// Campaigns
// ---------------------------------------------------------------------------

const DEFAULT_STAGES = ['aptitude', 'group_discussion', 'technical', 'coding'];

function CampaignsPage({ navigate }: { navigate: (p: string) => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const list = useCampaignList();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(
    'Launch a recruitment campaign for 3 software developers. Collect applications until January 10, 2027. Conduct a 45-minute aptitude test, a 20-minute group discussion and a 90-minute technical examination.',
  );
  const [plan, setPlan] = useState<any>(null);
  const [skills, setSkills] = useState('Python, SQL, Docker, Java');
  const [preferred, setPreferred] = useState('');
  const [company, setCompany] = useState('Demo Company (synthetic)');
  const [recruiterName, setRecruiterName] = useState('Recruitment Team');
  const [recruiterEmail, setRecruiterEmail] = useState('recruiter@thenewhr.local');
  const [errors, setErrors] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  async function generatePlan() {
    setBusy(true); setErrors([]);
    try {
      const res = await post('/campaigns/parse', { text });
      setPlan(res.plan);
      setErrors(res.errors || []);
      if (!res.valid) toast('The supervisor found problems in the plan.', 'error');
      else toast('Supervisor generated a plan. Review and edit it.');
    } catch (e: any) { toast(e.message, 'error'); } finally { setBusy(false); }
  }

  function updatePlan(patchValue: any) {
    setPlan((p: any) => ({ ...p, ...patchValue }));
  }
  function updateConfig(section: string, patchValue: any) {
    setPlan((p: any) => ({ ...p, config: { ...p.config, [section]: { ...(p.config?.[section] || {}), ...patchValue } } }));
  }
  function updateWeight(name: string, value: number) {
    setPlan((p: any) => ({ ...p, config: { ...p.config, weights: { ...(p.config?.weights || {}), [name]: value } } }));
  }

  async function createCampaign() {
    if (!plan) return;
    setBusy(true); setErrors([]);
    try {
      const body = {
        name: `${plan.job_title} hiring campaign`,
        company_name: company,
        job_title: plan.job_title,
        description: text,
        openings: Number(plan.openings),
        application_deadline: plan.application_deadline,
        required_skills: skills.split(',').map((s) => s.trim()).filter(Boolean),
        preferred_skills: preferred.split(',').map((s) => s.trim()).filter(Boolean),
        stages: plan.stages,
        config: {
          ...plan.config,
          recruiter: { name: recruiterName, email: recruiterEmail },
          stages: plan.stages,
        },
        source_text: text,
      };
      const created = await post('/campaigns', body);
      toast('Campaign created as draft.');
      qc.invalidateQueries();
      navigate(`hr/campaigns/${created.id}`);
    } catch (e: any) { setErrors([e.message]); toast(e.message, 'error'); } finally { setBusy(false); }
  }

  const weightSum: number = plan ? (Object.values(plan.config?.weights || {}) as any[]).reduce((a, b) => a + Number(b || 0), 0) : 0;

  return (
    <>
      <PageHead title="Campaigns" subtitle="Create campaigns from natural language, review the supervisor plan, and run the recruitment lifecycle.">
        <button className="btn btn-primary" onClick={() => setOpen(true)}>New campaign</button>
      </PageHead>
      <Card>
        {list.isLoading ? <Loading /> : (list.data?.campaigns || []).length === 0 ? (
          <Empty title="No campaigns yet">Use New campaign to convert a recruitment objective into an editable plan.</Empty>
        ) : (
          <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content">
            <table className="w-full min-w-[720px]">
              <thead><tr><th className="th">Campaign</th><th className="th">Role</th><th className="th">State</th><th className="th">Openings</th><th className="th">Deadline</th><th className="th">Created</th><th className="th" /></tr></thead>
              <tbody>
                {list.data.campaigns.map((c: any) => (
                  <tr key={c.id}>
                    <td className="td font-medium">{c.name}</td>
                    <td className="td">{c.job_title}</td>
                    <td className="td"><StatusBadge status={c.state} /></td>
                    <td className="td tabular-nums">{c.openings}</td>
                    <td className="td">{c.application_deadline || '—'}</td>
                    <td className="td">{formatDate(c.created_at)}</td>
                    <td className="td"><button className="btn" onClick={() => navigate(`hr/campaigns/${c.id}`)}>Open workspace</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {open && (
        <Modal title="New recruitment campaign" onClose={() => setOpen(false)} footer={
          <>
            <button className="btn" onClick={() => setOpen(false)}>Close</button>
            {plan && <button className="btn btn-primary" disabled={busy} onClick={createCampaign}>Create draft campaign</button>}
          </>
        }>
          <div className="space-y-3">
            <Field label="Recruitment objective (natural language)" hint="The Supervisor Agent extracts role, openings, deadline, stages and durations. Review every field before creation.">
              <textarea className="input min-h-[94px]" value={text} onChange={(e) => setText(e.target.value)} />
            </Field>
            <button className="btn btn-primary" onClick={generatePlan} disabled={busy || text.trim().length < 8}>{busy ? 'Planning…' : 'Generate plan with Supervisor Agent'}</button>
            {errors.length > 0 && <ErrorBox message={errors.join(' ')} />}
            {plan && (
              <div className="space-y-3 border-t border-neutral-200 pt-3">
                {plan.deployment_notice && <Notice tone="amber">{plan.deployment_notice}</Notice>}
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Job title"><input className="input" value={plan.job_title} onChange={(e) => updatePlan({ job_title: e.target.value })} /></Field>
                  <Field label="Openings"><input className="input" type="number" min={1} max={500} value={plan.openings} onChange={(e) => updatePlan({ openings: Number(e.target.value) })} /></Field>
                  <Field label="Application deadline"><input className="input" type="date" value={plan.application_deadline} onChange={(e) => updatePlan({ application_deadline: e.target.value })} /></Field>
                  <Field label="Company"><input className="input" value={company} onChange={(e) => setCompany(e.target.value)} /></Field>
                  <Field label="Required skills (comma separated)"><input className="input" value={skills} onChange={(e) => setSkills(e.target.value)} /></Field>
                  <Field label="Preferred skills (comma separated)"><input className="input" value={preferred} onChange={(e) => setPreferred(e.target.value)} /></Field>
                  <Field label="Recruiter name"><input className="input" value={recruiterName} onChange={(e) => setRecruiterName(e.target.value)} /></Field>
                  <Field label="Recruiter contact email"><input className="input" type="email" value={recruiterEmail} onChange={(e) => setRecruiterEmail(e.target.value)} /></Field>
                </div>
                <div>
                  <div className="label">Stages</div>
                  <div className="flex flex-wrap gap-3">
                    {DEFAULT_STAGES.map((s) => (
                      <label key={s} className="flex items-center gap-1.5 text-[13px] capitalize">
                        <input type="checkbox" checked={plan.stages.includes(s)} disabled={s === 'coding' && !!plan.deployment_notice} onChange={(e) => updatePlan({ stages: e.target.checked ? [...plan.stages, s] : plan.stages.filter((x: string) => x !== s) })} />
                        {s.replace('_', ' ')}
                      </label>
                    ))}
                  </div>
                </div>
                <div className="grid gap-3 sm:grid-cols-3">
                  <Field label="Aptitude minutes"><input className="input" type="number" value={plan.config?.aptitude?.duration_minutes ?? 45} onChange={(e) => updateConfig('aptitude', { duration_minutes: Number(e.target.value) })} /></Field>
                  <Field label="Aptitude questions"><input className="input" type="number" value={plan.config?.aptitude?.question_count ?? 10} onChange={(e) => updateConfig('aptitude', { question_count: Number(e.target.value) })} /></Field>
                  <Field label="Aptitude negative marks"><input className="input" type="number" step="0.25" min={0} value={plan.config?.aptitude?.negative_marking ?? 0} onChange={(e) => updateConfig('aptitude', { negative_marking: Number(e.target.value) })} /></Field>
                  <Field label="Group discussion minutes"><input className="input" type="number" value={plan.config?.group_discussion?.duration_minutes ?? 20} onChange={(e) => updateConfig('group_discussion', { duration_minutes: Number(e.target.value) })} /></Field>
                  <Field label="Group size"><input className="input" type="number" min={2} max={10} value={plan.config?.group_discussion?.group_size ?? 4} onChange={(e) => updateConfig('group_discussion', { group_size: Number(e.target.value) })} /></Field>
                  <Field label="Technical minutes"><input className="input" type="number" value={plan.config?.technical?.duration_minutes ?? 90} onChange={(e) => updateConfig('technical', { duration_minutes: Number(e.target.value) })} /></Field>
                  <Field label="Technical questions (incl. coding)"><input className="input" type="number" min={3} max={30} value={plan.config?.technical?.question_count ?? 8} onChange={(e) => updateConfig('technical', { question_count: Number(e.target.value) })} /></Field>
                  <Field label="Coding problems"><input className="input" type="number" min={0} max={4} value={plan.config?.technical?.coding_count ?? 2} disabled={!!plan.deployment_notice} onChange={(e) => updateConfig('technical', { coding_count: Number(e.target.value) })} /></Field>
                </div>
                <div>
                  <div className="label">Assessment weights (must total 1.0 — current {weightSum.toFixed(2)})</div>
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {['aptitude', 'technical', 'coding', 'discussion'].map((k) => (
                      <label key={k} className="text-[12px] capitalize">
                        {k}
                        <input className="input mt-1" type="number" step="0.05" min={0} max={1} value={plan.config?.weights?.[k] ?? 0} disabled={k === 'coding' && !!plan.deployment_notice} onChange={(e) => updateWeight(k, Number(e.target.value))} />
                      </label>
                    ))}
                  </div>
                  {Math.abs(weightSum - 1) > 0.001 && <div className="mt-1 text-[12px] text-red-700">Weights must add up to 1.0.</div>}
                </div>
                <Notice tone="blue">Plan source: Supervisor Agent (deterministic local planner). Stages: {plan.stages.join(', ') || 'none'}.</Notice>
              </div>
            )}
          </div>
        </Modal>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Campaign workspace
// ---------------------------------------------------------------------------

function CampaignPage({ id, navigate }: { id: string; navigate: (p: string) => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { data, isLoading, error } = useQuery({ queryKey: ['campaign', id], queryFn: () => get(`/campaigns/${id}`) });
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState(true);
  const [tab, setTab] = useState('overview');
  const [confirmFinalize, setConfirmFinalize] = useState(false);

  if (isLoading) return <Loading />;
  if (error) return <ErrorBox message={(error as Error).message} />;
  const c = data.campaign;
  const next = data.next;
  const counts = data.counts;
  const openings = data.openings;

  async function run(fn: () => Promise<any>, ok: (res: any) => string) {
    setBusy(true);
    try {
      const res = await fn();
      toast(ok(res));
      await qc.invalidateQueries();
    } catch (e: any) {
      toast(e.message || 'The action failed.', 'error');
    } finally { setBusy(false); }
  }

  const canAct = c.state !== 'completed' && c.state !== 'cancelled';

  return (
    <>
      <PageHead title={c.job_title} subtitle={`${c.name} · ${c.company_name}`}>
        <a className="btn" href="#/hr/campaigns">Back to campaigns</a>
        <StatusBadge status={c.state} />
      </PageHead>
      {next && (
        <div className="mb-4">
          <Notice tone={next.waiting_for === 'human' ? 'blue' : 'neutral'}>
            <strong>Supervisor next step:</strong> {next.label}
            {next.pending && next.pending.length > 0 && <span> · Pending: {next.pending.join(', ')}</span>}
          </Notice>
          {canAct && ['evidence_review', 'generate_assessments', 'send_invitations', 'compile_reports'].includes(next.action) && (
            <button className="btn btn-primary mt-2" disabled={busy} title="Runs routine stages only. It stops at every shortlist and selection decision."
              onClick={() => run(() => post(`/campaigns/${id}/advance`), (r) =>
                (r.steps.length ? r.steps.map((s: any) => s.note).join(' ') : 'Nothing to run.') + ` Stopped at: ${r.stopped_at.label}`)}>
              {busy ? 'Supervisor is working…' : 'Let the Supervisor continue'}
            </button>
          )}
        </div>
      )}
      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label="Applications" value={counts.applications} />
        <Stat label="Shortlisted" value={counts.shortlisted} />
        <Stat label="Selected" value={counts.selected} />
        <Stat label="Exams published" value={counts.exams_published} />
        <Stat label="Sessions completed" value={`${counts.sessions_completed}/${counts.sessions}`} />
        <Stat label="Remaining openings" value={openings.remaining_vacancies} hint={`${openings.confirmed_selections} of ${openings.openings} confirmed`} />
      </div>
      <div className="mb-4">
        <Tabs tabs={[{ id: 'overview', label: 'Workspace' }, { id: 'controls', label: 'Controls & intake' }, { id: 'exceptions', label: `Exceptions` }]} active={tab} onChange={setTab} />
      </div>
      {tab === 'overview' && (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-4 lg:col-span-2">
            <Card title="Candidates" actions={<button className="btn" onClick={() => navigate('hr/candidates')}>Open candidates view</button>}>
              {data.applications?.length === 0 ? <Empty title="No applications yet">Add candidates from Controls & intake or share the candidate portal link (#/portal/openings).</Empty> : null}
              <CampaignCandidatesTable campaignId={id} navigate={navigate} />
            </Card>
            <Card title="Campaign configuration">
              <KeyValue rows={[
                ['Deadline', c.application_deadline || '—'],
                ['Required skills', (c.required_skills || []).join(', ') || '—'],
                ['Preferred skills', (c.preferred_skills || []).join(', ') || '—'],
                ['Stages', (c.plan?.stages || []).join(', ') || '—'],
                ['Aptitude', `${c.config?.aptitude?.duration_minutes ?? 45} min · ${c.config?.aptitude?.question_count ?? 10} questions · negative ${c.config?.aptitude?.negative_marking ?? 0}`],
                ['Group discussion', `${c.config?.group_discussion?.duration_minutes ?? 20} min · group size ${c.config?.group_discussion?.group_size ?? 4} · text room`],
                ['Technical', `${c.config?.technical?.duration_minutes ?? 90} min · ${c.config?.technical?.question_count ?? 8} questions · ${c.config?.technical?.coding_count ?? 2} coding`],
                ['Weights', Object.entries(c.config?.weights || {}).map(([k, v]) => `${k} ${v}`).join(' · ')],
                ['Recruiter', `${c.config?.recruiter?.name || '—'} · ${c.config?.recruiter?.email || '—'}`],
                ['Accommodations', c.config?.accommodations || '—'],
              ]} />
            </Card>
          </div>
          <div className="space-y-4">
            <Card title="Openings">
              <KeyValue rows={[
                ['Authorized openings', openings.openings],
                ['Confirmed selections', openings.confirmed_selections],
                ['Pending offers', openings.pending_offers],
                ['Accepted offers', openings.accepted_offers],
                ['Declined offers', openings.declined_offers],
                ['Not selected', openings.not_selected],
                ['Remaining vacancies', openings.remaining_vacancies],
              ]} />
            </Card>
            <Card title="Recent runs">
              {(data.runs || []).slice(0, 8).map((r: any) => (
                <div key={r.id} className="flex items-center justify-between gap-2 border-b border-neutral-100 py-1.5 last:border-0">
                  <div className="min-w-0">
                    <div className="truncate text-[13px]">{label(r.trigger)}</div>
                    <div className="text-[11px] text-neutral-500">{formatTime(r.started_at)} · {r.id}</div>
                  </div>
                  <StatusBadge status={r.status} />
                </div>
              ))}
              <div className="mt-2"><a className="link text-[12.5px]" href={`#/hr/agents`}>Open Agent Operations</a></div>
            </Card>
          </div>
        </div>
      )}
      {tab === 'controls' && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Campaign controls">
            <div className="space-y-3">
              {c.state === 'draft' && <button className="btn btn-primary" disabled={busy} onClick={() => run(() => post(`/campaigns/${id}/activate`), () => 'Campaign activated and accepting applications.')}>Activate campaign</button>}
              {['accepting_applications', 'evidence_review'].includes(c.state) && (
                <button className="btn btn-primary" disabled={busy} onClick={() => run(() => post(`/campaigns/${id}/evidence-review`), (r) => `Evidence review finished for ${r.processed} application(s).`)}>Run ProofScreen + SkillVerify evidence review</button>
              )}
              {['evidence_review', 'shortlisted', 'assessments_in_progress'].includes(c.state) && (
                <div className="rounded border border-neutral-200 p-3">
                  <div className="mb-2 text-[13px] font-medium">Assessments</div>
                  <label className="mb-2 flex items-center gap-2 text-[12.5px] text-neutral-700">
                    <input type="checkbox" checked={fault} onChange={(e) => setFault(e.target.checked)} />
                    Run self-correction demo fixture (injects one wrong answer key; verifier + critic catch it, generator corrects it)
                  </label>
                  <div className="flex flex-wrap gap-2">
                    <button className="btn" disabled={busy} onClick={() => run(() => post(`/campaigns/${id}/assessments/generate`, { kind: 'aptitude', demo_fault: fault }), (r) => `Aptitude paper published (${r.corrections} correction(s)).`)}>Generate aptitude paper</button>
                    <button className="btn" disabled={busy} onClick={() => run(() => post(`/campaigns/${id}/assessments/generate`, { kind: 'technical' }), () => 'Technical paper generated, validated and published.')}>Generate technical paper</button>
                    <a className="btn" href="#/hr/assessments">Open Assessment studio</a>
                  </div>
                </div>
              )}
              {['evidence_review', 'shortlisted', 'assessments_in_progress'].includes(c.state) && (
                <div className="rounded border border-neutral-200 p-3">
                  <div className="mb-2 text-[13px] font-medium">Groups, invitations and review</div>
                  <div className="flex flex-wrap gap-2">
                    <button className="btn" disabled={busy} onClick={() => run(() => post(`/campaigns/${id}/gd-groups`, {}), (r) => `${r.groups.length} group(s) created; ${r.invitations_sent} invitation(s) sent.`)}>Create GD groups & send invitations</button>
                    <button className="btn" disabled={busy} onClick={() => run(async () => {
                      const res = await get(`/campaigns/${id}/gd-groups`);
                      let ended = 0;
                      for (const g of res.groups) {
                        if (g.session_status !== 'completed') { await post(`/gd/${g.id}/end`); ended += 1; }
                      }
                      return { ended, total: res.groups.length };
                    }, (r) => r.ended ? `${r.ended} open group discussion session(s) ended with factual summaries.` : `All ${r.total} group session(s) were already ended.`)}>End open GD sessions</button>
                    <button className="btn btn-primary" disabled={busy} onClick={() => { if (window.confirm('Authorize assessment invitations for all shortlisted candidates? Invitations go to the local outbox.')) run(() => post(`/campaigns/${id}/invitations`, { confirm: true }), (r) => `${r.sent} invitation(s) sent, ${r.skipped} skipped (no duplicates).`); }}>Authorize assessment invitations</button>
                  </div>
                </div>
              )}
              {['assessments_in_progress', 'final_review'].includes(c.state) && (
                <button className="btn btn-primary" disabled={busy} onClick={() => run(() => post(`/campaigns/${id}/final-review`), (r) => `${r.reports.length} assessment report(s) compiled. Final review is open.`)}>Compile reports & open final review</button>
              )}
              {c.state === 'final_review' && (
                <button className="btn btn-primary" disabled={busy} onClick={() => setConfirmFinalize(true)}>Finalize selection & send authorized outcomes</button>
              )}
              {canAct && c.state !== 'paused' && (
                <button className="btn" disabled={busy} onClick={() => run(() => post(`/campaigns/${id}/pause`), () => 'Campaign paused.')}>Pause campaign</button>
              )}
              {c.state === 'paused' && (
                <button className="btn btn-primary" disabled={busy} onClick={() => run(() => post(`/campaigns/${id}/resume`), () => 'Campaign resumed.')}>Resume campaign</button>
              )}
              {canAct && (
                <button className="btn btn-danger" disabled={busy} onClick={() => { if (window.confirm('Cancel this campaign?')) run(() => post(`/campaigns/${id}/cancel`), () => 'Campaign cancelled.'); }}>Cancel campaign</button>
              )}
              {['awaiting_responses', 'final_review', 'assessments_in_progress', 'evidence_review', 'accepting_applications'].includes(c.state) && (
                <button className="btn" disabled={busy} onClick={() => { if (window.confirm('Mark this campaign as completed?')) run(() => post(`/campaigns/${id}/complete`), () => 'Campaign completed.'); }}>Complete campaign</button>
              )}
              <div className="text-[12px] text-neutral-500">Consequential communications require explicit confirmation. The agent system never selects or rejects candidates.</div>
            </div>
          </Card>
          <IntakePanel campaignId={id} />
        </div>
      )}
      {tab === 'exceptions' && <ExceptionsPanel campaignId={id} />}
      {confirmFinalize && (
        <Modal title="Confirm authorized outcomes" onClose={() => setConfirmFinalize(false)} footer={
          <>
            <button className="btn" onClick={() => setConfirmFinalize(false)}>Cancel</button>
            <button className="btn btn-primary" disabled={busy} onClick={() => { setConfirmFinalize(false); run(() => post(`/campaigns/${id}/finalize`, { confirm: true }), (r) => `${r.sent} outcome message(s) sent to the outbox.`); }}>Confirm and send outcomes</button>
          </>
        }>
          <p className="text-[13px]">Selected candidates receive a selection communication. Other shortlisted candidates receive an application closure message. Messages use the configured recruiter context and are sent once only.</p>
          <div className="mt-2"><Notice tone="amber">These messages are sent to the local simulated outbox unless SMTP is configured. Check each candidate's human review notes before you confirm.</Notice></div>
        </Modal>
      )}
    </>
  );
}

function CampaignCandidatesTable({ campaignId, navigate }: { campaignId: string; navigate: (p: string) => void }) {
  const { data, isLoading } = useQuery({ queryKey: ['campaign-apps', campaignId], queryFn: () => get(`/campaigns/${campaignId}/applications`) });
  if (isLoading) return <Loading />;
  const apps = data?.applications || [];
  if (apps.length === 0) return null;
  return (
    <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content">
      <table className="w-full min-w-[680px]">
        <thead><tr><th className="th">Reference</th><th className="th">Candidate</th><th className="th">Status</th><th className="th">Evidence</th><th className="th">Assessments</th><th className="th" /></tr></thead>
        <tbody>
          {apps.map((a: any) => (
            <tr key={a.id}>
              <td className="td font-mono text-[12px]">{a.reference}</td>
              <td className="td"><div className="font-medium">{a.candidate?.name}</div><div className="text-[12px] text-neutral-500">{a.candidate?.email}</div></td>
              <td className="td"><StatusBadge status={a.status} /></td>
              <td className="td whitespace-nowrap tabular-nums">{a.coverage?.covered}/{a.coverage?.total} covered</td>
              <td className="td">{a.assessments.length ? a.assessments.map((r: any) => <span key={r.kind} className="mr-1 badge">{r.kind} {r.score}/{r.max_score}</span>) : <span className="text-neutral-500">—</span>}</td>
              <td className="td"><button className="btn" onClick={() => navigate(`hr/candidates/${a.id}`)}>Open workspace</button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function IntakePanel({ campaignId }: { campaignId: string }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [institution, setInstitution] = useState('');
  const [accommodations, setAccommodations] = useState('');
  const [text, setText] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const form = new FormData();
      form.set('name', name); form.set('email', email); form.set('phone', phone);
      form.set('institution', institution); form.set('accommodations', accommodations); form.set('resume_text', text);
      if (file) form.set('resume', file);
      const res = await api(`/campaigns/${campaignId}/applications/upload`, { method: 'POST', form });
      toast(`Application ${res.reference} added. Acknowledgement queued in the local outbox.`);
      setName(''); setEmail(''); setPhone(''); setInstitution(''); setAccommodations(''); setText(''); setFile(null);
      await qc.invalidateQueries();
    } catch (err: any) { toast(err.message, 'error'); } finally { setBusy(false); }
  }

  return (
    <Card title="Add candidate application">
      <form className="space-y-3" onSubmit={submit}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Full name"><input className="input" value={name} onChange={(e) => setName(e.target.value)} required /></Field>
          <Field label="Email"><input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></Field>
          <Field label="Phone (optional)"><input className="input" value={phone} onChange={(e) => setPhone(e.target.value)} /></Field>
          <Field label="Institution (removed from analysis)"><input className="input" value={institution} onChange={(e) => setInstitution(e.target.value)} /></Field>
        </div>
        <Field label="Accommodation request (optional)"><input className="input" value={accommodations} onChange={(e) => setAccommodations(e.target.value)} /></Field>
        <Field label="Résumé text (one achievement per line)" hint="Uploaded PDF/DOCX files are parsed locally. Text is treated as untrusted data; injection lines and identifiers are removed from the analysis copy.">
          <textarea className="input min-h-[120px]" value={text} onChange={(e) => setText(e.target.value)} placeholder="Asha Rao&#10;Example University&#10;Built a Python API for order tracking.&#10;Wrote SQL queries for weekly sales reports." />
        </Field>
        <Field label="Or upload PDF / DOCX / TXT (optional, max 5 MB)"><input className="input" type="file" accept=".pdf,.docx,.txt,.md" onChange={(e) => setFile(e.target.files?.[0] || null)} /></Field>
        <button className="btn btn-primary" disabled={busy || !name || !email || (!text && !file)} type="submit">{busy ? 'Adding…' : 'Add application'}</button>
      </form>
    </Card>
  );
}

function ExceptionsPanel({ campaignId }: { campaignId: string }) {
  const { data, isLoading } = useQuery({ queryKey: ['exceptions', campaignId], queryFn: () => get(`/campaigns/${campaignId}/exceptions`) });
  if (isLoading) return <Loading />;
  const items = data?.exceptions || [];
  return (
    <Card title="Pending exceptions">
      {items.length === 0 ? <Empty title="No exceptions" /> : (
        <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content"><table className="w-full">
          <thead><tr><th className="th">Type</th><th className="th">Reference</th><th className="th">Detail</th></tr></thead>
          <tbody>
            {items.map((e: any, i: number) => (
              <tr key={i}>
                <td className="td"><StatusBadge status={e.type} /></td>
                <td className="td font-mono text-[12px]">{e.reference || e.candidate_id || e.run_id || '—'}</td>
                <td className="td">{e.detail || (e.skills || []).join(', ')}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Candidates
// ---------------------------------------------------------------------------

function CandidatesPage({ navigate }: { navigate: (p: string) => void }) {
  const [campaignId, setCampaignId] = useState('');
  const { data, isLoading } = useQuery({
    queryKey: ['campaign-apps', campaignId],
    queryFn: () => get(`/campaigns/${campaignId}/applications`),
    enabled: !!campaignId,
  });
  return (
    <>
      <PageHead title="Candidates" subtitle="Evidence, assessments, discussion evidence, communication history and human review.">
        <CampaignSelect value={campaignId} onChange={setCampaignId} />
      </PageHead>
      <Card>
        {!campaignId ? <Empty title="Select a campaign" /> : isLoading ? <Loading /> : (data?.applications || []).length === 0 ? <Empty title="No candidates in this campaign" /> : (
          <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content">
            <table className="w-full min-w-[720px]">
              <thead><tr><th className="th">Reference</th><th className="th">Candidate</th><th className="th">Status</th><th className="th">Coverage</th><th className="th">Assessments</th><th className="th">Updated</th><th className="th" /></tr></thead>
              <tbody>
                {data.applications.map((a: any) => (
                  <tr key={a.id}>
                    <td className="td font-mono text-[12px]">{a.reference}</td>
                    <td className="td"><div className="font-medium">{a.candidate?.name}</div><div className="text-[12px] text-neutral-500">{a.candidate?.email}</div></td>
                    <td className="td"><StatusBadge status={a.status} /></td>
                    <td className="td tabular-nums">{a.coverage?.covered}/{a.coverage?.total}</td>
                    <td className="td">{a.assessments.length ? a.assessments.map((r: any) => <span key={r.kind} className="mr-1 badge">{r.kind} {r.score}/{r.max_score}</span>) : '—'}</td>
                    <td className="td">{formatDate(a.updated_at)}</td>
                    <td className="td"><button className="btn" onClick={() => navigate(`hr/candidates/${a.id}`)}>Open</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}

function ScoreNote({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] font-medium uppercase tracking-wide text-neutral-500">{label}</div>
      <div className="mt-1 break-words text-[13px]">{children}</div>
    </div>
  );
}

function CandidatePage({ id, navigate }: { id: string; navigate: (p: string) => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { data, isLoading, error } = useQuery({ queryKey: ['application', id], queryFn: () => get(`/applications/${id}`) });
  const [note, setNote] = useState('');
  const [finalChoice, setFinalChoice] = useState('');
  const [confirm, setConfirm] = useState(false);
  const [extra, setExtra] = useState('');
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState('evidence');
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox message={(error as Error).message} />;
  const app = data.application;
  const state = data.state;
  const candidate = app.candidate;

  async function decide(stage: string, decision: string) {
    setBusy(true);
    try {
      await post(`/applications/${id}/review`, { stage, decision, note, confirm: stage === 'final' ? confirm : false });
      toast(`Recorded: ${label(decision)}.`);
      setNote(''); setFinalChoice(''); setConfirm(false);
      await qc.invalidateQueries();
    } catch (e: any) { toast(e.message, 'error'); } finally { setBusy(false); }
  }
  async function applyAccommodation() {
    setBusy(true);
    try {
      const res = await post(`/applications/${id}/accommodation`, { extra_minutes: Number(extra || 0) });
      toast(`Applied ${res.extra_minutes} extra minute(s).`);
      setExtra('');
      await qc.invalidateQueries();
    } catch (e: any) { toast(e.message, 'error'); } finally { setBusy(false); }
  }

  return (
    <>
      <PageHead title={candidate?.name || 'Candidate'} subtitle={`${app.reference} · ${app.campaign_title}`}>
        <a className="btn" href="#/hr/candidates">Back to candidates</a>
        <StatusBadge status={app.status} />
      </PageHead>
      <div className="mb-4 grid gap-4 lg:grid-cols-3">
        <Card title="Candidate application" className="lg:col-span-2">
          <KeyValue rows={[
            ['Name', candidate?.name || '—'], ['Email', candidate?.email || '—'], ['Phone', candidate?.phone || '—'],
            ['Source', label(app.source)], ['Reference', app.reference], ['Accommodations', candidate?.accommodations || 'None'],
            ['Résumé file', data.resume ? `${data.resume.filename} · ${(data.resume.size_bytes / 1024).toFixed(1)} KB · analysis copy redacted: ${data.resume.analysis_redacted ? 'yes' : 'no'}` : '—'],
            ['Campaign state', label(state)],
          ]} />
          <div className="mt-4 flex flex-wrap items-end gap-2 border-t border-neutral-200 pt-3">
            <div className="w-40"><Field label="Extra assessment minutes"><input className="input" type="number" min={0} max={120} value={extra} onChange={(e) => setExtra(e.target.value)} /></Field></div>
            <button className="btn" disabled={busy || extra === ''} onClick={applyAccommodation}>Apply accommodation</button>
          </div>
        </Card>
        <Card title="Human review">
          {state === 'evidence_review' && (
            <div className="space-y-2">
              <Field label="Review note"><textarea className="input min-h-[70px]" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why this shortlist decision?" /></Field>
              <div className="flex flex-wrap gap-2">
                <button className="btn btn-primary" disabled={busy} onClick={() => decide('evidence', 'shortlist')}>Shortlist</button>
                <button className="btn" disabled={busy} onClick={() => decide('evidence', 'hold')}>Hold</button>
                <button className="btn btn-danger" disabled={busy} onClick={() => decide('evidence', 'not_shortlisted')}>Not shortlisted</button>
              </div>
              <p className="text-[12px] text-neutral-500">Human decision. Evidence below is for review only; nothing is ranked or auto-rejected.</p>
            </div>
          )}
          {state === 'final_review' && (
            <div className="space-y-2">
              <Field label="Final review note (required)"><textarea className="input min-h-[70px]" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Reason for the final decision." /></Field>
              <div className="flex flex-wrap gap-3 text-[13px]">
                <label className="flex items-center gap-1.5"><input type="radio" name="final" checked={finalChoice === 'selected'} onChange={() => setFinalChoice('selected')} /> Select</label>
                <label className="flex items-center gap-1.5"><input type="radio" name="final" checked={finalChoice === 'not_selected'} onChange={() => setFinalChoice('not_selected')} /> Not selected</label>
              </div>
              {finalChoice === 'selected' && (
                <label className="flex items-start gap-2 text-[12.5px] text-neutral-700">
                  <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} className="mt-0.5" />
                  I confirm this selection decision and the opening limit.
                </label>
              )}
              <button className="btn btn-primary" disabled={busy || !finalChoice || note.trim().length < 8 || (finalChoice === 'selected' && !confirm)} onClick={() => decide('final', finalChoice)}>Record final decision</button>
            </div>
          )}
          {!['evidence_review', 'final_review'].includes(state) && <p className="text-[13px] text-neutral-600">Review decisions are available during evidence review and final review. Current campaign state: <StatusBadge status={state} />.</p>}
          {data.reviews.length > 0 && (
            <div className="mt-3 border-t border-neutral-200 pt-2">
              {data.reviews.map((r: any) => (
                <div key={r.id} className="border-b border-neutral-100 py-1.5 text-[12.5px] last:border-0">
                  <span className="font-medium capitalize">{r.stage}</span> · {label(r.decision)} <span className="text-neutral-500">· {formatTime(r.created_at)}</span>
                  {r.notes && <div className="text-neutral-600">{r.notes}</div>}
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
      <div className="mb-4">
        <Tabs tabs={[
          { id: 'evidence', label: 'Résumé evidence' }, { id: 'public', label: 'Public evidence' },
          { id: 'assessments', label: 'Assessments & marks' }, { id: 'discussion', label: 'Group discussion' },
          { id: 'comms', label: 'Communications' }, { id: 'events', label: 'Audit' },
        ]} active={tab} onChange={setTab} />
      </div>
      {tab === 'evidence' && (
        <Card title={`ProofScreen requirement coverage · ${data.evidence.coverage.covered}/${data.evidence.coverage.total} covered`}>
          <div className="mb-3 grid grid-cols-2 gap-2 text-[12.5px] sm:grid-cols-5">
            <ScoreNote label="Evidence found">{data.evidence.coverage.evidence_found}</ScoreNote>
            <ScoreNote label="Partial">{data.evidence.coverage.partial}</ScoreNote>
            <ScoreNote label="Ambiguous">{data.evidence.coverage.ambiguous}</ScoreNote>
            <ScoreNote label="Clarification">{data.evidence.coverage.requires_clarification}</ScoreNote>
            <ScoreNote label="No evidence">{data.evidence.coverage.no_evidence}</ScoreNote>
          </div>
          <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content">
            <table className="w-full min-w-[720px]">
              <thead><tr><th className="th">Requirement</th><th className="th">Status</th><th className="th">Verbatim evidence</th><th className="th">Source</th><th className="th">Clarification</th></tr></thead>
              <tbody>
                {data.evidence.rows.map((r: any, i: number) => (
                  <tr key={i}>
                    <td className="td font-medium">{r.skill || r.requirement_text}</td>
                    <td className="td"><StatusBadge status={r.status} /></td>
                    <td className="td">{r.quote ? <span>“{r.quote}”</span> : <span className="text-neutral-500">No qualifying line</span>}</td>
                    <td className="td">{r.line_no ? `Line ${r.line_no}${r.page_no ? ` · page ${r.page_no}` : ''}` : '—'}</td>
                    <td className="td text-[12.5px] text-neutral-600">{r.clarification || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-[12px] text-neutral-500">Every quoted line is checked against the original with Future AGI's local equals evaluator. Missing evidence is a question for human review, never a rejection.</p>
        </Card>
      )}
      {tab === 'public' && (
        <Card title="SkillVerify public source observations">
          {data.public_evidence.length === 0 ? <Empty title="No public evidence investigation yet" /> : data.public_evidence.map((o: any, i: number) => (
            <div key={i} className="mb-3 rounded border border-neutral-200 p-3 last:mb-0">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <StatusBadge status={o.status} />
                <span className="text-[12.5px] text-neutral-600">{o.provider}</span>
                {o.repo_url && <a className="link text-[12.5px]" href={o.repo_url} target="_blank" rel="noreferrer">{o.repo_url}</a>}
                <span className="ml-auto text-[12px] text-neutral-500">Retrieved {formatDate(o.retrieved_at)}</span>
              </div>
              <div className="text-[13px]">Observed languages: {(o.observed_languages || []).join(', ') || 'None observed'}</div>
              <div className="mt-1 text-[12px] text-neutral-500">{o.limitations}</div>
            </div>
          ))}
          <Notice tone="blue">Public repository signals never change résumé evidence coverage. Missing public work is unverified and never penalised. Never executes repository code.</Notice>
        </Card>
      )}
      {tab === 'assessments' && (
        <div className="space-y-4">
          <Card title="Assessment components">
            <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content">
              <table className="w-full min-w-[560px]">
                <thead><tr><th className="th">Component</th><th className="th">Score</th><th className="th">Weight</th><th className="th">Status</th></tr></thead>
                <tbody>
                  {data.components.map((c: any) => (
                    <tr key={c.kind}>
                      <td className="td capitalize font-medium">{c.kind}</td>
                      <td className="td tabular-nums">{c.score === null ? '—' : `${c.score} / ${c.max_score}`}</td>
                      <td className="td tabular-nums">{c.weight}</td>
                      <td className="td"><StatusBadge status={c.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="mt-3 text-[13px]">
              <strong>Objective total:</strong> {data.objective_total === null ? 'Not available (no objective results yet)' : data.objective_total}
              <div className="text-[12px] text-neutral-500">{data.objective_total_note}</div>
            </div>
            {data.missing_assessments.length > 0 && <div className="mt-2"><Notice tone="amber">Missing assessments: {data.missing_assessments.join(', ')}</Notice></div>}
          </Card>
          {data.components.some((c: any) => c.written_answers?.length > 0) && (
            <Card title="Written answers">
              {data.components.filter((c: any) => c.written_answers?.length > 0).map((c: any) => c.written_answers.map((w: any) => (
                <div key={w.question_id} className="mb-3 last:mb-0 text-[13px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium capitalize">{c.kind}</span>
                    <span className="tabular-nums">{w.awarded} / {w.marks}</span>
                    <StatusBadge status={w.confirmed ? 'confirmed' : 'awaiting_review'} />
                    {w.confirmed?.changed && <span className="text-[12px] text-neutral-500">changed by the reviewer from {w.confirmed.suggested}</span>}
                  </div>
                  <ul className="mt-1 list-disc pl-5">
                    {w.criteria.map((k: any) => (
                      <li key={k.id}>{k.description || k.id}: {k.points} / {k.max_points}{k.evidence.map((e: string) => <span key={e} className="text-neutral-600"> — “{e}”</span>)}</li>
                    ))}
                  </ul>
                </div>
              )))}
              {data.components.some((c: any) => c.status === 'awaiting_review') && <Notice tone="amber">Suggested marks. Confirm them in the Assessment studio before the final decision.</Notice>}
            </Card>
          )}
          <Card title="Examination sessions">
            {data.sessions.length === 0 ? <Empty title="No sessions yet">Sessions are created when HR authorizes assessment invitations.</Empty> : (
              <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content"><table className="w-full min-w-[720px]">
                <thead><tr><th className="th">Assessment</th><th className="th">Status</th><th className="th">Started</th><th className="th">Submitted</th><th className="th">Score</th><th className="th">Integrity events</th><th className="th">Session ID</th></tr></thead>
                <tbody>
                  {data.sessions.map((s: any) => (
                    <tr key={s.id}>
                      <td className="td">{s.kind || '—'}</td>
                      <td className="td"><StatusBadge status={s.status} /></td>
                      <td className="td">{formatTime(s.started_at)}</td>
                      <td className="td">{formatTime(s.submitted_at)}</td>
                      <td className="td tabular-nums">{s.score === null ? '—' : `${s.score}/${s.max_score}`}</td>
                      <td className="td">{(s.integrity_events || []).length ? s.integrity_events.map((e: any) => e.type).join(', ') : 'None'}</td>
                      <td className="td font-mono text-[11.5px]">{s.id}</td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            )}
            <p className="mt-2 text-[12px] text-neutral-500">Integrity events are recorded for human review only. No automatic disqualification exists.</p>
          </Card>
          <Card title="Coding submissions">
            {data.coding_submissions.length === 0 ? <Empty title="No coding submissions" /> : (
              <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content"><table className="w-full min-w-[680px]">
                <thead><tr><th className="th">Time</th><th className="th">Language</th><th className="th">Status</th><th className="th">Tests</th><th className="th">Runtime</th><th className="th">Memory</th></tr></thead>
                <tbody>
                  {data.coding_submissions.map((s: any) => (
                    <tr key={s.id}>
                      <td className="td">{formatTime(s.created_at)}</td>
                      <td className="td">{s.language}</td>
                      <td className="td"><StatusBadge status={s.status} /></td>
                      <td className="td tabular-nums">{s.tests_passed}/{s.tests_total}</td>
                      <td className="td tabular-nums">{s.runtime_ms} ms</td>
                      <td className="td tabular-nums">{s.memory_kb} KB</td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            )}
          </Card>
        </div>
      )}
      {tab === 'discussion' && (
        <Card title="Group discussion transcript and factual summary">
          {data.discussion_transcripts.length === 0 ? <Empty title="No group discussion assigned" /> : data.discussion_transcripts.map((g: any) => (
            <div key={g.group_id} className="mb-4 last:mb-0">
              <div className="mb-1 flex flex-wrap items-center gap-2">
                <span className="font-medium">{g.group_name}</span>
                <StatusBadge status={g.status} />
                <span className="text-[12.5px] text-neutral-600">Scheduled {formatDate(g.scheduled_at)} · text room</span>
              </div>
              <div className="mb-2 text-[13px] italic text-neutral-700">{g.topic}</div>
              <div className="max-h-72 space-y-1.5 overflow-y-auto rounded border border-neutral-200 bg-neutral-50 p-3">
                {g.transcript.length === 0 ? <div className="text-[12.5px] text-neutral-500">No messages yet.</div> : g.transcript.map((line: any) => (
                  <div key={line.seq} className="text-[13px]">
                    <span className={`font-medium ${line.role === 'moderator' ? 'text-blue-800' : 'text-neutral-900'}`}>{line.speaker}</span>
                    <span className="ml-1 text-[11px] text-neutral-400">[{formatTime(line.at)}]</span>
                    <div className="whitespace-pre-wrap">{line.text}</div>
                  </div>
                ))}
              </div>
              {g.summary && g.summary.total_contributions !== undefined && (
                <div className="mt-2 text-[12.5px]">
                  <strong>Factual summary:</strong> {g.summary.total_contributions} contributions from {Object.keys(g.summary.contributions_per_speaker || {}).length} participants.
                  {g.summary.participants_without_contribution?.length ? ` No contribution: ${g.summary.participants_without_contribution.join(', ')}.` : ''}
                  <div className="text-[12px] text-neutral-500">{g.summary.moderator_notes}</div>
                </div>
              )}
            </div>
          ))}
        </Card>
      )}
      {tab === 'comms' && (
        <div className="space-y-4">
          <Card title="Communication history">
            {data.messages.length === 0 ? <Empty title="No messages yet" /> : data.messages.map((m: any) => (
              <div key={m.id} className="mb-3 rounded border border-neutral-200 p-3 last:mb-0">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={m.direction === 'inbound' ? 'badge-blue' : m.status?.startsWith('delivered') ? 'badge-green' : 'badge-amber'}>{m.direction === 'inbound' ? 'Received' : label(m.status)}</Badge>
                  <span className="text-[13px] font-medium">{m.subject}</span>
                  <span className="ml-auto text-[12px] text-neutral-500">{formatDate(m.created_at)}</span>
                </div>
                <div className="mt-1 text-[12px] text-neutral-500">{m.from_email} → {m.to_email} · {label(m.kind)} · provider: {m.provider}</div>
                <pre className="mt-2 whitespace-pre-wrap font-sans text-[13px] text-neutral-800">{m.body}</pre>
              </div>
            ))}
          </Card>
          <Card title="Reply notifications">
            {data.notifications.length === 0 ? <Empty title="No reply notifications" /> : data.notifications.map((n: any) => (
              <div key={n.id} className="mb-2 rounded border border-neutral-200 p-3 last:mb-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-[13px]">{n.title}</span>
                  {n.read ? <Badge>Read</Badge> : <Badge tone="badge-blue">New</Badge>}
                  <span className="ml-auto text-[12px] text-neutral-500">{formatDate(n.created_at)}</span>
                </div>
                <div className="mt-1 text-[13px]">{n.body}</div>
                <div className="mt-1 text-[12px] text-neutral-500">Category: {n.payload?.category_label} · confidence {n.payload?.confidence} · Follow-up: {n.payload?.follow_up}</div>
              </div>
            ))}
          </Card>
        </div>
      )}
      {tab === 'events' && (
        <Card title="Audit trail">
          {data.events.length === 0 ? <Empty title="No events" /> : (
            <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content"><table className="w-full">
              <thead><tr><th className="th">Time</th><th className="th">Action</th><th className="th">Actor</th><th className="th">Detail</th></tr></thead>
              <tbody>
                {data.events.map((e: any) => (
                  <tr key={e.id}>
                    <td className="td whitespace-nowrap">{formatTime(e.created_at)}</td>
                    <td className="td">{label(e.action)}</td>
                    <td className="td">{e.actor_type} {e.actor_id ? `· ${e.actor_id}` : ''}</td>
                    <td className="td text-[12px] text-neutral-600">{JSON.stringify(e.detail)}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}
        </Card>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Assessment studio
// ---------------------------------------------------------------------------

function AssessmentsPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const [campaignId, setCampaignId] = useState('');
  const [fault, setFault] = useState(false);
  const [busy, setBusy] = useState(false);
  const { data, isLoading } = useQuery({ queryKey: ['assessments', campaignId], queryFn: () => get(`/campaigns/${campaignId}/assessments`), enabled: !!campaignId });

  async function generate(kind: string) {
    setBusy(true);
    try {
      const res = await post(`/campaigns/${campaignId}/assessments/generate`, { kind, demo_fault: kind === 'aptitude' ? fault : false });
      toast(`${label(kind)} paper published${res.corrections ? ` after ${res.corrections} correction(s)` : ''}.`);
      await qc.invalidateQueries();
    } catch (e: any) { toast(e.message, 'error'); } finally { setBusy(false); }
  }

  return (
    <>
      <PageHead title="Assessment studio" subtitle="Blueprints, generated papers with answer keys, validation results, question bank history and examination analytics.">
        <CampaignSelect value={campaignId} onChange={setCampaignId} />
      </PageHead>
      <div className="mb-4 grid gap-4 lg:grid-cols-3">
        <Card title="Generate validated papers" className="lg:col-span-2">
          <div className="flex flex-wrap items-center gap-2">
            <label className="mr-2 flex items-center gap-2 text-[12.5px] text-neutral-700">
              <input type="checkbox" checked={fault} onChange={(e) => setFault(e.target.checked)} />
              Self-correction demo fixture for aptitude (labelled adversarial fixture)
            </label>
            <button className="btn btn-primary" disabled={!campaignId || busy} onClick={() => generate('aptitude')}>Generate aptitude paper</button>
            <button className="btn btn-primary" disabled={!campaignId || busy} onClick={() => generate('technical')}>Generate technical paper</button>
          </div>
          <p className="mt-2 text-[12px] text-neutral-500">Generator → independent verifier (recalculates maths, checks keys, duplicates and coding reference solutions) → Critic (Future AGI local equals evaluations) → bounded correction loop → publish. Defective papers are rejected after the correction limit.</p>
        </Card>
        <Card title="Analytics">
          {data ? (
            <KeyValue rows={[
              ['Sessions', data.analytics.sessions_total],
              ['Average aptitude ratio', data.analytics.average_aptitude ?? '—'],
              ['Average technical ratio', data.analytics.average_technical ?? '—'],
              ['Average coding ratio', data.analytics.average_coding ?? '—'],
              ['By status', Object.entries(data.analytics.by_status || {}).map(([k, v]) => `${k}: ${v}`).join(', ') || '—'],
            ]} />
          ) : <div className="text-[13px] text-neutral-500">Select a campaign.</div>}
        </Card>
      </div>
      {isLoading && <Loading />}
      {data && (
        <div className="space-y-4">
          <WrittenAnswers campaignId={campaignId} drafts={data.free_text_drafts} />
          {data.examinations.length === 0 && <Empty title="No examinations yet">Generate an aptitude or technical paper for this campaign.</Empty>}
          {data.examinations.map((exam: any) => (
            <Card key={exam.id} title={<span className="flex flex-wrap items-center gap-2">{exam.title} <StatusBadge status={exam.status} /> <Badge>v{exam.version}</Badge></span>}>
              <div className="mb-3 flex flex-wrap gap-x-5 gap-y-1 text-[12.5px] text-neutral-600">
                <span>Kind: {exam.kind}</span><span>Duration: {exam.duration_minutes} min</span>
                <span>Total marks: {exam.total_marks}</span><span>Questions: {exam.questions.length}</span>
                <span>Published: {formatDate(exam.published_at)}</span>
                {exam.config?.corrections > 0 && <Badge tone="badge-amber">{exam.config.corrections} correction(s) applied</Badge>}
              </div>
              {Array.isArray(exam.config?.correction_log) && exam.config.correction_log.length > 0 && (
                <div className="mb-3 space-y-2">
                  {exam.config.correction_log.map((entry: any, i: number) => (
                    <Notice key={i} tone="amber">
                      <strong>Self-correction attempt {entry.attempt}{entry.fixture ? ' (labelled fixture)' : ''}:</strong> {entry.detected_issue}
                      <div className="mt-1">Original answer key: <code>{JSON.stringify(entry.original_answer_key)}</code> → corrected: <code>{JSON.stringify(entry.corrected_answer_key)}</code></div>
                    </Notice>
                  ))}
                </div>
              )}
              <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content">
                <table className="w-full min-w-[760px]">
                  <thead><tr><th className="th">#</th><th className="th">Question</th><th className="th">Topic / type</th><th className="th">Marks</th><th className="th">Answer key</th><th className="th">Validation</th></tr></thead>
                  <tbody>
                    {exam.questions.map((q: any, i: number) => (
                      <tr key={q.id}>
                        <td className="td tabular-nums">{i + 1}</td>
                        <td className="td max-w-xl">
                          <div className="whitespace-pre-wrap">{q.text}</div>
                          {q.options.length > 0 && (
                            <ol className="mt-1 space-y-0.5 text-[12.5px] text-neutral-600">
                              {q.options.map((o: any, oi: number) => (
                                <li key={oi} className={oi === q.answer ? 'font-semibold text-emerald-800' : ''}>{oi + 1}. {o}{oi === q.answer ? ' ✓' : ''}</li>
                              ))}
                            </ol>
                          )}
                          {q.qtype === 'coding' && (
                            <details className="mt-1 text-[12px] text-neutral-600">
                              <summary className="cursor-pointer">Test cases (public + hidden)</summary>
                              <div className="mt-1 space-y-1 font-mono text-[11.5px]">
                                {q.tests.map((t: any, ti: number) => (
                                  <div key={ti}>{t.hidden ? 'Hidden' : 'Public'}: in <code>{JSON.stringify(t.input)}</code> → out <code>{JSON.stringify(t.expected)}</code></div>
                                ))}
                              </div>
                            </details>
                          )}
                        </td>
                        <td className="td">{q.topic}<div className="text-[12px] text-neutral-500">{q.difficulty} · {q.qtype}</div></td>
                        <td className="td tabular-nums">{q.marks}</td>
                        <td className="td font-mono text-[12px]">{q.qtype === 'coding' ? 'sandbox' : q.qtype === 'subjective' ? 'rubric, confirmed by a person' : JSON.stringify(q.answer)}</td>
                        <td className="td"><StatusBadge status={q.status} /><div className="mt-1 text-[11.5px] text-neutral-500">v{q.version}</div></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ))}
          <Card title="Blueprints">
            {data.blueprints.length === 0 ? <Empty title="No blueprints yet" /> : (
              <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content"><table className="w-full">
                <thead><tr><th className="th">Kind</th><th className="th">Version</th><th className="th">Created</th><th className="th">Configuration</th></tr></thead>
                <tbody>
                  {data.blueprints.map((b: any) => (
                    <tr key={b.id}>
                      <td className="td capitalize">{b.kind}</td>
                      <td className="td tabular-nums">v{b.version}</td>
                      <td className="td">{formatDate(b.created_at)}</td>
                      <td className="td text-[12px] font-mono text-neutral-600">{JSON.stringify(b.config)}</td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            )}
          </Card>
        </div>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Communications
// ---------------------------------------------------------------------------

function CommunicationsPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const [campaignId, setCampaignId] = useState('');
  const [tab, setTab] = useState('outbox');
  const { data, isLoading } = useQuery({ queryKey: ['communications', campaignId], queryFn: () => get(`/campaigns/${campaignId}/communications`), enabled: !!campaignId });
  const [replyTo, setReplyTo] = useState('');
  const [fromEmail, setFromEmail] = useState('');
  const [subject, setSubject] = useState('Re: Your application');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);

  const messages = data?.messages || [];
  const outbound = messages.filter((m: any) => m.direction === 'outbound');
  const inbound = messages.filter((m: any) => m.direction === 'inbound');
  const notifications = data?.notifications || [];

  async function sendInbound(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await post(`/campaigns/${campaignId}/emails/simulate-inbound`, {
        from_email: fromEmail, subject, body, in_reply_to: replyTo, provider_message_id: `<sim-${Date.now()}@local>`,
      });
      toast(res.duplicate ? 'Duplicate reply ignored.' : `Reply classified as ${res.label}. HR notification created.`);
      setBody('');
      await qc.invalidateQueries();
    } catch (err: any) { toast(err.message, 'error'); } finally { setBusy(false); }
  }

  const [readOriginal, setReadOriginal] = useState<Record<string, boolean>>({});
  async function confirmOffer(id: string, status: string) {
    try { await post(`/notifications/${id}/confirm-offer-response`, { status, message_read: true }); toast(`Offer recorded as ${status}`); await qc.invalidateQueries(); } catch (e: any) { toast(e.message, 'error'); }
  }
  async function markRead(id: string) {
    try { await post(`/notifications/${id}/read`); await qc.invalidateQueries(); } catch (e: any) { toast(e.message, 'error'); }
  }

  return (
    <>
      <PageHead title="Communication center" subtitle="Inbox, outbox, candidate conversations, delivery status and HR reply notifications. Without SMTP everything uses the clearly labelled local simulated mailbox.">
        <CampaignSelect value={campaignId} onChange={setCampaignId} />
      </PageHead>
      {!campaignId ? <Empty title="Select a campaign" /> : isLoading ? <Loading /> : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <Badge tone={data.email_mode === 'smtp' ? 'badge-green' : 'badge-amber'}>{data.email_mode === 'smtp' ? 'SMTP live' : 'Simulated local outbox'}</Badge>
            <span className="text-[12.5px] text-neutral-600">{outbound.length} outbound · {inbound.length} inbound · {notifications.length} notification(s)</span>
          </div>
          <div className="mb-4"><Tabs tabs={[{ id: 'outbox', label: `Outbox (${outbound.length})` }, { id: 'inbox', label: `Inbox (${inbound.length})` }, { id: 'notifications', label: `HR notifications (${notifications.length})` }, { id: 'simulate', label: 'Simulate candidate reply' }]} active={tab} onChange={setTab} /></div>
          {tab === 'outbox' && (
            <Card>
              {outbound.length === 0 ? <Empty title="No outbound messages" /> : outbound.map((m: any) => (
                <div key={m.id} className="mb-3 rounded border border-neutral-200 p-3 last:mb-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge status={m.status} />
                    <Badge>{label(m.kind)}</Badge>
                    <span className="text-[13px] font-medium">{m.subject}</span>
                    <span className="ml-auto text-[12px] text-neutral-500">{formatDate(m.created_at)}</span>
                  </div>
                  <div className="mt-1 text-[12px] text-neutral-500">To: {m.to_email} · provider: {m.provider} {m.idempotency_key ? `· key: ${m.idempotency_key}` : ''}</div>
                  <pre className="mt-2 whitespace-pre-wrap font-sans text-[13px] text-neutral-800">{m.body}</pre>
                </div>
              ))}
            </Card>
          )}
          {tab === 'inbox' && (
            <Card>
              {inbound.length === 0 ? <Empty title="No inbound replies" /> : inbound.map((m: any) => (
                <div key={m.id} className="mb-3 rounded border border-neutral-200 p-3 last:mb-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="badge-blue">Received</Badge>
                    <span className="text-[13px] font-medium">{m.subject}</span>
                    <span className="ml-auto text-[12px] text-neutral-500">{formatDate(m.created_at)}</span>
                  </div>
                  <div className="mt-1 text-[12px] text-neutral-500">From: {m.from_email} · in reply to: {m.in_reply_to || '—'}</div>
                  <pre className="mt-2 whitespace-pre-wrap font-sans text-[13px] text-neutral-800">{m.body}</pre>
                </div>
              ))}
            </Card>
          )}
          {tab === 'notifications' && (
            <Card>
              {notifications.length === 0 ? <Empty title="No notifications" /> : notifications.map((n: any) => (
                <div key={n.id} className={`mb-2 rounded border p-3 last:mb-0 ${n.read ? 'border-neutral-200' : 'border-blue-200 bg-blue-50/40'}`}>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[13px] font-medium">{n.title}</span>
                    {!n.read && <Badge tone="badge-blue">New</Badge>}
                    <span className="ml-auto text-[12px] text-neutral-500">{formatDate(n.created_at)}</span>
                  </div>
                  <div className="mt-1 text-[13px]">{n.body}</div>
                  <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-neutral-600">
                    <span>Category: {n.payload?.category_label}</span>
                    <span>Confidence: {n.payload?.confidence}</span>
                    <span>Needs your reading: {n.payload?.ambiguous ? 'yes — not confirmed' : 'no'}</span>
                  </div>
                  <div className="mt-1 text-[12px] text-neutral-600">Required follow-up: {n.payload?.follow_up}</div>
                  {n.payload?.original_message && <div className="mt-2 rounded bg-white p-2 text-[12.5px] text-neutral-700">“{n.payload.original_message}”</div>}
                  {['offer_acceptance', 'offer_decline', 'ambiguous'].includes(n.payload?.category) && (
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-[12px] text-neutral-600">
                      <label className="flex items-center gap-1">
                        <input type="checkbox" checked={!!readOriginal[n.id]} onChange={(e) => setReadOriginal({ ...readOriginal, [n.id]: e.target.checked })} />
                        I have read the candidate's message above. Nothing is recorded until I confirm it:
                      </label>
                      <button className="btn" disabled={!readOriginal[n.id]} onClick={() => confirmOffer(n.id, 'accepted')}>Record offer as accepted</button>
                      <button className="btn" disabled={!readOriginal[n.id]} onClick={() => confirmOffer(n.id, 'declined')}>Record offer as declined</button>
                    </div>
                  )}
                  {!n.read && <button className="btn mt-2" onClick={() => markRead(n.id)}>Mark as read</button>}
                </div>
              ))}
            </Card>
          )}
          {tab === 'simulate' && (
            <Card title="Simulate candidate reply (local inbox)">
              <form className="space-y-3" onSubmit={sendInbound}>
                <Field label="In reply to outbound message">
                  <select className="input" value={replyTo} onChange={(e) => { setReplyTo(e.target.value); const msg = messages.find((m: any) => m.id === e.target.value); if (msg) setFromEmail(msg.to_email); }}>
                    <option value="">— choose a message (optional) —</option>
                    {messages.map((m: any) => <option key={m.id} value={m.provider_message_id || m.id}>{m.direction === 'outbound' ? 'To' : 'From'} {m.direction === 'outbound' ? m.to_email : m.from_email} · {label(m.kind)} · {m.subject}</option>)}
                  </select>
                </Field>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="From email"><input className="input" type="email" value={fromEmail} onChange={(e) => setFromEmail(e.target.value)} required /></Field>
                  <Field label="Subject"><input className="input" value={subject} onChange={(e) => setSubject(e.target.value)} /></Field>
                </div>
                <Field label="Reply text" hint="Replies are associated by In-Reply-To / References first, then by sender email. Subject matching alone is not used.">
                  <textarea className="input min-h-[90px]" value={body} onChange={(e) => setBody(e.target.value)} required />
                </Field>
                <button className="btn btn-primary" disabled={busy || !campaignId} type="submit">{busy ? 'Processing…' : 'Receive reply, classify and notify HR'}</button>
              </form>
            </Card>
          )}
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Agent Operations
// ---------------------------------------------------------------------------

function AgentsPage() {
  const qc = useQueryClient();
  const [campaignId, setCampaignId] = useState('');
  const [live, setLive] = useState(false);
  const { data, isLoading } = useQuery({ queryKey: ['agent-ops', campaignId], queryFn: () => get(`/campaigns/${campaignId}/agent-operations`), enabled: !!campaignId });
  const timer = useRef<number | null>(null);

  useEffect(() => {
    if (!campaignId) return;
    const token = localStorage.getItem('thenewhr_token') || '';
    const source = new EventSource(`/api/campaigns/${campaignId}/events?token=${encodeURIComponent(token)}`);
    source.onopen = () => setLive(true);
    source.onerror = () => setLive(false);
    source.addEventListener('update', () => {
      if (timer.current) window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => qc.invalidateQueries({ queryKey: ['agent-ops', campaignId] }), 250);
    });
    return () => { source.close(); setLive(false); if (timer.current) window.clearTimeout(timer.current); };
  }, [campaignId, qc]);

  const evaluations = data?.evaluations || [];
  const runs = data?.runs || [];
  const passCount = evaluations.filter((e: any) => e.passed).length;
  const failCount = evaluations.filter((e: any) => !e.passed).length;
  const agents = data?.agents || [];

  return (
    <>
      <PageHead title="Agent Operations Center" subtitle="Real execution trace from the database: runs, agent tasks, tool calls, checkpoints, evaluations and retries. No decorative activity.">
        <CampaignSelect value={campaignId} onChange={setCampaignId} />
        <span className={`badge ${live ? 'badge-green' : 'badge'}`}>{live ? 'Live stream connected' : 'Live stream idle'}</span>
      </PageHead>
      {!campaignId ? <Empty title="Select a campaign to inspect agent execution" /> : isLoading ? <Loading /> : (
        <>
          <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5">
            <Stat label="Runs" value={runs.length} />
            <Stat label="Evaluations" value={evaluations.length} />
            <Stat label="Passed" value={passCount} />
            <Stat label="Failed (caught)" value={failCount} />
            <Stat label="Evaluation mode" value={data.checks.local_evaluation_sdk ? 'Future AGI SDK local' : 'Deterministic local'} hint={data.checks.observe_configured ? 'Observe configured' : 'Observe not configured'} />
          </div>
          <div className="mb-4 grid gap-4 lg:grid-cols-3">
            <Card title="Agent workforce (15)" className="lg:col-span-1">
              <div className="max-h-[420px] space-y-2 overflow-y-auto pr-1">
                {agents.map((a: any) => (
                  <details key={a.name} className="rounded border border-neutral-200 p-2">
                    <summary className="cursor-pointer text-[13px] font-medium">{String(a.id).padStart(2, '0')} · {a.title}</summary>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[12px] text-neutral-600">
                      {a.responsibilities.map((r: string, i: number) => <li key={i}>{r}</li>)}
                    </ul>
                    <div className="mt-1 text-[11.5px] text-neutral-500">Tools: {(a.tools || []).join(', ')}</div>
                  </details>
                ))}
              </div>
            </Card>
            <Card title="Evaluation results (latest 200)" className="lg:col-span-2">
              {evaluations.length === 0 ? <Empty title="No evaluations recorded yet" /> : (
                <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content">
                  <table className="w-full min-w-[560px]">
                    <thead><tr><th className="th">Time</th><th className="th">Evaluator</th><th className="th">Subject</th><th className="th">Score</th><th className="th">Result</th></tr></thead>
                    <tbody>
                      {evaluations.slice(0, 40).map((e: any) => (
                        <tr key={e.id}>
                          <td className="td whitespace-nowrap">{formatTime(e.created_at)}</td>
                          <td className="td">{e.evaluator}<div className="text-[11.5px] text-neutral-500">{e.mode}</div></td>
                          <td className="td">{label(e.subject_type)}</td>
                          <td className="td tabular-nums">{e.score}</td>
                          <td className="td"><Badge tone={e.passed ? 'badge-green' : 'badge-red'}>{e.passed ? 'Passed' : 'Failed'}</Badge></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>
          {runs.length === 0 ? <Empty title="No agent runs for this campaign yet" /> : runs.map((run: any) => (
            <Card key={run.id} title={<span className="flex flex-wrap items-center gap-2"><span>{label(run.trigger)}</span><StatusBadge status={run.status} /><Badge>{run.id}</Badge></span>}>
              <div className="mb-2 flex flex-wrap gap-x-5 gap-y-1 text-[12.5px] text-neutral-600">
                <span>Started {formatDate(run.started_at)}</span>
                <span>Finished {run.finished_at ? formatDate(run.finished_at) : '—'}</span>
                {run.error && <span className="text-red-700">Error: {run.error}</span>}
              </div>
              {Array.isArray(run.state?.nodes) && run.state.nodes.length > 0 && (
                <div className="mb-3">
                  <div className="mb-1 text-[12px] font-medium uppercase tracking-wide text-neutral-500">Workflow nodes</div>
                  <div className="flex flex-wrap gap-1.5">
                    {run.state.nodes.map((n: any, i: number) => (
                      <span key={i} className={`badge ${n.node === 'revise_questions' || n.node === 'reject_examination' ? 'badge-amber' : n.node === 'publish_examination' ? 'badge-green' : 'badge-blue'}`}>{n.node}</span>
                    ))}
                  </div>
                  {Array.isArray(run.state.correction_log) && run.state.correction_log.length > 0 && (
                    <div className="mt-2 space-y-1">
                      {run.state.correction_log.map((c: any, i: number) => (
                        <div key={i} className="rounded border border-amber-200 bg-amber-50 px-2 py-1.5 text-[12px] text-amber-900">
                          Correction {c.attempt}{c.fixture ? ' (fixture)' : ''}: {c.detected_issue} · answer key {JSON.stringify(c.original_answer_key)} → {JSON.stringify(c.corrected_answer_key)}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
              <div className="mb-3 scroll-x" tabIndex={0} role="region" aria-label="Scrollable content">
                <table className="w-full min-w-[760px]">
                  <thead><tr><th className="th">Agent</th><th className="th">Task</th><th className="th">Status</th><th className="th">Attempt</th><th className="th">Tool calls</th><th className="th">Error</th></tr></thead>
                  <tbody>
                    {run.tasks.map((t: any) => (
                      <tr key={t.id}>
                        <td className="td font-medium">{label(t.agent)}</td>
                        <td className="td">{label(t.task_type)}</td>
                        <td className="td"><StatusBadge status={t.status} />{t.status === 'completed' && t.error && <div className="mt-1 text-[11.5px] text-amber-700">First attempt error: {t.error}</div>}</td>
                        <td className="td tabular-nums">{t.attempt}/{t.max_retries + 1}</td>
                        <td className="td">
                          {t.tool_calls.length === 0 ? <span className="text-neutral-500">—</span> : (
                            <div className="space-y-1">
                              {t.tool_calls.map((c: any) => (
                                <div key={c.id} className="text-[12px]">
                                  <span className="font-mono">{c.tool}</span> <span className="text-neutral-500">({c.latency_ms} ms, {c.status})</span>
                                  <div className="max-w-md truncate font-mono text-[11px] text-neutral-500" title={JSON.stringify(c.result)}>{JSON.stringify(c.arguments)} → {JSON.stringify(c.result)}</div>
                                </div>
                              ))}
                            </div>
                          )}
                        </td>
                        <td className="td text-[12px] text-red-700">{t.error || ''}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {run.checkpoints.length > 0 && (
                <div>
                  <div className="mb-1 text-[12px] font-medium uppercase tracking-wide text-neutral-500">Persistent checkpoints ({run.checkpoints.length})</div>
                  <div className="flex flex-wrap gap-1.5">
                    {run.checkpoints.map((c: any) => (
                      <span key={c.id} className="badge" title={JSON.stringify(c.state)}>{c.node} v{c.version} · {formatTime(c.at)}</span>
                    ))}
                  </div>
                </div>
              )}
            </Card>
          ))}
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------------

function SettingsPage() {
  const health = useQuery({ queryKey: ['health'], queryFn: () => get('/health') });
  return (
    <>
      <PageHead title="Settings & system status" subtitle="Runtime modes, configuration and known limitations of this deployment." />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Runtime status">
          {health.isLoading ? <Loading /> : health.data ? (
            <KeyValue rows={[
              ['API status', health.data.status], ['Version', health.data.version],
              ['Future AGI local evaluation SDK', health.data.future_agi.local_evaluation_sdk ? 'Available (fi.evals local)' : 'Unavailable'],
              ['Future AGI Observe cloud', health.data.future_agi.observe_configured ? 'Configured' : 'Not configured (local only)'],
              ['Email mode', health.data.email_mode === 'smtp' ? 'SMTP live' : 'Simulated local outbox'],
              ['LLM provider', health.data.llm_provider],
              ['Sandbox languages', Object.entries(health.data.sandbox_languages).filter(([, v]) => v).map(([k]) => k).join(', ')],
            ]} />
          ) : <ErrorBox message="Health check failed." />}
        </Card>
        <Card title="Security and privacy controls">
          <ul className="list-disc space-y-1 pl-4 text-[13px] text-neutral-700">
            <li>Argon2id password hashing and signed short-lived session tokens (Bearer).</li>
            <li>Organisation-level isolation on every HR query; candidate tokens only reach their own records.</li>
            <li>Identity lines, contact details and prompt-injection lines are removed from résumé analysis copies.</li>
            <li>Uploaded documents are parsed as untrusted data with size, type, page and ZIP limits.</li>
            <li>Candidate code runs in a separate process with CPU, memory, file and wall-clock limits.</li>
            <li>Answer keys and hidden test cases never appear in candidate-facing APIs.</li>
            <li>Consequential communications require explicit human confirmation and opening checks.</li>
            <li>Integrity events are logged for human review only. No automatic disqualification exists.</li>
          </ul>
        </Card>
        <Card title="Known limitations (accurate for this build)" className="lg:col-span-2">
          <ul className="list-disc space-y-1 pl-4 text-[13px] text-neutral-700">
            <li>Model reasoning is optional: Ollama, NVIDIA NIM and OpenAI-compatible providers are supported. Without a configured provider the platform uses deterministic planning, question generation and templates.</li>
            <li>Group discussion uses a functional text room with a deterministic moderator. WebRTC video/audio is not enabled.</li>
            <li>The coding sandbox fails closed: candidate code runs only inside verified bubblewrap isolation with an empty network namespace. If isolation is unavailable, execution is refused.</li>
            <li>Inbound email monitoring supports simulated replies in the UI/API. Gmail, Microsoft Graph and IMAP adapters are not configured.</li>
            <li>Future AGI cloud Observe spans are only emitted when FI_API_KEY and FI_SECRET_KEY are set. Local evaluation is always available.</li>
            <li>Legal retention/erasure workflows are limited to the retention helper and application deletion is not exposed in this build.</li>
            <li>Use synthetic candidate data. Do not upload real personal data to this demonstration deployment.</li>
          </ul>
        </Card>
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------
// Supervisor plan workspace
// ---------------------------------------------------------------------------

function planLevels(tasks: any[]): any[][] {
  const byId = new Map<string, any>(tasks.map((t) => [t.id, t]));
  const pending = new Map<string, Set<string>>(tasks.map((t) => [
    t.id as string,
    new Set<string>(((t.depends_on || []) as string[]).filter((d) => byId.has(d))),
  ]));
  const done = new Set<string>();
  const levels: any[][] = [];
  while (pending.size) {
    const ready = [...pending.entries()].filter(([, deps]) => [...deps].every((d) => done.has(d))).map(([id]) => id);
    const batch = (ready.length ? ready : [...pending.keys()]).slice(0, 12);
    levels.push(batch.map((id) => byId.get(id)));
    batch.forEach((id) => { pending.delete(id); done.add(id); });
  }
  return levels;
}

function WorkspacePage() {
  const qc = useQueryClient();
  const toast = useToast();
  const [campaignId, setCampaignId] = useState('');
  const [useLlm, setUseLlm] = useState(true);
  const [busy, setBusy] = useState(false);
  const llmStatus = useQuery({ queryKey: ['llm-status'], queryFn: () => get('/llm/status') });
  const workspace = useQuery({ queryKey: ['workspace', campaignId], queryFn: () => get(`/campaigns/${campaignId}/workspace`), enabled: !!campaignId });
  const data = workspace.data;
  const providers = llmStatus.data?.status?.resolved || [];
  const plan = data?.plan;
  const latest = data?.latest_run;
  const statusByTool: Record<string, string> = {};
  (latest?.tasks || []).forEach((t: any) => { statusByTool[t.task_type] = t.status; });

  async function run() {
    if (!campaignId) return;
    setBusy(true);
    try {
      const out = await post(`/campaigns/${campaignId}/workspace/run`, { use_llm: useLlm });
      toast(`Planning run finished: ${out.summary.completed} completed, ${out.summary.waiting_for_human} human gates, ${out.summary.failed} failed.`);
      qc.invalidateQueries({ queryKey: ['workspace', campaignId] });
      qc.invalidateQueries({ queryKey: ['agent-ops', campaignId] });
    } catch (e: any) {
      toast(e.message, 'error');
    } finally {
      setBusy(false);
    }
  }

  const byTool: Record<string, any> = {};
  (latest?.tasks || []).forEach((t: any) => { byTool[t.task_type] = t; });
  const order: Record<string, number> = {};
  (plan?.tasks || []).forEach((t: any, i: number) => { order[t.id] = i + 1; });
  const restored: string[] = plan?.validator_restored || [];

  return (
    <>
      <PageHead title="Supervisor" subtitle="The plan the Supervisor chose for this objective, what each agent ran, what was checked, and where a person decides.">
        <CampaignSelect value={campaignId} onChange={setCampaignId} />
      </PageHead>
      {!campaignId ? <Empty title="Select a campaign to inspect its plan" /> : workspace.isLoading ? <Loading /> : workspace.error ? <ErrorBox message={(workspace.error as any).message} /> : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3 lg:grid-cols-6">
            <Stat label="Planner" value={data.plan_source === 'llm' ? 'Model' : 'Deterministic'} hint={data.plan_source === 'llm' ? 'validated before use' : 'no model configured or used'} />
            <Stat label="Steps" value={plan?.tasks?.length ?? 0} hint={`${(plan?.human_gates || []).length} human gates`} />
            <Stat label="Last run" value={latest ? label(latest.run.status) : 'Not run'} hint={latest ? `${latest.tasks.length} agent tasks` : undefined} />
            <Stat label="Model calls" value={data?.llm_usage?.calls ?? 0} hint={`${data?.llm_usage?.total_tokens ?? 0} tokens`} />
            <Stat label="Fallbacks" value={data?.llm_usage?.fallbacks ?? 0} hint="deterministic, labelled" />
            <Stat label="Cost (USD)" value={`$${(data?.llm_usage?.cost_usd ?? 0).toFixed(4)}`} />
          </div>
          <Card title="Execution plan" actions={
            <>
              {providers.length > 0 && <label className="flex items-center gap-1.5 text-[12.5px]"><input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} /> Use model reasoning for this planning run (fallback stays active).</label>}
              <button className="btn btn-primary" disabled={busy || !campaignId} onClick={run}>{busy ? 'Running planning workflow…' : 'Build and run plan'}</button>
            </>
          }>
            <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-neutral-700">
              <Badge tone={data.plan_source === 'llm' ? 'badge-green' : 'badge-blue'}>{data.plan_source === 'llm' ? 'LLM-drafted plan' : 'Deterministic plan'}</Badge>
              <span>Signature <span className="font-mono">{plan?.signature}</span></span>
              <span>Stages: {(plan?.stages || []).join(', ') || 'none'}</span>
              <span>Model: {providers.length ? providers.map((p: any) => `${p.name} (${p.model}) ${p.available ? 'available' : 'unavailable'}`).join(', ') : 'none configured'}</span>
              {data.plan_validation?.valid === false && <Badge tone="badge-red">Validation failed</Badge>}
            </div>
            {providers.length > 0 && llmStatus.data?.status?.execution === 'rules' && <div className="mb-2"><Notice tone="amber">The configured model is not available ({llmStatus.data.status.fallback_reason}). Planning, drafting and written-answer checks use rules until it is.</Notice></div>}
            {providers.length === 0 && <div className="mb-2"><Notice tone="amber">No model provider is configured. Planning and drafting use the deterministic fallback. Set <code>THENEWHR_LLM_PROVIDER=ollama</code> or <code>nvidia_nim</code> to enable model reasoning.</Notice></div>}
            {plan?.model_rationale && <p className="mb-2 text-[12.5px] text-neutral-700"><span className="font-medium">Model rationale:</span> {plan.model_rationale}</p>}
            {restored.length > 0 && <p className="mb-2 text-[12.5px] text-neutral-700"><span className="font-medium">Validator restored</span> {restored.length} step(s) the model left out: <span className="font-mono text-[12px]">{restored.join(', ')}</span></p>}
            <div className="scroll-x" tabIndex={0} role="region" aria-label="Execution plan steps">
              <table className="w-full min-w-[980px]">
                <thead><tr>
                  <th className="th w-8">#</th><th className="th">Step</th><th className="th">Agent</th><th className="th">Tool</th>
                  <th className="th">Depends on</th><th className="th">Type</th><th className="th">Status</th><th className="th">Tries</th><th className="th">Check and outcome</th>
                </tr></thead>
                <tbody>
                  {(plan?.tasks || []).map((t: any) => {
                    const ran = byTool[t.tool];
                    const gate = t.agent === 'human';
                    const status = gate ? 'waiting_for_human' : ran?.status || 'planned';
                    const out = ran?.output || {};
                    const outcome = gate ? 'A person decides. No agent can shortlist, rank, reject or select.'
                      : ran?.error ? ran.error
                      : out.self_corrected ? `Corrected after the validator rejected the first answer: ${out.self_corrected.rejected}`
                      : out.fallback ? `Deterministic fallback used${out.reason ? `: ${out.reason}` : ''}`
                      : out.status === 'delegated' ? 'Runs from the campaign when its stage is reached'
                      : ran?.llm?.provider ? `Model output validated (${ran.llm.provider} / ${ran.llm.model}, ${(ran.llm.prompt_tokens || 0) + (ran.llm.completion_tokens || 0)} tokens)`
                      : ran ? 'Deterministic, checked' : (t.condition ? `Runs only when: ${t.condition}` : '');
                    return (
                      <tr key={t.id} className={gate ? 'bg-amber-50' : ''}>
                        <td className="td tabular-nums text-neutral-600">{order[t.id]}</td>
                        <td className="td font-medium">{t.title}{restored.includes(t.id) && <span className="ml-1 font-normal text-neutral-600">(restored)</span>}</td>
                        <td className="td">{gate ? 'Human' : label(t.agent)}</td>
                        <td className="td font-mono text-[12px]">{t.tool}</td>
                        <td className="td tabular-nums text-neutral-700">{(t.depends_on || []).map((d: string) => order[d]).filter(Boolean).join(', ') || '—'}</td>
                        <td className="td">{gate ? 'Approval' : t.kind === 'llm' ? 'Model' : 'Rules'}</td>
                        <td className="td"><StatusBadge status={status} /></td>
                        <td className="td tabular-nums">{ran?.attempt ?? ''}</td>
                        <td className={`td text-[12.5px] ${ran?.error ? 'text-red-700' : 'text-neutral-700'}`}>{outcome}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {(latest?.run.state?.replans || []).length > 0 && (
              <div className="mt-2 space-y-1">
                {latest.run.state.replans.map((r: any, i: number) => (
                  <Notice key={i} tone="amber">Recovery: {r.tool} failed ({r.error}). {r.action}</Notice>
                ))}
              </div>
            )}
            <p className="mt-2 text-[12px] text-neutral-600">Steps with the same dependencies run in parallel. A step whose dependency failed is skipped and the failure is recorded for recovery.</p>
          </Card>
          <Card title={`Shared agent memory (${data.memory?.length || 0})`}>
            {data.memory?.length ? (
              <div className="max-h-[320px] space-y-1 overflow-y-auto">
                {data.memory.map((m: any) => (
                  <details key={m.id} className="border-b border-neutral-200 py-1">
                    <summary className="cursor-pointer text-[12.5px]"><span className="font-mono text-[11.5px] text-neutral-500">{m.agent}</span> · {m.key}</summary>
                    <pre className="mt-1 max-h-[160px] overflow-auto whitespace-pre-wrap font-mono text-[11.5px] text-neutral-600">{JSON.stringify(m.value, null, 2)}</pre>
                  </details>
                ))}
              </div>
            ) : <Empty title="No memory entries yet. Run the planning workflow." />}
          </Card>
        </div>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Evaluation dashboard
// ---------------------------------------------------------------------------

function EvaluationsPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const [campaignId, setCampaignId] = useState('');
  const [busy, setBusy] = useState(false);
  const [probe, setProbe] = useState<any>(null);
  const dashboard = useQuery({ queryKey: ['eval-dashboard', campaignId], queryFn: () => get(`/evaluations/dashboard${campaignId ? `?campaign_id=${campaignId}` : ''}`) });
  const llmStatus = useQuery({ queryKey: ['llm-status'], queryFn: () => get('/llm/status') });
  const data = dashboard.data;

  async function runSuite() {
    if (!campaignId) return;
    setBusy(true);
    try {
      const out = await post(`/campaigns/${campaignId}/evaluations/run`);
      toast(`${out.evaluations_run} evaluations stored: ${out.total_passed} passed, ${out.total_failed} failed.`);
      qc.invalidateQueries({ queryKey: ['eval-dashboard', campaignId] });
    } catch (e: any) { toast(e.message, 'error'); } finally { setBusy(false); }
  }

  async function testProvider() {
    try {
      const out = await post('/llm/test', { prompt: 'Return strict JSON: {"ok": true}' });
      setProbe(out);
      toast(`Provider ${out.provider} answered in ${Math.round(out.latency_ms)} ms.`);
    } catch (e: any) { toast(e.message, 'error'); setProbe({ error: e.message }); }
  }

  return (
    <>
      <PageHead title="Evaluation dashboard" subtitle="Every number comes from stored Future AGI local evaluations and real inference calls. No sample or precomputed values.">
        <CampaignSelect value={campaignId} onChange={setCampaignId} allowAll />
        <button className="btn" disabled={!campaignId || busy} onClick={runSuite}>{busy ? 'Running suite…' : 'Run evaluation suite'}</button>
        <button className="btn" onClick={() => dashboard.refetch()}>Refresh</button>
      </PageHead>
      {dashboard.isLoading ? <Loading /> : dashboard.error ? <ErrorBox message={(dashboard.error as any).message} /> : (
        <>
          <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5">
            <Stat label="Evaluations" value={data.totals.evaluations} />
            <Stat label="Passed" value={data.totals.passed} />
            <Stat label="Failed (detected)" value={data.totals.failed} />
            <Stat label="Pass rate" value={`${Math.round((data.totals.pass_rate || 0) * 100)}%`} />
            <Stat label="Inference calls" value={(data.inference.providers || []).reduce((n: number, p: any) => n + p.calls, 0)} hint={`$${(data.inference.providers || []).reduce((n: number, p: any) => n + p.cost_usd, 0).toFixed(4)} estimated`} />
          </div>
          <div className="mb-4 grid gap-4 lg:grid-cols-2">
            <Card title="Results by evaluator">
              {data.by_evaluator.length === 0 ? <Empty title="No evaluations stored yet" /> : (
                <div className="scroll-x" tabIndex={0} role="region" aria-label="Scrollable content">
                  <table className="w-full min-w-[480px]">
                    <thead><tr><th className="th">Evaluator</th><th className="th">Mode</th><th className="th">Total</th><th className="th">Passed</th><th className="th">Failed</th><th className="th">Avg score</th></tr></thead>
                    <tbody>
                      {data.by_evaluator.map((e: any) => (
                        <tr key={e.evaluator}>
                          <td className="td font-mono text-[12px]">{e.evaluator}</td>
                          <td className="td">{e.mode}</td>
                          <td className="td tabular-nums">{e.total}</td>
                          <td className="td tabular-nums text-emerald-700">{e.passed}</td>
                          <td className="td tabular-nums text-red-700">{e.failed}</td>
                          <td className="td tabular-nums">{e.average_score}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
            <Card title="Recent failures (real detections)">
              {data.recent_failures.length === 0 ? <Empty title="No failures in the stored window" /> : (
                <div className="max-h-[320px] space-y-1 overflow-y-auto">
                  {data.recent_failures.map((f: any) => (
                    <details key={f.id} className="rounded border border-red-200 bg-red-50 px-2 py-1.5 text-[12px] text-red-900">
                      <summary className="cursor-pointer"><span className="font-mono">{f.evaluator}</span> · {label(f.subject_type)}</summary>
                      <pre className="mt-1 whitespace-pre-wrap font-mono text-[11px]">{JSON.stringify(f.detail, null, 2)}</pre>
                    </details>
                  ))}
                </div>
              )}
            </Card>
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card title="Evaluation coverage">
              <ul className="list-disc space-y-1 pl-4 text-[12.5px] text-neutral-700">{data.supported_kinds.map((k: string) => <li key={k}>{label(k)}</li>)}</ul>
              <p className="mt-2 text-[11.5px] text-neutral-500">Rule checks validate arithmetic, citations and policy. Future AGI local equals/contains/is_json compare text where the SDK supports them.</p>
            </Card>
            <Card title="Provider usage">
              {(data.inference.providers || []).length === 0 ? <Empty title="No inference calls in this scope" /> : (
                <div className="space-y-2 text-[12.5px]">
                  {data.inference.providers.map((p: any, i: number) => (
                    <div key={i} className="rounded border border-neutral-200 px-2 py-1.5">
                      <div className="flex justify-between"><span className="font-medium">{p.provider}</span><span className="font-mono text-[11.5px]">{p.model}</span></div>
                      <div className="text-neutral-500">{p.calls} calls · {p.prompt_tokens + p.completion_tokens} tokens · ${p.cost_usd.toFixed(4)}</div>
                    </div>
                  ))}
                </div>
              )}
            </Card>
            <Card title="Provider health" actions={<button className="btn" onClick={testProvider}>Run one inference</button>}>
              <div className="mb-2 text-[12.5px] text-neutral-600">Configured chain: <span className="font-mono">{llmStatus.data?.status?.configured_chain?.join(', ') || 'deterministic'}</span></div>
              {(llmStatus.data?.status?.resolved || []).map((p: any) => (
                <div key={p.name} className="mb-1 flex items-center justify-between text-[12.5px]"><span>{p.name}</span><span className="font-mono text-[11.5px]">{p.model}</span></div>
              ))}
              {probe && <pre className="mt-2 max-h-[180px] overflow-auto whitespace-pre-wrap rounded bg-neutral-50 p-2 font-mono text-[11.5px]">{JSON.stringify(probe, null, 2)}</pre>}
            </Card>
          </div>
        </>
      )}
    </>
  );
}
