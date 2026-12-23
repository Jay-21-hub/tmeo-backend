const formatter = new Intl.DateTimeFormat('en-PH', {
  timeZone: 'Asia/Manila', year: 'numeric', month: 'short', day: 'numeric',
  hour: '2-digit', minute: '2-digit',
})

export const manilaTime = value => value ? formatter.format(new Date(value)) : '—'
