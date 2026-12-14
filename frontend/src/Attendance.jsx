import { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { formatClock, recordAttendance, useAttendanceToday } from './attendanceToday.js';
import {
  Banner, EmptyState, HeaderActions, Icon, Modal, Shell, Stats, TableSkeleton, formatDate, getJson, sendJson, useBanner,
} from './ui.jsx';
import './attendance.css';

// ---------- Shared pieces ----------

const TONES = {
  'On time': 'ok',
  Late: 'warn',
  'Early leave': 'warn',
  'Late, Early leave': 'warn',
  Absent: 'bad',
  'Missing check-out': 'bad',
  'On leave': 'muted',
  'Currently checked in': 'info',
  'Not checked in yet': 'muted',
};

export function AttendanceBadge({ status }) {
  if (!status) return null;
  return (
    <span className={`at-badge at-${TONES[status] || 'muted'}`}>
      <span className="ws-dot" />
      {status}
    </span>
  );
}

// Status filter on the HR page. "Late" and "Early leave" also match "Late, Early leave".
const STATUS_FILTERS = [
  'On time', 'Late', 'Early leave', 'Absent', 'Missing check-out', 'On leave',
  'Currently checked in', 'Not checked in yet',
];

function hasStatus(row, wanted) {
  return !wanted || (row.status || '').split(', ').includes(wanted);
}

function currentMonth() {
  return new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Riyadh' }).slice(0, 7);
}

function MonthPicker({ value, onChange }) {
  return (
    <label className="ws-field at-month">
      <span className="ws-label">Month</span>
      <input className="ws-input" type="month" value={value} max={currentMonth()} onChange={(event) => event.target.value && onChange(event.target.value)} />
    </label>
  );
}

// ---------- Employee: Today's attendance card (top of the home page) ----------

export function TodayAttendanceCard() {
  const { data, error, busy } = useAttendanceToday();
  if (!data) {
    return (
      <section className="ws-card at-today" aria-busy={!error}>
        <div className="at-today-head"><Icon name="clock" size={18} /><h3>Today&apos;s attendance</h3></div>
        {error ? <div className="ws-form-error" role="alert">{error}</div> : <p className="ws-hint">Loading…</p>}
      </section>
    );
  }

  let body;
  let action = null;
  if (data.state === 'weekend') {
    body = <p className="at-today-main">Weekend</p>;
  } else if (data.state === 'on_leave') {
    body = <p className="at-today-main">On leave today</p>;
  } else if (data.state === 'too_early' || data.state === 'check_in_closed') {
    body = (
      <p className="at-today-main">
        <span>Workday hours: {formatClock(data.workday_start)} – {formatClock(data.workday_end)}</span>
        <span className="ws-hint">{data.message}</span>
      </p>
    );
  } else if (data.state === 'not_checked_in') {
    body = (
      <p className="at-today-main">
        <span>Workday hours: {formatClock(data.workday_start)} – {formatClock(data.workday_end)}</span>
        <span className="ws-hint">{data.grace_minutes} min grace period</span>
      </p>
    );
    action = (
      <button type="button" className="ws-btn ws-btn-primary" disabled={busy} onClick={() => recordAttendance('check-in')}>
        <Icon name="check" size={16} />{busy ? 'Checking in…' : 'Check in'}
      </button>
    );
  } else if (data.state === 'checked_in') {
    body = (
      <p className="at-today-main">
        Checked in at {formatClock(data.check_in_time)}
        <AttendanceBadge status={data.is_late ? 'Late' : 'On time'} />
      </p>
    );
    action = (
      <button type="button" className="ws-btn ws-btn-secondary" disabled={busy} onClick={() => recordAttendance('check-out')}>
        <Icon name="logout" size={16} />{busy ? 'Checking out…' : 'Check out'}
      </button>
    );
  } else {
    body = (
      <p className="at-today-main">
        <span>Checked in at {formatClock(data.check_in_time)} · Checked out at {formatClock(data.check_out_time)}</span>
        <AttendanceBadge status={data.status} />
      </p>
    );
  }

  return (
    <section className="ws-card at-today">
      <div className="at-today-head">
        <Icon name="clock" size={18} />
        <h3>Today&apos;s attendance</h3>
        <span className="ws-hint">{data.day}, {formatDate(data.date)}</span>
      </div>
      {error && <div className="ws-form-error" role="alert">{error}</div>}
      <div className="at-today-body">
        {body}
        {action}
      </div>
    </section>
  );
}

// ---------- Employee: My Attendance (read only) ----------

export function MyAttendance() {
  return (
    <Shell role="Employee" title="My Attendance" subtitle="Your check-in and check-out times for each working day">
      <MyAttendanceContent />
    </Shell>
  );
}

function MyAttendanceContent() {
  const [month, setMonth] = useState(currentMonth());
  const [data, setData] = useState(null);
  const { banner, failure, clear } = useBanner();

  useEffect(() => {
    setData(null);
    getJson(`/api/attendance/me/?month=${month}`)
      .then(setData)
      .catch((error) => { failure(error); setData({ rows: [], summary: { late: 0, missing_check_out: 0, absent: 0 } }); });
  }, [month, failure]);

  return (
    <>
      <Banner message={banner.message} isError={banner.isError} onClose={clear} />
      <div className="ws-toolbar at-toolbar"><MonthPicker value={month} onChange={setMonth} /></div>
      {data === null ? <TableSkeleton rows={6} /> : (
        <>
          <Stats items={[
            { label: 'Late', value: data.summary.late, tone: data.summary.late ? 'warn' : '' },
            { label: 'Missing check-out', value: data.summary.missing_check_out, tone: data.summary.missing_check_out ? 'danger' : '' },
            { label: 'Absent', value: data.summary.absent, tone: data.summary.absent ? 'danger' : '' },
          ]}
          />
          {data.rows.length === 0 ? (
            <EmptyState icon="clock" title="No working days to show for this month" />
          ) : (
            <div className="ws-table-card">
              <table className="ws-table">
                <thead><tr><th>Date</th><th>Day</th><th>Check-in</th><th>Check-out</th><th>Status</th></tr></thead>
                <tbody>
                  {[...data.rows].reverse().map((row) => (
                    <tr key={row.date}>
                      <td>{formatDate(row.date)}</td>
                      <td>{row.day}</td>
                      <td>{formatClock(row.check_in_time)}</td>
                      <td>{formatClock(row.check_out_time)}</td>
                      <td>
                        <AttendanceBadge status={row.status} />
                        {row.status === 'Missing check-out' && <span className="at-note">Contact HR to correct this record</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </>
  );
}

// ---------- HR: Attendance ----------

export function HRAttendance() {
  return (
    <Shell role="HR" title="Attendance" subtitle="Check-in and check-out records of the employees in your organization">
      <HRAttendanceContent />
    </Shell>
  );
}

function HRAttendanceContent() {
  const [month, setMonth] = useState(currentMonth());
  const [department, setDepartment] = useState('');
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [departments, setDepartments] = useState([]);
  const [data, setData] = useState(null);
  const [editing, setEditing] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const { banner, success, failure, clear } = useBanner();

  useEffect(() => {
    getJson('/api/accounts/departments/').then(setDepartments).catch(() => {});
  }, []);

  useEffect(() => {
    const params = new URLSearchParams({ month });
    if (department) params.set('department', department);
    getJson(`/api/attendance/?${params}`)
      .then(setData)
      .catch((error) => { failure(error); setData({ rows: [], employees: [] }); });
  }, [month, department, reloadKey, failure]);

  const rows = useMemo(() => {
    const text = search.trim().toLowerCase();
    const all = data ? data.rows : [];
    return all.filter((row) => (!text || row.employee_name.toLowerCase().includes(text))
      && hasStatus(row, statusFilter));
  }, [data, search, statusFilter]);

  return (
    <>
      <Banner message={banner.message} isError={banner.isError} onClose={clear} />
      <HeaderActions>
        <button type="button" className="ws-btn ws-btn-secondary" onClick={() => setSettingsOpen(true)}>
          <Icon name="clock" size={16} />Workday settings
        </button>
      </HeaderActions>
      <div className="ws-toolbar at-toolbar">
        <MonthPicker value={month} onChange={(value) => { setData(null); setMonth(value); }} />
        <label className="ws-field">
          <span className="ws-label">Department</span>
          <select className="ws-select" value={department} onChange={(event) => { setData(null); setDepartment(event.target.value); }}>
            <option value="">All departments</option>
            {departments.map((item) => <option key={item.id} value={item.name}>{item.name}</option>)}
          </select>
        </label>
        <label className="ws-field">
          <span className="ws-label">Status</span>
          <select className="ws-select" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
            <option value="">All statuses</option>
            {STATUS_FILTERS.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
        <label className="ws-field at-search">
          <span className="ws-label">Employee</span>
          <span className="ws-search">
            <Icon name="search" size={15} />
            <input type="search" placeholder="Search by name" value={search} onChange={(event) => setSearch(event.target.value)} aria-label="Search employees by name" />
          </span>
        </label>
      </div>

      {data === null ? <TableSkeleton rows={6} /> : rows.length === 0 ? (
        <EmptyState icon="clock" title="No attendance records match these filters" />
      ) : (
        <div className="ws-table-card">
          <table className="ws-table">
            <thead>
              <tr><th>Employee</th><th>Department</th><th>Date</th><th>Check-in</th><th>Check-out</th><th>Status</th><th aria-label="Actions" /></tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={`${row.employee_id}-${row.date}`}>
                  <td className="ws-task-title">
                    {row.employee_name}
                    {row.late_warning && (
                      <span className="at-warning" title={`Late ${row.late_count_this_month} times this month`} aria-label={`Late ${row.late_count_this_month} times this month`}>
                        <Icon name="alert" size={15} />
                      </span>
                    )}
                  </td>
                  <td>{row.department || '—'}</td>
                  <td>{formatDate(row.date)} <span className="ws-hint">{row.day.slice(0, 3)}</span></td>
                  <td>{formatClock(row.check_in_time)}</td>
                  <td>{formatClock(row.check_out_time)}</td>
                  <td><AttendanceBadge status={row.status} /></td>
                  <td>
                    <button type="button" className="ws-btn ws-btn-sm ws-btn-secondary" onClick={() => setEditing(row)}>
                      <Icon name="edit" size={14} />Edit
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {settingsOpen && createPortal(
        <WorkdaySettingsDialog
          onClose={() => setSettingsOpen(false)}
          onSaved={() => {
            setSettingsOpen(false);
            success('Workday settings saved.');
          }}
        />,
        document.body,
      )}

      {editing && createPortal(
        <EditAttendance
          row={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            setReloadKey((key) => key + 1);
            success('Attendance record saved.');
          }}
        />,
        document.body,
      )}
    </>
  );
}

function EditAttendance({ row, onClose, onSaved }) {
  const [checkIn, setCheckIn] = useState(row.check_in_time || '');
  const [checkOut, setCheckOut] = useState(row.check_out_time || '');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function save(event) {
    event.preventDefault();
    setError('');
    if (!checkIn) { setError('Enter the check-in time.'); return; }
    if (checkOut && checkOut <= checkIn) { setError('Check-out time must be later than check-in time.'); return; }
    setBusy(true);
    try {
      await sendJson(`/api/attendance/${row.employee_id}/${row.date}/`, 'PATCH', {
        check_in_time: checkIn,
        check_out_time: checkOut || null,
      });
      onSaved();
    } catch (requestError) {
      setError(requestError.message);
      setBusy(false);
    }
  }

  return (
    <Modal title={`Edit attendance · ${row.employee_name}`} onClose={busy ? () => {} : onClose}>
      <form className="ws-form" onSubmit={save} noValidate>
        <p className="ws-description">{row.day}, {formatDate(row.date)}</p>
        {error && <div className="ws-form-error" role="alert">{error}</div>}
        <div className="ws-form-grid">
          <label className="ws-field">
            <span className="ws-label">Check-in</span>
            <input className="ws-input" type="time" value={checkIn} onChange={(event) => setCheckIn(event.target.value)} required />
          </label>
          <label className="ws-field">
            <span className="ws-label">Check-out</span>
            <input className="ws-input" type="time" value={checkOut} onChange={(event) => setCheckOut(event.target.value)} />
          </label>
        </div>
        <div className="ws-form-actions">
          <button type="submit" className="ws-btn ws-btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
          <button type="button" className="ws-btn ws-btn-secondary" disabled={busy} onClick={onClose}>Cancel</button>
        </div>
      </form>
    </Modal>
  );
}

// ---------- HR: Workday settings (button at the top of the Attendance page) ----------

function WorkdaySettingsDialog({ onClose, onSaved }) {
  const [form, setForm] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getJson('/api/attendance/settings/').then(setForm).catch((requestError) => setError(requestError.message));
  }, []);

  async function save(event) {
    event.preventDefault();
    setError('');
    const grace = Number(form.grace_minutes);
    if (!form.workday_start || !form.workday_end) { setError('Enter the start and end times.'); return; }
    if (form.workday_end <= form.workday_start) { setError('Workday end must be later than workday start.'); return; }
    if (!Number.isInteger(grace) || grace < 0 || grace > 120) { setError('Grace period must be between 0 and 120 minutes.'); return; }
    setBusy(true);
    try {
      await sendJson('/api/attendance/settings/', 'PUT', { ...form, grace_minutes: grace });
      onSaved();
    } catch (requestError) {
      setError(requestError.message);
      setBusy(false);
    }
  }

  const set = (field) => (event) => setForm({ ...form, [field]: event.target.value });
  return (
    <Modal title="Workday settings" onClose={busy ? () => {} : onClose}>
      <p className="ws-description">A check-in after the start time plus the grace period is late, and a check-out before the end time minus the grace period is an early leave. Changes apply to new check-ins and check-outs only.</p>
      {error && <div className="ws-form-error" role="alert">{error}</div>}
      {!form ? (!error && <p className="ws-hint">Loading…</p>) : (
        <form className="ws-form" onSubmit={save} noValidate>
          <div className="ws-form-grid">
            <label className="ws-field">
              <span className="ws-label">Start time</span>
              <input className="ws-input" type="time" value={form.workday_start} onChange={set('workday_start')} required />
            </label>
            <label className="ws-field">
              <span className="ws-label">End time</span>
              <input className="ws-input" type="time" value={form.workday_end} onChange={set('workday_end')} required />
            </label>
          </div>
          <label className="ws-field">
            <span className="ws-label">Grace period (minutes)</span>
            <input className="ws-input" type="number" min="0" max="120" step="1" value={form.grace_minutes} onChange={set('grace_minutes')} required />
          </label>
          <div className="ws-form-actions">
            <button type="submit" className="ws-btn ws-btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
            <button type="button" className="ws-btn ws-btn-secondary" disabled={busy} onClick={onClose}>Cancel</button>
          </div>
        </form>
      )}
    </Modal>
  );
}
