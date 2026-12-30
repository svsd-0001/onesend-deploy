// The queue stores the request before the first send.
export function prepare(intent, payload) {
  return { envelope: { key: `shop/receipt/${intent}`, body: payload } };
}

export function request(job) {
  return job.envelope;
}
