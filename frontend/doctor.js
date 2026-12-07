/*
 * AgendaSaúde — área do profissional (role 'professional').
 * Carregado antes de app.js: usa os utilitários globais de app.js (api, $, escapeHtml,
 * showToast, formatDate, state) somente em tempo de execução, nunca no carregamento.
 * Contrato: docs/misiones/.../profissional-api-contract/openapi-area-profissional.yaml (v1.2)
 */

const doctorState = {
  weekStart: null,       // null = semana atual (o servidor decide)
  agenda: null,          // último WeekAgenda recebido
  bundle: null,          // RecordBundle aberto
  agendaRequest: 0,      // descarta respostas antigas ao navegar rápido entre semanas
};

const RECORD_STATUS = {
  PENDENTE: { label: 'Pendente', css: 'pending', action: 'Atender' },
  RASCUNHO: { label: 'Rascunho', css: 'draft', action: 'Atender' },
  FINALIZADO: { label: 'Finalizado', css: 'done', action: 'Ver prontuário' },
};

const TEXT_FIELDS = {
  chief_complaint: 'recordChiefComplaint',
  anamnesis: 'recordAnamnesis',
  physical_exam: 'recordPhysicalExam',
  diagnosis: 'recordDiagnosis',
  prescription: 'recordPrescription',
  notes: 'recordNotes',
  blood_pressure: 'recordBloodPressure',
};

const NUMBER_FIELDS = {
  heart_rate: 'recordHeartRate',
  temperature: 'recordTemperature',
  weight: 'recordWeight',
  height: 'recordHeight',
};

const byId = (id) => document.getElementById(id);

/* ---------- formatação segura (nunca exibe undefined/null/NaN/Invalid Date) ---------- */

function displayValue(value) {
  if (value === null || value === undefined) return '—';
  const text = String(value).trim();
  return text === '' ? '—' : text;
}

function safeDate(value) {
  if (!value) return '—';
  const text = formatDate(value);
  return text === 'Invalid Date' ? '—' : text;
}

function formatTimestamp(value) {
  // Timestamps SQLite em UTC: "AAAA-MM-DD HH:MM:SS".
  if (!value) return '—';
  const date = new Date(`${String(value).replace(' ', 'T')}Z`);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
}

function weekdayName(value) {
  const date = new Date(`${value}T12:00:00`);
  if (Number.isNaN(date.getTime())) return '—';
  const name = date.toLocaleDateString('pt-BR', { weekday: 'long' });
  return name.charAt(0).toUpperCase() + name.slice(1);
}

function toIsoDate(date) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60 * 1000);
  return local.toISOString().slice(0, 10);
}

function todayIso() {
  return toIsoDate(new Date());
}

function shiftWeek(isoDate, days) {
  const date = new Date(`${isoDate}T12:00:00`);
  date.setDate(date.getDate() + days);
  return toIsoDate(date);
}

function doctorGreeting(user) {
  const fullName = (user.doctor && user.doctor.name) || user.name || '';
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return 'Olá!';
  if (/^dra?\.?$/i.test(parts[0]) && parts[1]) {
    const title = parts[0].toLowerCase().startsWith('dra') ? 'Dra.' : 'Dr.';
    return `Olá, ${title} ${parts[1]}!`;
  }
  return `Olá, ${parts[0]}!`;
}

/* ---------- entrada / saída da área ---------- */

async function enterDoctorArea() {
  byId('doctorSection').classList.remove('hidden');
  byId('doctorWelcomeTitle').textContent = doctorGreeting(state.user);
  const doctor = state.user.doctor;
  byId('doctorSpecialty').textContent = doctor ? displayValue(doctor.specialty) : 'Profissional';
  showAgendaView(false);
  await loadDoctorAgenda();
}

function resetDoctorArea() {
  doctorState.weekStart = null;
  doctorState.agenda = null;
  doctorState.bundle = null;
  doctorState.agendaRequest += 1;
  byId('doctorSection').classList.add('hidden');
  byId('doctorAgendaList').innerHTML = '';
  byId('recordForm').reset();
  showAgendaView(false);
}

function showAgendaView(moveFocus) {
  byId('doctorAgendaView').classList.remove('hidden');
  byId('recordView').classList.add('hidden');
  doctorState.bundle = null;
  if (moveFocus) byId('agendaTitle').focus();
}

