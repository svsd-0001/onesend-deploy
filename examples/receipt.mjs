// The queue stores the request before the first send.
export function prepare(intent, payload) {
  const body = { subject: 'Order received', ...payload };
  return { envelope: { key: `shop/receipt/${intent}`, body } };
}

export function request(job) {
  return job.envelope;
}
