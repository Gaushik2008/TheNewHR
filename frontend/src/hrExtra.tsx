import React, { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { get, label, post } from './api';
import { Card, Empty, ErrorBox, Field, KeyValue, Loading, Modal, Notice, Stat, StatusBadge, useToast } from './ui';

const ZONES = ['UTC', 'Asia/Kolkata', 'Europe/London', 'Europe/Berlin', 'America/New_York', 'America/Los_Angeles', 'Asia/Singapore', 'Australia/Sydney'];
const browserZone = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'; } catch { return 'UTC'; } };

export function InterviewsPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const campaigns = useQuery({ queryKey: ['campaigns'], queryFn: () => get('/campaigns') });
  const [campaignId, setCampaignId] = useState('');
  const zone = browserZone();
  const zones = ZONES.includes(zone) ? ZONES : [zone, ...ZONES];
  const [form, setForm] = useState({ application_id: '', interviewer_id: '', local_time: '', timezone: zone, duration_minutes: 45 });
  const [busy, setBusy] = useState(false);
  const [feedbackFor, setFeedbackFor] = useState<any>(null);
  const [moveFor, setMoveFor] = useState<any>(null);
  useEffect(() => {
    const list = campaigns.data?.campaigns || [];
    if (!campaignId && list.length) setCampaignId(list[0].id);
  }, [campaigns.data, campaignId]);
  const interviews = useQuery({ queryKey: ['interviews', campaignId], queryFn: () => get(`/campaigns/${campaignId}/interviews?timezone=${encodeURIComponent(zone)}`), enabled: !!campaignId });
  const apps = useQuery({ queryKey: ['applications', campaignId], queryFn: () => get(`/campaigns/${campaignId}/applications`), enabled: !!campaignId });
  const eligible = (apps.data?.applications || []).filter((a: any) => ['shortlisted', 'assessed', 'selected'].includes(a.status));
  const refresh = () => qc.invalidateQueries({ queryKey: ['interviews', campaignId] });

  async function act(fn: () => Promise<any>, ok: string) {
    setBusy(true);
    try { await fn(); toast(ok); refresh(); } catch (e: any) { toast(e.message || 'The action failed.', 'error'); } finally { setBusy(false); }
  }
  async function suggest() {
    if (!form.application_id) { toast('Choose a candidate first.', 'error'); return; }
    try {
      const res = await get(`/campaigns/${campaignId}/interviews/slots?application_id=${form.application_id}&interviewer_id=${form.interviewer_id}&duration_minutes=${form.duration_minutes}`);
      if (!res.slots_utc.length) { toast('No free slot in the next seven days.', 'error'); return; }
      setForm({ ...form, local_time: res.slots_utc[0].slice(0, 16), timezone: 'UTC' });
      toast(`Next free slot filled in (UTC). ${res.slots_utc.length} found.`);
    } catch (e: any) { toast(e.message, 'error'); }
  }

  const rows = interviews.data?.interviews || [];
  return (
    <>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[16px] font-semibold tracking-tight text-neutral-950">Interviews</h1>
          <p className="max-w-3xl text-[12.5px] text-neutral-600">Schedule shortlisted candidates, avoid clashes, collect structured feedback. Times are stored in UTC; the calendar is a local mock, no external calendar is contacted.</p>
        </div>
        <label className="flex min-w-0 max-w-full items-center gap-2 text-[12.5px] text-neutral-700">
          Campaign
          <select className="input !w-auto min-w-0 max-w-[calc(100vw-8rem)] sm:max-w-full" value={campaignId} onChange={(e) => setCampaignId(e.target.value)} aria-label="Select campaign">
            {(campaigns.data?.campaigns || []).map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
      </div>
      {!campaignId ? <Empty title="Create a campaign first" /> : (
        <div className="space-y-5">
          <Card title="Schedule an interview">
            {eligible.length === 0 ? <Empty title="No shortlisted candidates yet">Interviews can be scheduled once a person has shortlisted candidates.</Empty> : (
              <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6" onSubmit={(e) => { e.preventDefault(); act(() => post(`/campaigns/${campaignId}/interviews`, form), 'Interview scheduled and invitation sent.'); }}>
                <div className="lg:col-span-2"><Field label="Candidate">
                  <select className="input" required value={form.application_id} onChange={(e) => setForm({ ...form, application_id: e.target.value })}>
                    <option value="">Choose…</option>
                    {eligible.map((a: any) => <option key={a.id} value={a.id}>{a.candidate?.name} · {a.reference}</option>)}
                  </select>
                </Field></div>
                <Field label="Interviewer">
                  <select className="input" value={form.interviewer_id} onChange={(e) => setForm({ ...form, interviewer_id: e.target.value })}>
                    <option value="">Me</option>
                    {(interviews.data?.interviewers || []).map((u: any) => <option key={u.id} value={u.id}>{u.name}</option>)}
                  </select>
                </Field>
                <Field label="Date and time"><input className="input" type="datetime-local" required value={form.local_time} onChange={(e) => setForm({ ...form, local_time: e.target.value })} /></Field>
                <Field label="Time zone">
                  <select className="input" value={form.timezone} onChange={(e) => setForm({ ...form, timezone: e.target.value })}>{zones.map((z) => <option key={z}>{z}</option>)}</select>
                </Field>
                <Field label="Minutes"><input className="input" type="number" min={15} max={180} step={15} value={form.duration_minutes} onChange={(e) => setForm({ ...form, duration_minutes: Number(e.target.value) })} /></Field>
                <div className="flex flex-wrap items-center gap-2 sm:col-span-2 lg:col-span-6">
                  <button className="btn btn-primary" type="submit" disabled={busy}>Schedule interview</button>
                  <button className="btn" type="button" onClick={suggest}>Suggest next free slot</button>
                  <button className="btn" type="button" disabled={busy} onClick={() => act(() => post('/interviews/reminders/run'), 'Due reminders sent (one per interview).')}>Send due reminders</button>
                </div>
              </form>
            )}
          </Card>
          <Card title={`Scheduled interviews (${rows.length})`}>
            {interviews.isLoading ? <Loading /> : interviews.error ? <ErrorBox message={(interviews.error as any).message} /> : rows.length === 0 ? <Empty title="No interviews scheduled" /> : (
              <div className="scroll-x" tabIndex={0} role="region" aria-label="Scheduled interviews">
                <table className="w-full min-w-[860px]">
                  <thead><tr><th className="th">Candidate</th><th className="th">Interviewer</th><th className="th">When (your time)</th><th className="th">Candidate's time</th><th className="th">Min</th><th className="th">Status</th><th className="th">Feedback</th><th className="th">Actions</th></tr></thead>
                  <tbody>
                    {rows.map((r: any) => (
                      <tr key={r.id}>
                        <td className="td font-medium">{r.candidate.name}</td>
                        <td className="td">{r.interviewer.name}</td>
                        <td className="td">{r.starts_local}</td>
                        <td className="td text-neutral-700">{r.candidate_local}</td>
                        <td className="td tabular-nums">{r.duration_minutes}</td>
                        <td className="td"><StatusBadge status={r.status} />{r.reschedule_note && <div className="text-[12px] text-neutral-700">Candidate: {r.reschedule_note}</div>}</td>
                        <td className="td text-[12.5px]">{r.feedback ? <>{r.feedback.weighted_score}/100 · {label(r.feedback.recommendation)} · {r.feedback.approved ? 'confirmed by HR' : 'awaiting HR confirmation'}</> : '—'}</td>
                        <td className="td">
                          <div className="flex flex-wrap gap-1.5">
                            {['scheduled', 'reschedule_requested'].includes(r.status) && <button className="btn" onClick={() => setMoveFor(r)}>Move</button>}
                            {['scheduled', 'reschedule_requested'].includes(r.status) && <button className="btn" onClick={() => setFeedbackFor(r)}>Record feedback</button>}
                            {['scheduled', 'reschedule_requested'].includes(r.status) && <button className="btn btn-danger" disabled={busy} onClick={() => { if (window.confirm('Cancel this interview?')) act(() => post(`/interviews/${r.id}/cancel`), 'Interview cancelled.'); }}>Cancel</button>}
                            {r.feedback && !r.feedback.approved && <button className="btn btn-primary" disabled={busy} onClick={() => act(() => post(`/interviews/${r.id}/feedback/approve`), 'Recommendation confirmed. This selects nobody; the final review still decides.')}>Confirm recommendation</button>}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="mt-2 text-[12px] text-neutral-600">An interviewer's recommendation is advice. Confirming it records HR's agreement and changes no application status.</p>
          </Card>
        </div>
      )}
      {moveFor && <MoveDialog interview={moveFor} zones={zones} onClose={() => setMoveFor(null)} onDone={() => { setMoveFor(null); refresh(); }} />}
      {feedbackFor && <FeedbackDialog interview={feedbackFor} onClose={() => setFeedbackFor(null)} onDone={() => { setFeedbackFor(null); refresh(); }} />}
    </>
  );
}

function MoveDialog({ interview, zones, onClose, onDone }: { interview: any; zones: string[]; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [local, setLocal] = useState('');
  const [tz, setTz] = useState(zones[0]);
  async function save() {
    try { await post(`/interviews/${interview.id}/reschedule`, { local_time: local, timezone: tz }); toast('Interview moved and the candidate informed.'); onDone(); } catch (e: any) { toast(e.message, 'error'); }
  }
  return (
    <Modal title={`Move interview · ${interview.candidate.name}`} onClose={onClose} footer={<><button className="btn" onClick={onClose}>Close</button><button className="btn btn-primary" disabled={!local} onClick={save}>Move interview</button></>}>
      <div className="space-y-3">
        <p className="text-[12.5px] text-neutral-700">Currently {interview.starts_local}.</p>
        <Field label="New date and time"><input className="input" type="datetime-local" value={local} onChange={(e) => setLocal(e.target.value)} /></Field>
        <Field label="Time zone"><select className="input" value={tz} onChange={(e) => setTz(e.target.value)}>{zones.map((z) => <option key={z}>{z}</option>)}</select></Field>
      </div>
    </Modal>
  );
}

function FeedbackDialog({ interview, onClose, onDone }: { interview: any; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const rubric = useQuery({ queryKey: ['interview-rubric'], queryFn: () => get('/interviews/rubric') });
  const [scores, setScores] = useState<Record<string, { score: number; evidence: string }>>({});
  const [recommendation, setRecommendation] = useState('hold');
  const [notes, setNotes] = useState('');
  async function save() {
    try { await post(`/interviews/${interview.id}/feedback`, { scores, recommendation, notes }); toast('Feedback recorded.'); onDone(); } catch (e: any) { toast(e.message, 'error'); }
  }
  return (
    <Modal title={`Interview feedback · ${interview.candidate.name}`} onClose={onClose} footer={<><button className="btn" onClick={onClose}>Close</button><button className="btn btn-primary" onClick={save}>Submit feedback</button></>}>
      {rubric.isLoading ? <Loading /> : (
        <div className="space-y-3">
          <Notice>Rate what you observed. Every rating needs a short observation. Do not comment on appearance, accent, age or anything unrelated to the role.</Notice>
          {(rubric.data?.criteria || []).map((c: any) => (
            <fieldset key={c.id} className="border-t border-neutral-300 pt-2">
              <legend className="text-[12.5px] font-medium">{c.description} <span className="font-normal text-neutral-600">({Math.round(c.weight * 100)}%)</span></legend>
              <div className="mt-1 grid gap-2 sm:grid-cols-[110px_1fr]">
                <Field label="Rating 1–5">
                  <select className="input" value={scores[c.id]?.score || ''} onChange={(e) => setScores({ ...scores, [c.id]: { score: Number(e.target.value), evidence: scores[c.id]?.evidence || '' } })}>
                    <option value="">–</option>{[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                  </select>
                </Field>
                <Field label="What you observed"><textarea className="input min-h-[52px]" value={scores[c.id]?.evidence || ''} onChange={(e) => setScores({ ...scores, [c.id]: { score: scores[c.id]?.score || 0, evidence: e.target.value } })} /></Field>
              </div>
            </fieldset>
          ))}
          <Field label="Recommendation (advice only)">
            <select className="input" value={recommendation} onChange={(e) => setRecommendation(e.target.value)}>
              <option value="advance">Advance</option><option value="hold">Hold</option><option value="do_not_advance">Do not advance</option>
            </select>
          </Field>
          <Field label="Notes"><textarea className="input min-h-[52px]" value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
        </div>
      )}
    </Modal>
  );
}

export function ObservabilityPage() {
  const [kind, setKind] = useState('');
  const view = useQuery({ queryKey: ['observability', kind], queryFn: () => get(`/observability?kind=${kind}`), refetchInterval: 5000 });
  const d = view.data;
  if (view.isLoading) return <Loading />;
  if (view.error) return <ErrorBox message={(view.error as any).message} />;
  const cloud = d.config.export === 'cloud';
  const calls = d.totals.model_calls;
  return (
    <>
      <div className="mb-4">
        <h1 className="text-[16px] font-semibold tracking-tight text-neutral-950">Future AGI observability</h1>
        <p className="max-w-3xl text-[12.5px] text-neutral-600">What the agents trace, what is evaluated and guarded, and whether anything leaves this server.</p>
      </div>
      <div className="space-y-5">
        <Notice tone={cloud ? 'blue' : 'amber'}>
          <strong>{cloud ? 'Cloud export is on.' : 'Offline.'}</strong> {d.config.detail} {!cloud && 'Set FI_API_KEY and FI_SECRET_KEY, then run scripts/verify_future_agi_cloud.py.'} Cloud delivery has not been verified from this installation.
        </Notice>
        {d.config.problems.length > 0 && <ErrorBox message={d.config.problems.join(' ')} />}
        <div className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4 lg:grid-cols-7">
          {Object.entries(d.by_kind).map(([k, n]) => <Stat key={k} label={label(k)} value={n as number} />)}
        </div>
        <div className="grid gap-5 lg:grid-cols-2">
          <Card title="Configuration">
            <KeyValue rows={[
              ['Export', cloud ? 'Future AGI Observe (cloud)' : 'None (offline)'],
              ['Project', d.config.project_name],
              ['SDK installed', d.config.sdk_installed ? 'Yes' : 'No'],
              ['API key / secret key', `${d.config.api_key_present ? 'present' : 'not set'} / ${d.config.secret_key_present ? 'present' : 'not set'}`],
              ['Events in this process', `${d.buffered_events} buffered, ${d.exported_events} exported`],
              ['Attributes removed by redaction', d.attributes_dropped_by_redaction],
            ]} />
            <p className="mt-2 text-[12px] text-neutral-600">{d.redaction}</p>
          </Card>
          <Card title="Model calls and retries (from the database)">
            <KeyValue rows={[
              ['Calls', `${calls.count} (${calls.errors} errors, ${calls.fallbacks} fallbacks)`],
              ['Tokens', `${calls.prompt_tokens} in / ${calls.completion_tokens} out`],
              ['Latency p50 / p95', calls.latency_ms_p50 == null ? 'no calls yet' : `${Math.round(calls.latency_ms_p50)} / ${Math.round(calls.latency_ms_p95)} ms`],
              ['Cost (USD)', `$${calls.cost_usd.toFixed(4)}`],
              ['Agent tasks retried', d.totals.tasks_retried],
            ]} />
          </Card>
        </div>
        <Card title="Evaluations by evaluator">
          {Object.keys(d.totals.evaluations).length === 0 ? <Empty title="No evaluations recorded yet" /> : (
            <div className="scroll-x" tabIndex={0} role="region" aria-label="Evaluations by evaluator">
              <table className="w-full min-w-[420px]">
                <thead><tr><th className="th">Evaluator</th><th className="th">Passed</th><th className="th">Failed</th></tr></thead>
                <tbody>{Object.entries(d.totals.evaluations).map(([name, v]: any) => (
                  <tr key={name}><td className="td font-mono text-[12px]">{name}</td><td className="td tabular-nums">{v.passed}</td><td className={`td tabular-nums ${v.failed ? 'font-semibold text-red-700' : ''}`}>{v.failed}</td></tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </Card>
        <Card title="Recent trace events" actions={
          <label className="flex items-center gap-1.5 text-[12.5px]">Kind
            <select className="input !w-auto" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Filter by kind">
              <option value="">All</option>{Object.keys(d.by_kind).map((k) => <option key={k} value={k}>{label(k)}</option>)}
            </select>
          </label>}>
          {d.recent.length === 0 ? <Empty title="No events in this process yet">Run a campaign step. The buffer is cleared when the server restarts.</Empty> : (
            <div className="scroll-x" tabIndex={0} role="region" aria-label="Recent trace events">
              <table className="w-full min-w-[720px]">
                <thead><tr><th className="th">Time</th><th className="th">Kind</th><th className="th">Name</th><th className="th">Attributes (after redaction)</th><th className="th">Exported</th></tr></thead>
                <tbody>{d.recent.map((e: any, i: number) => (
                  <tr key={i}>
                    <td className="td tabular-nums text-neutral-700">{new Date(e.at * 1000).toLocaleTimeString()}</td>
                    <td className="td">{label(e.kind)}</td>
                    <td className="td font-mono text-[12px]">{e.name}</td>
                    <td className="td font-mono text-[11.5px] text-neutral-700">{Object.entries(e.attributes).map(([k, v]) => `${k}=${v}`).join('  ')}</td>
                    <td className="td">{e.exported ? 'Yes' : 'No'}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
