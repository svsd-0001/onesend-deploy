"""Adapter for a queue that stores the original provider request."""


def prepare(intent, payload):
    message = {"subject": "Order received", **payload}
    return {"envelope": {"key": f"shop/receipt/{intent}", "body": message}}


def request(job):
    return job["envelope"]
