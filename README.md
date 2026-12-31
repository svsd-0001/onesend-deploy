# OneSend Deploy

**Both commits pass. The retry writes twice.**

OneSend starts a job on one Git commit and rebuilds its retry on another. It runs both directions and checks the writes at a simulated receiver.

[Run the example](#replay-two-commits) · [GitHub Actions](#github-actions) · [Adapter contract](docs/contract.md) · [CI evidence](https://github.com/svsd-0001/onesend-deploy/actions/runs/52864999386) · [Русский](README.ru.md)

[![Lost reply with a new key prefix. Both single versions write once. Deploy and rollback write twice despite status 200.](docs/rollout.svg)](examples/key_change.py)

The first version uses `receipt/42`. The next one uses `shop/receipt/42`. The first request commits, its reply gets lost, and the new worker retries it under a different key. Two writes. One intent.

## Replay two commits

Linux, Python 3.11+ and Git. No service or API key. Use a full clone.

```bash
git clone https://github.com/svsd-0001/onesend-deploy.git
cd onesend-deploy
base=b48338f66ec8cfc0fbe1f676036f8465e586881d

python3 -m onesend_deploy --base "$base" --head HEAD \
  --scope examples --adapter receipt.py --out reports/pass
```

Open `reports/pass/report.html`. The key format changed. Both versions read the original envelope on retry. All eight checks pass.

Now use a worker that rebuilds its key. This command **should exit 1**.

```bash
python3 -m onesend_deploy --base "$base" --head HEAD \
  --scope examples --adapter key_change.py --out reports/drift
```

| Adapter | Base → Base | Head → Head | Deploy | Rollback |
| --- | --- | --- | --- | --- |
| [Saved request](examples/receipt.py) | 1 | 1 | 1 | 1 |
| [New key prefix](examples/key_change.py) | 1 | 1 | **2** | **2** |
| [New subject](examples/copy_change.py) | 1 | 1 | **409** | **409** |

Counts refer to the first intent after a lost reply. A 409 means the same key reached the receiver with a different body. The second write was rejected.

## GitHub Actions

Commit an adapter to the base branch **before** enabling the check. It must exist at the same path in both commits. Use trusted code and synthetic inputs on an ephemeral runner. The adapter runs as code with access to the runner.

```yaml
name: Retry compatibility
on: pull_request
permissions:
  contents: read
jobs:
  replay:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
        with:
          python-version: '3.12'
      - uses: svsd-0001/onesend-deploy@15c649ff31c8fee253631a3a794c97ba8522c1c9
        id: retry
        with:
          adapter: tests/receipt.py
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        if: ${{ !cancelled() && steps.retry.outputs.report-dir != '' }}
        with:
          name: retry-report
          path: ${{ steps.retry.outputs.report-dir }}
          retention-days: 7
```

The [consumer workflow](.github/workflows/consumer.yml) runs the pinned action and verifies both SHAs against the PR event. The action reads the PR base and head SHAs. On a branch push it reads the previous and current tip. For manual runs pass `base` and `head` explicitly. A missing commit or identical pair is an error.

## Connect your request builder

```python
# tests/receipt.py
from app.mail import enqueue_receipt, build_request


def prepare(intent, payload):
    return enqueue_receipt(intent, payload)  # return the durable job as JSON


def request(job):
    key, body = build_request(job)  # dry run, no send
    return {"key": key, "body": body}
```

Use the same code that builds your real request. Keep I/O out of both functions. The base worker prepares the job. The next worker receives only its JSON and builds the retry. An independent job with the same input must also get its own receipt.

[Node adapter](examples/receipt.mjs) · [Example inputs](examples/payloads.json) · [Inputs, outputs and limits](docs/contract.md)

| Exit | Meaning |
| ---: | --- |
| 0 | All tested paths kept a stable key and body, with one write per intent. |
| 1 | The replay completed and found a contract violation. |
| 2 | The comparison could not run. No passing verdict. |

Each report includes the two full commit IDs. No raw keys or request bodies. The receiver models a single deduplication window. Delivery, real provider responses and concurrent retries are outside the check.

[OneSend Check](https://github.com/svsd-0001/onesend-check) tests a single retry handler across delivery sequences. OneSend Deploy checks a change between releases.
