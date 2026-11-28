const dayDate = new Intl.DateTimeFormat('de-DE', {
  weekday: 'short',
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
});
const dateTime = new Intl.DateTimeFormat('de-DE', {
  weekday: 'short',
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
});

function normalizeWeekday(text: string) {
  return text.replace('.', '');
}

export function parseIsoDay(value: string) {
  return new Date(`${value}T12:00:00`);
}

export function formatIsoDay(value: string) {
  return normalizeWeekday(dayDate.format(parseIsoDay(value)));
}

export function formatDateTimeWithWeekday(value: string) {
  return normalizeWeekday(dateTime.format(new Date(value)));
}
