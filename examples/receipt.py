"""Adapter for a queue that stores the original provider request."""


def prepare(intent, payload):
    return {"envelope": {"key": f"shop/receipt/{intent}", "body": payload}}


def request(job):
    return job["envelope"]