/* ---------- agenda semanal ---------- */

async function loadDoctorAgenda() {
  const requestId = ++doctorState.agendaRequest;
  const list = byId('doctorAgendaList');
  list.setAttribute('aria-busy', 'true');
  if (!doctorState.agenda) list.innerHTML = '<div class="empty-state">Carregando agenda...</div>';
  try {
    const query = doctorState.weekStart ? `?start=${encodeURIComponent(doctorState.weekStart)}` : '';
    const data = await api(`/api/doctor/agenda${query}`);
    if (requestId !== doctorState.agendaRequest) return;
    doctorState.agenda = data;
    doctorState.weekStart = data.week_start;
    renderAgenda(data);
  } catch (error) {
    if (requestId !== doctorState.agendaRequest) return;
    if (!doctorState.agenda) list.innerHTML = '<div class="empty-state">Não foi possível carregar a agenda.</div>';
    showToast(error.message, 'error');
  } finally {
    if (requestId === doctorState.agendaRequest) list.setAttribute('aria-busy', 'false');
  }
}

function renderAgenda(data) {
  const summary = data.summary || {};
  byId('weekRangeLabel').textContent = `${safeDate(data.week_start)} a ${safeDate(data.week_end)}`;
  byId('weekTotalCount').textContent = Number(summary.total) || 0;
  byId('weekFinalizedCount').textContent = Number(summary.finalized) || 0;
  byId('weekPendingCount').textContent = Number(summary.pending) || 0;

  const today = todayIso();
  const days = Array.isArray(data.days) ? data.days : [];
  const list = byId('doctorAgendaList');
  list.innerHTML = days.map((day) => renderAgendaDay(day, today)).join('');
}

function renderAgendaDay(day, today) {
  const appointments = Array.isArray(day.appointments) ? day.appointments : [];
  const isToday = day.date === today;
  const name = weekdayName(day.date);
  const date = safeDate(day.date);
  const body = appointments.length
    ? `<div class="appointments-list">${appointments.map(renderAgendaItem).join('')}</div>`
    : '<p class="empty-state agenda-empty">Sem atendimentos neste dia.</p>';
  return `
    <section class="agenda-day ${isToday ? 'today' : ''}" aria-label="${escapeHtml(`${name}, ${date}`)}">
      <div class="agenda-day-heading">
        <h3>${escapeHtml(name)}</h3>
        <span>${escapeHtml(date)}</span>
        ${isToday ? '<span class="status-tag today-tag">HOJE</span>' : ''}
        ${appointments.length ? `<span class="agenda-day-count">${appointments.length} ${appointments.length === 1 ? 'consulta' : 'consultas'}</span>` : ''}
      </div>
      ${body}
    </section>`;
}

function renderAgendaItem(item) {
  const status = RECORD_STATUS[item.record_status] || RECORD_STATUS.PENDENTE;
  const patient = item.patient || {};
  const time = displayValue(item.appointment_time);
  const patientName = displayValue(patient.name);
  return `
    <article class="appointment-card">
      <div class="appointment-main">
        <div class="date-badge"><strong>${escapeHtml(time)}</strong><span>horário</span></div>
        <div class="appointment-info">
          <strong>${escapeHtml(patientName)}</strong>
          <span>${escapeHtml(displayValue(patient.email))}</span>
          <div><span class="status-tag ${status.css}">${escapeHtml(status.label.toUpperCase())}</span>${appointmentStatusTag(item)}</div>
        </div>
      </div>
      <div class="appointment-actions">
        <button class="small-button ${status.css === 'done' ? '' : 'primary-action'}" type="button"
          data-action="open-record" data-id="${Number(item.id)}"
          aria-label="${escapeHtml(`${status.action}: ${patientName}, ${safeDate(item.appointment_date)} às ${time}`)}">${status.action}</button>
      </div>
    </article>`;
}

// Status da consulta (AGENDADA é o padrão e não recebe etiqueta extra).
function appointmentStatusTag(item) {
  if (item.status === 'CONFIRMADA') return ' <span class="status-tag">CONFIRMADA</span>';
  if (item.status === 'REALIZADA' && item.record_status !== 'FINALIZADO') {
    return ' <span class="status-tag draft">REALIZADA</span>';
  }
  return '';
}

