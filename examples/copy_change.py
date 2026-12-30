"""Counterexample. A retry renders the current template again."""


def prepare(intent, payload):
    return {"id": intent, "payload": payload}


def request(job):
    body = {**job["payload"], "subject": "Order confirmed"}
    return {"key": "receipt/" + job["id"], "body": body}
