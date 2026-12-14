// Today's attendance, shared by the home card and the navigation bar button,
// so a check-in from one place updates the other at once.
import { useEffect, useState } from 'react';
import { apiRequest, responseData } from './api.js';

let current = { data: null, error: '', busy: false };
let loading = null;
const listeners = new Set();

function publish(changes) {
  current = { ...current, ...changes };
  listeners.forEach((listener) => listener(current));
}

export function loadToday() {
  if (!loading) {
    loading = apiRequest('/api/attendance/today/')
      .then(responseData)
      .then((data) => publish({ data, error: '' }))
      .catch((error) => publish({ error: error.message }))
      .finally(() => { loading = null; });
  }
  return loading;
}

// kind is 'check-in' or 'check-out'. The server decides the time.
export async function recordAttendance(kind) {
  publish({ busy: true, error: '' });
  try {
    const response = await apiRequest(`/api/attendance/${kind}/`, { method: 'POST' });
    publish({ data: await responseData(response), busy: false });
  } catch (error) {
    publish({ error: error.message, busy: false });
  }
}

export function useAttendanceToday() {
  const [state, setState] = useState(current);
  useEffect(() => {
    listeners.add(setState);
    if (!current.data) loadToday();
    return () => listeners.delete(setState);
  }, []);
  return state;
}

// "13:05:00" or "13:05" -> "13:05" (24-hour, Saudi Arabia time from the server)
export function formatClock(value) {
  return value ? value.slice(0, 5) : '—';
}