/* ---------- prontuário ---------- */

async function openRecord(appointmentId) {
  try {
    const bundle = await api(`/api/doctor/appointments/${appointmentId}/record`);
    renderRecord(bundle);
    byId('doctorAgendaView').classList.add('hidden');
    byId('recordView').classList.remove('hidden');
    byId('recordTitle').focus();
    byId('recordView').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (error) { showToast(error.message, 'error'); }
}

function renderRecord(bundle) {
  doctorState.bundle = bundle;
  const appointment = bundle.appointment || {};
  const patient = appointment.patient || {};
  const doctor = appointment.doctor || {};
  const record = bundle.record;
  const editable = bundle.editable === true;

  byId('recordPatientName').textContent = displayValue(patient.name);
  byId('recordPatientEmail').textContent = displayValue(patient.email);
  byId('recordWhen').textContent = `${safeDate(appointment.appointment_date)} às ${displayValue(appointment.appointment_time)}`;
  byId('recordSpecialty').textContent = displayValue(doctor.specialty);
  byId('recordTimeBadge').textContent = displayValue(appointment.appointment_time);

  const statusKey = record && RECORD_STATUS[record.status] ? record.status : 'PENDENTE';
  const tag = byId('recordStatusTag');
  tag.className = `status-tag ${RECORD_STATUS[statusKey].css}`;
  tag.textContent = RECORD_STATUS[statusKey].label.toUpperCase();

  Object.entries(TEXT_FIELDS).forEach(([field, id]) => {
    const value = record ? record[field] : null;
    byId(id).value = value === null || value === undefined ? '' : String(value);
  });
  Object.entries(NUMBER_FIELDS).forEach(([field, id]) => {
    const value = record ? record[field] : null;
    byId(id).value = typeof value === 'number' && Number.isFinite(value) ? String(value) : '';
  });

  byId('recordFieldset').disabled = !editable;
  byId('recordActions').classList.toggle('hidden', !editable);
  byId('recordNote').textContent = recordNote(bundle);
  byId('recordNote').classList.toggle('locked', !editable);

  renderHistory(Array.isArray(bundle.history) ? bundle.history : []);
}

function recordNote(bundle) {
  const appointment = bundle.appointment || {};
  const record = bundle.record;
  if (bundle.editable === true) {
    if (record && record.status === 'RASCUNHO') {
      return `Rascunho salvo em ${formatTimestamp(record.updated_at)}. Finalize quando concluir o atendimento.`;
    }
    return 'Preencha os dados do atendimento. Queixa principal e diagnóstico são obrigatórios para finalizar.';
  }
  if (record && record.status === 'FINALIZADO') {
    return `Atendimento finalizado em ${formatTimestamp(record.finalized_at)}. O prontuário não pode mais ser alterado.`;
  }
  if (appointment.status === 'CANCELADA') {
    return 'Consulta cancelada. Não é possível registrar dados clínicos.';
  }
  if (appointment.appointment_date && appointment.appointment_date > todayIso()) {
    return 'A consulta ainda não ocorreu. O registro clínico fica disponível a partir da data da consulta.';
  }
  return 'Este prontuário está disponível somente para leitura.';
}

function renderHistory(history) {
  const list = byId('recordHistoryList');
  if (!history.length) {
    list.innerHTML = '<div class="empty-state">Nenhum atendimento finalizado anteriormente para este paciente.</div>';
    return;
  }
  list.innerHTML = history.map((item) => {
    const doctor = item.doctor || {};
    const date = new Date(`${item.appointment_date}T12:00:00`);
    const valid = !Number.isNaN(date.getTime());
    const day = valid ? String(date.getDate()).padStart(2, '0') : '—';
    const month = valid ? date.toLocaleDateString('pt-BR', { month: 'short' }).replace('.', '') : '';
    return `
      <article class="appointment-card history-card">
        <div class="appointment-main">
          <div class="date-badge"><strong>${escapeHtml(day)}</strong><span>${escapeHtml(month)}</span></div>
          <div class="appointment-info">
            <strong>${escapeHtml(displayValue(doctor.specialty))} — ${escapeHtml(displayValue(doctor.name))}</strong>
            <span>${escapeHtml(safeDate(item.appointment_date))} às ${escapeHtml(displayValue(item.appointment_time))} · finalizado em ${escapeHtml(formatTimestamp(item.finalized_at))}</span>
            <dl class="history-details">
              <div><dt>Queixa principal</dt><dd>${escapeHtml(displayValue(item.chief_complaint))}</dd></div>
              <div><dt>Diagnóstico</dt><dd>${escapeHtml(displayValue(item.diagnosis))}</dd></div>
              <div><dt>Prescrição / conduta</dt><dd>${escapeHtml(displayValue(item.prescription))}</dd></div>
            </dl>
          </div>
        </div>
      </article>`;
  }).join('');
}

function collectRecordPayload(finalize) {
  const payload = {};
  Object.entries(TEXT_FIELDS).forEach(([field, id]) => {
    const value = byId(id).value.trim();
    payload[field] = value === '' ? null : value;
  });
  Object.entries(NUMBER_FIELDS).forEach(([field, id]) => {
    const raw = byId(id).value.trim();
    const value = raw === '' ? null : Number(raw);
    payload[field] = value === null || Number.isFinite(value) ? value : null;
  });
  payload.finalize = finalize;
  return payload;
}

function validateRecordForm(finalize) {
  const form = byId('recordForm');
  if (finalize) {
    const required = [byId('recordChiefComplaint'), byId('recordDiagnosis')];
    const blank = required.find((field) => field.value.trim() === '');
    if (blank) {
      blank.value = '';
      blank.reportValidity();
      blank.focus();
      return false;
    }
    return form.reportValidity();
  }
  // Rascunho: campos clínicos opcionais, mas sinais vitais precisam ter formato/faixa válidos.
  const vitals = [byId('recordBloodPressure'), ...Object.values(NUMBER_FIELDS).map(byId)];
  const invalid = vitals.find((field) => !field.checkValidity());
  if (invalid) {
    invalid.reportValidity();
    invalid.focus();
    return false;
  }
  return true;
}

async function submitRecord(finalize) {
  const bundle = doctorState.bundle;
  if (!bundle || !bundle.appointment || !bundle.editable) return;
  if (!validateRecordForm(finalize)) return;
  if (finalize && !window.confirm('Finalizar o atendimento? Depois de finalizado, o prontuário não poderá mais ser editado.')) return;

  const appointmentId = Number(bundle.appointment.id);
  const buttons = [byId('recordSaveDraft'), byId('recordFinalize')];
  buttons.forEach((button) => { button.disabled = true; });
  try {
    const updated = await api(`/api/doctor/appointments/${appointmentId}/record`, {
      method: 'PUT',
      body: JSON.stringify(collectRecordPayload(finalize)),
    });
    renderRecord(updated);
    showToast(finalize ? 'Atendimento finalizado com sucesso.' : 'Rascunho salvo com sucesso.');
    await loadDoctorAgenda();
  } catch (error) {
    showToast(error.message, 'error');
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
  }
}

/* ---------- eventos (elementos existem: script com defer) ---------- */

byId('prevWeekButton').addEventListener('click', () => {
  if (!doctorState.weekStart) return;
  doctorState.weekStart = shiftWeek(doctorState.weekStart, -7);
  loadDoctorAgenda();
});

byId('nextWeekButton').addEventListener('click', () => {
  if (!doctorState.weekStart) return;
  doctorState.weekStart = shiftWeek(doctorState.weekStart, 7);
  loadDoctorAgenda();
});

byId('currentWeekButton').addEventListener('click', () => {
  doctorState.weekStart = null;
  loadDoctorAgenda();
});

byId('doctorRefreshButton').addEventListener('click', loadDoctorAgenda);

byId('doctorAgendaList').addEventListener('click', (event) => {
  const button = event.target.closest('[data-action="open-record"]');
  if (!button) return;
  const id = Number(button.dataset.id);
  if (Number.isInteger(id) && id > 0) openRecord(id);
});

byId('backToAgendaButton').addEventListener('click', () => {
  showAgendaView(true);
  loadDoctorAgenda();
});

byId('recordForm').addEventListener('submit', (event) => {
  event.preventDefault();
  const finalize = event.submitter ? event.submitter.id === 'recordFinalize' : true;
  submitRecord(finalize);
});
