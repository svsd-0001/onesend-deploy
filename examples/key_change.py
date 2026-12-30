"""Counterexample. A retry rebuilds the key from the current convention."""


def prepare(intent, payload):
    return {"id": intent, "payload": payload}


def request(job):
    return {"key": "shop/receipt/" + job["id"], "body": job["payload"]}
