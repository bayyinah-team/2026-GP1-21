import { useCallback, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Banner, ConfirmDialog, EmptyState, HeaderActions, Icon, Modal, Shell, Stats, TableSkeleton, Tabs,
  deleteRequest, formatDate, getJson, sendJson, useBanner,
} from './ui.jsx';
import './attendance.css';

// Leave requests (backlog 59 to 62). Leave days are working days (Sunday to
// Thursday); the server checks every rule, these checks only help the user.

const TONES = { Pending: 'info', Approved: 'ok', Rejected: 'bad' };

// Saudi Labor Law, art. 109: the lowest annual leave an organization may give.
const MIN_ANNUAL = 21;
const MIN_ANNUAL_AFTER_FIVE = 30;

function LeaveBadge({ status }) {
  return (
    <span className={`at-badge at-${TONES[status] || 'muted'}`}>
      <span className="ws-dot" />
      {status}
    </span>
  );
}

function workingDays(start, end) {
  if (!start || !end || end < start) return 0;
  let count = 0;
  const day = new Date(`${start}T00:00:00`);
  const last = new Date(`${end}T00:00:00`);
  while (day <= last) {
    if (day.getDay() !== 5 && day.getDay() !== 6) count += 1; // Friday and Saturday are the weekend
    day.setDate(day.getDate() + 1);
  }
  return count;
}

function period(row) {
  return row.start_date === row.end_date
    ? formatDate(row.start_date)
    : `${formatDate(row.start_date)} – ${formatDate(row.end_date)}`;
}

function days(count) {
  return `${count} working day${count === 1 ? '' : 's'}`;
}

// ---------- Employee: My leave (backlog 60, 61) ----------

export function MyLeave() {
  return (
    <Shell role="Employee" title="My Leave" subtitle="Request leave and follow the status of your requests">
      <MyLeaveContent />
    </Shell>
  );
}

function MyLeaveContent() {
  const [data, setData] = useState(null);
  const [types, setTypes] = useState([]);
  const [requesting, setRequesting] = useState(false);
  const [cancelling, setCancelling] = useState(null);
  const [cancelState, setCancelState] = useState({ busy: false, error: '' });
  const { banner, success, failure, clear } = useBanner();

  const load = useCallback(() => {
    getJson('/api/leave/me/').then(setData).catch((error) => { failure(error); setData({ requests: [], balances: [] }); });
  }, [failure]);

  useEffect(() => {
    load();
    getJson('/api/leave/types/').then(setTypes).catch(() => {});
  }, [load]);

  async function cancel() {
    setCancelState({ busy: true, error: '' });
    try {
      await deleteRequest(`/api/leave/me/${cancelling.id}/`);
      setCancelling(null);
      setCancelState({ busy: false, error: '' });
      success('Leave request cancelled.');
      load();
    } catch (error) {
      setCancelState({ busy: false, error: error.message });
    }
  }

  const annual = data?.balances.find((item) => item.is_annual);
  return (
    <>
      <Banner message={banner.message} isError={banner.isError} onClose={clear} />
      <HeaderActions>
        <button type="button" className="ws-btn ws-btn-primary" onClick={() => setRequesting(true)}>
          <Icon name="plus" size={16} />Request leave
        </button>
      </HeaderActions>
      {data === null ? <TableSkeleton rows={4} /> : (
        <>
          <Stats items={data.balances.map((item) => ({
            label: `${item.leave_type} left (of ${item.limit_days})`,
            value: item.remaining_days,
            tone: item.remaining_days === 0 ? 'warn' : '',
          }))}
          />
          {annual && (
            <p className="ws-hint lv-basis">
              Annual leave is {annual.limit_days} working days for your service year
              ({formatDate(annual.year_start)} – {formatDate(annual.year_end)}). It is based on your years of service since your hire date.
            </p>
          )}
          {data.requests.length === 0 ? (
            <EmptyState icon="calendar" title="You have not requested any leave yet" />
          ) : (
            <div className="ws-table-card">
              <table className="ws-table">
                <thead><tr><th>Leave type</th><th>Period</th><th>Days</th><th>Note</th><th>Status</th><th aria-label="Actions" /></tr></thead>
                <tbody>
                  {data.requests.map((row) => (
                    <tr key={row.id}>
                      <td className="ws-task-title">{row.leave_type}</td>
                      <td>{period(row)}</td>
                      <td>{row.working_days}</td>
                      <td>{row.note || '—'}</td>
                      <td><LeaveBadge status={row.status} /></td>
                      <td>
                        {row.status === 'Pending' && (
                          <button type="button" className="ws-btn ws-btn-sm ws-btn-secondary" onClick={() => setCancelling(row)}>
                            Cancel request
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {requesting && createPortal(
        <LeaveRequestForm
          types={types}
          balances={data?.balances || []}
          onClose={() => setRequesting(false)}
          onSaved={() => { setRequesting(false); success('Leave request sent to your manager.'); load(); }}
        />,
        document.body,
      )}

      {cancelling && (
        <ConfirmDialog
          title="Cancel leave request"
          message={`Cancel your ${cancelling.leave_type.toLowerCase()} request for ${period(cancelling)}?`}
          confirmLabel="Cancel request"
          cancelLabel="Keep it"
          busy={cancelState.busy}
          error={cancelState.error}
          onConfirm={cancel}
          onCancel={() => { setCancelling(null); setCancelState({ busy: false, error: '' }); }}
        />
      )}
    </>
  );
}

function LeaveRequestForm({ types, balances, onClose, onSaved }) {
  const [form, setForm] = useState({ leave_type_id: types[0]?.id ?? '', start_date: '', end_date: '', note: '' });
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const count = workingDays(form.start_date, form.end_date);
  const balance = balances.find((item) => String(item.leave_type_id) === String(form.leave_type_id));

  const set = (field) => (event) => setForm({ ...form, [field]: event.target.value });

  async function save(event) {
    event.preventDefault();
    const problems = {};
    if (!form.leave_type_id) problems.leave_type_id = 'Choose a leave type.';
    if (!form.start_date) problems.start_date = 'Enter the start date.';
    if (!form.end_date) problems.end_date = 'Enter the end date.';
    else if (form.start_date && form.end_date < form.start_date) problems.end_date = 'The end date cannot be before the start date.';
    else if (form.start_date && count === 0) problems.end_date = 'The period has no working days (Sunday to Thursday).';
    setErrors(problems);
    if (Object.keys(problems).length) return;
    setBusy(true);
    try {
      await sendJson('/api/leave/me/', 'POST', { ...form, leave_type_id: Number(form.leave_type_id) });
      onSaved();
    } catch (error) {
      setErrors({ detail: error.message });
      setBusy(false);
    }
  }

  return (
    <Modal title="Request leave" onClose={busy ? () => {} : onClose}>
      <form className="ws-form" onSubmit={save} noValidate>
        {errors.detail && <div className="ws-form-error" role="alert">{errors.detail}</div>}
        <label className="ws-field">
          <span className="ws-label">Leave type</span>
          <select className="ws-select" value={form.leave_type_id} onChange={set('leave_type_id')} required>
            {types.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
          {errors.leave_type_id && <span className="lv-field-error">{errors.leave_type_id}</span>}
        </label>
        <div className="ws-form-grid">
          <label className="ws-field">
            <span className="ws-label">Start date</span>
            <input className="ws-input" type="date" value={form.start_date} onChange={set('start_date')} required />
            {errors.start_date && <span className="lv-field-error">{errors.start_date}</span>}
          </label>
          <label className="ws-field">
            <span className="ws-label">End date</span>
            <input className="ws-input" type="date" value={form.end_date} min={form.start_date || undefined} onChange={set('end_date')} required />
            {errors.end_date && <span className="lv-field-error">{errors.end_date}</span>}
          </label>
        </div>
        <p className="ws-hint">
          {count > 0 ? `${days(count)} (Friday and Saturday are not counted).` : 'Only working days (Sunday to Thursday) are counted.'}
          {balance && ` You have ${balance.remaining_days} of ${balance.limit_days} left this year.`}
        </p>
        <label className="ws-field">
          <span className="ws-label">Note <span className="ws-optional">(optional)</span></span>
          <textarea className="ws-input" rows={3} maxLength={1000} value={form.note} onChange={set('note')} />
        </label>
        <div className="ws-form-actions">
          <button type="submit" className="ws-btn ws-btn-primary" disabled={busy}>{busy ? 'Sending…' : 'Send request'}</button>
          <button type="button" className="ws-btn ws-btn-secondary" disabled={busy} onClick={onClose}>Cancel</button>
        </div>
      </form>
    </Modal>
  );
}

// ---------- Manager: Leave requests of the team (backlog 62) ----------

export function TeamLeave() {
  return (
    <Shell role="Manager" title="Leave requests" subtitle="Approve or reject the leave requests of your team">
      <TeamLeaveContent />
    </Shell>
  );
}

function TeamLeaveContent() {
  const [rows, setRows] = useState(null);
  const [tab, setTab] = useState('Pending');
  const [reviewing, setReviewing] = useState(null);
  const { banner, success, failure, clear } = useBanner();

  const load = useCallback(() => {
    getJson('/api/leave/team/').then(setRows).catch((error) => { failure(error); setRows([]); });
  }, [failure]);
  useEffect(load, [load]);

  const shown = useMemo(() => (rows || []).filter((row) => tab === 'All' || row.status === tab), [rows, tab]);
  const count = (status) => (rows || []).filter((row) => row.status === status).length;

  return (
    <>
      <Banner message={banner.message} isError={banner.isError} onClose={clear} />
      <Tabs
        tabs={[['Pending', 'Pending', count('Pending')], ['Approved', 'Approved', count('Approved')], ['Rejected', 'Rejected', count('Rejected')], ['All', 'All', rows?.length]]}
        active={tab}
        onChange={setTab}
      />
      {rows === null ? <TableSkeleton rows={4} /> : shown.length === 0 ? (
        <EmptyState icon="calendar" title={tab === 'Pending' ? 'No leave requests are waiting for you' : 'No leave requests to show'} />
      ) : (
        <div className="ws-table-card">
          <table className="ws-table">
            <thead><tr><th>Employee</th><th>Leave type</th><th>Period</th><th>Days</th><th>Status</th><th aria-label="Actions" /></tr></thead>
            <tbody>
              {shown.map((row) => (
                <tr key={row.id}>
                  <td className="ws-task-title">{row.employee_name}<span className="ws-hint lv-sub">{row.job_title}</span></td>
                  <td>{row.leave_type}</td>
                  <td>{period(row)}</td>
                  <td>{row.working_days}</td>
                  <td><LeaveBadge status={row.status} /></td>
                  <td>
                    {row.status === 'Pending' && (
                      <button type="button" className="ws-btn ws-btn-sm ws-btn-primary" onClick={() => setReviewing(row)}>Review</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {reviewing && createPortal(
        <ReviewDialog
          row={reviewing}
          onClose={() => setReviewing(null)}
          onDone={(result) => {
            setReviewing(null);
            success(`${result.employee_name}'s request was ${result.status.toLowerCase()}.`);
            load();
          }}
        />,
        document.body,
      )}
    </>
  );
}

function ReviewDialog({ row, onClose, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function decide(decision) {
    setBusy(true);
    setError('');
    try {
      onDone(await sendJson(`/api/leave/team/${row.id}/review/`, 'POST', { decision }));
    } catch (requestError) {
      setError(requestError.message);
      setBusy(false);
    }
  }

  return (
    <Modal title={`Leave request · ${row.employee_name}`} onClose={busy ? () => {} : onClose}>
      {error && <div className="ws-form-error" role="alert">{error}</div>}
      <dl className="lv-details">
        <dt>Leave type</dt><dd>{row.leave_type}</dd>
        <dt>Start date</dt><dd>{formatDate(row.start_date)}</dd>
        <dt>End date</dt><dd>{formatDate(row.end_date)}</dd>
        <dt>Working days</dt><dd>{row.working_days}</dd>
        <dt>Note</dt><dd>{row.note || '—'}</dd>
        {row.balance && (
          <>
            <dt>Balance</dt>
            <dd>{row.balance.remaining_days} of {row.balance.limit_days} days left this year (this request already counted)</dd>
          </>
        )}
      </dl>
      <h4 className="lv-heading">Also away in this period</h4>
      {row.team_absences?.length ? (
        <ul className="lv-list">
          {row.team_absences.map((item) => (
            <li key={`${item.employee_name}-${item.start_date}`}>
              {item.employee_name}: {item.leave_type}, {period(item)} <LeaveBadge status={item.status} />
            </li>
          ))}
        </ul>
      ) : <p className="ws-hint">Nobody else in your team has leave in this period.</p>}
      <div className="ws-form-actions">
        <button type="button" className="ws-btn ws-btn-primary" disabled={busy} onClick={() => decide('approve')}>Approve</button>
        <button type="button" className="ws-btn ws-btn-danger" disabled={busy} onClick={() => decide('reject')}>Reject</button>
        <button type="button" className="ws-btn ws-btn-secondary" disabled={busy} onClick={onClose}>Close</button>
      </div>
    </Modal>
  );
}

// ---------- HR: Leave types (backlog 59) ----------

export function HRLeaveTypes() {
  return (
    <Shell role="HR" title="Leave types" subtitle="The kinds of leave employees can request and their yearly limits">
      <HRLeaveTypesContent />
    </Shell>
  );
}

function HRLeaveTypesContent() {
  const [types, setTypes] = useState(null);
  const [editing, setEditing] = useState(null); // {} for a new type
  const { banner, success, failure, clear } = useBanner();

  const load = useCallback(() => {
    getJson('/api/leave/types/').then(setTypes).catch((error) => { failure(error); setTypes([]); });
  }, [failure]);
  useEffect(load, [load]);

  return (
    <>
      <Banner message={banner.message} isError={banner.isError} onClose={clear} />
      <HeaderActions>
        <button type="button" className="ws-btn ws-btn-primary" onClick={() => setEditing({})}>
          <Icon name="plus" size={16} />Add leave type
        </button>
      </HeaderActions>
      {types === null ? <TableSkeleton rows={3} /> : (
        <div className="ws-table-card">
          <table className="ws-table">
            <thead><tr><th>Leave type</th><th>Yearly limit (working days)</th><th aria-label="Actions" /></tr></thead>
            <tbody>
              {types.map((item) => (
                <tr key={item.id}>
                  <td className="ws-task-title">{item.name}</td>
                  <td>
                    {item.is_annual
                      ? `${item.limit_days}, or ${item.limit_days_after_five_years} after five years of service`
                      : item.limit_days}
                  </td>
                  <td>
                    <button type="button" className="ws-btn ws-btn-sm ws-btn-secondary" onClick={() => setEditing(item)}>
                      <Icon name="edit" size={14} />Edit
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {editing && createPortal(
        <LeaveTypeForm
          item={editing}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); success('Leave type saved.'); load(); }}
        />,
        document.body,
      )}
    </>
  );
}

function LeaveTypeForm({ item, onClose, onSaved }) {
  const isNew = item.id === undefined;
  const [name, setName] = useState(item.name || '');
  const [limit, setLimit] = useState(item.limit_days ?? '');
  const [limitAfter, setLimitAfter] = useState(item.limit_days_after_five_years ?? '');
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);

  async function save(event) {
    event.preventDefault();
    const problems = {};
    if (!name.trim()) problems.name = 'Enter a leave type name.';
    // Saudi Labor Law, art. 109: at least 21 days, and at least 30 after five years.
    const minimum = item.is_annual ? MIN_ANNUAL : 0;
    if (limit === '') problems.limit_days = 'Enter the yearly limit in days.';
    else if (!Number.isInteger(Number(limit))) problems.limit_days = 'Enter a whole number of days.';
    else if (Number(limit) < minimum) problems.limit_days = item.is_annual ? `Annual leave cannot be less than ${MIN_ANNUAL} days (Saudi Labor Law, art. 109).` : 'The yearly limit cannot be negative.';
    if (item.is_annual) {
      if (limitAfter === '') problems.limit_days_after_five_years = 'Enter the days after five years of service.';
      else if (!Number.isInteger(Number(limitAfter))) problems.limit_days_after_five_years = 'Enter a whole number of days.';
      else if (Number(limitAfter) < MIN_ANNUAL_AFTER_FIVE) problems.limit_days_after_five_years = `Annual leave after five years cannot be less than ${MIN_ANNUAL_AFTER_FIVE} days (Saudi Labor Law, art. 109).`;
      else if (limit !== '' && Number(limitAfter) < Number(limit)) problems.limit_days_after_five_years = 'This cannot be less than the days before five years.';
    }
    setErrors(problems);
    if (Object.keys(problems).length) return;
    setBusy(true);
    const body = item.is_annual
      ? { name, limit_days: Number(limit), limit_days_after_five_years: Number(limitAfter) }
      : { name, limit_days: Number(limit) };
    try {
      await sendJson(isNew ? '/api/leave/types/' : `/api/leave/types/${item.id}/`, isNew ? 'POST' : 'PATCH', body);
      onSaved();
    } catch (error) {
      setErrors({ detail: error.message });
      setBusy(false);
    }
  }

  return (
    <Modal title={isNew ? 'Add leave type' : `Edit ${item.name}`} onClose={busy ? () => {} : onClose}>
      <form className="ws-form" onSubmit={save} noValidate>
        {errors.detail && <div className="ws-form-error" role="alert">{errors.detail}</div>}
        <label className="ws-field">
          <span className="ws-label">Name</span>
          <input className="ws-input" value={name} maxLength={255} onChange={(event) => setName(event.target.value)} required />
          {errors.name && <span className="lv-field-error">{errors.name}</span>}
        </label>
        {item.is_annual ? (
          <>
            <p className="ws-hint">Each employee gets the first figure until five full years of service from their hire date, then the second. The Saudi Labor Law (art. 109) sets at least {MIN_ANNUAL} and {MIN_ANNUAL_AFTER_FIVE} working days; you can give more, not less. New figures apply to requests submitted after the change.</p>
            <div className="ws-form-grid">
              <label className="ws-field">
                <span className="ws-label">Before five years (working days)</span>
                <input className="ws-input" type="number" min={MIN_ANNUAL} max="366" step="1" value={limit} onChange={(event) => setLimit(event.target.value)} required />
                {errors.limit_days && <span className="lv-field-error">{errors.limit_days}</span>}
              </label>
              <label className="ws-field">
                <span className="ws-label">After five years (working days)</span>
                <input className="ws-input" type="number" min={MIN_ANNUAL_AFTER_FIVE} max="366" step="1" value={limitAfter} onChange={(event) => setLimitAfter(event.target.value)} required />
                {errors.limit_days_after_five_years && <span className="lv-field-error">{errors.limit_days_after_five_years}</span>}
              </label>
            </div>
          </>
        ) : (
          <label className="ws-field">
            <span className="ws-label">Yearly limit (working days)</span>
            <input className="ws-input" type="number" min="0" max="366" step="1" value={limit} onChange={(event) => setLimit(event.target.value)} required />
            {errors.limit_days && <span className="lv-field-error">{errors.limit_days}</span>}
            {!isNew && <span className="ws-hint">A new limit applies to requests submitted after the change.</span>}
          </label>
        )}
        <div className="ws-form-actions">
          <button type="submit" className="ws-btn ws-btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
          <button type="button" className="ws-btn ws-btn-secondary" disabled={busy} onClick={onClose}>Cancel</button>
        </div>
      </form>
    </Modal>
  );
}
