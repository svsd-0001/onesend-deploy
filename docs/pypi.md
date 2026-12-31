# OneSend Deploy

**Both commits pass. The retry writes twice.**

A worker saves a job and sends a request. The receiver writes once. The reply never arrives.
A new worker reads the job and retries under a different key. Two writes. One intent.

OneSend replays that handoff across two Git commits. It checks deploy, rollback and both single-version controls at a simulated receiver.

## Replay two commits

Linux, Git and Python 3.11+. For JavaScript adapters, add Node 22+.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install onesend-deploy==1.0.0
git clone https://github.com/svsd-0001/onesend-deploy.git
cd onesend-deploy
base=b48338f66ec8cfc0fbe1f676036f8465e586881d
head=15c649ff31c8fee253631a3a794c97ba8522c1c9

onesend-deploy --base "$base" --head "$head" --scope examples \
  --adapter receipt.py --out reports/pass
```

Open `reports/pass/report.html`. The worker reuses the saved request. All eight checks pass.

Replace `receipt.py` with `key_change.py` and use a fresh output directory. Both commits still pass alone. After a lost reply, deploy and rollback each produce two writes. Exit code 1.

| Exit | Result |
| ---: | --- |
| 0 | All replays kept one write per intent and a stable key and body. |
| 1 | At least one replay broke the contract. |
| 2 | The comparison could not run. |

## Check your code

Commit the same adapter path in both revisions. Export `prepare(intent, payload)` to return the durable job and `request(job)` to rebuild its key and body. Keep both functions free of side effects.

Use trusted commits, synthetic inputs and a runner without secrets. Adapters run local code. The receiver models one deduplication window. It cannot verify delivery or concurrent retries at a real provider.

[Adapter contract](https://github.com/svsd-0001/onesend-deploy/blob/15c649ff31c8fee253631a3a794c97ba8522c1c9/docs/contract.md) · [Python](https://github.com/svsd-0001/onesend-deploy/blob/15c649ff31c8fee253631a3a794c97ba8522c1c9/examples/receipt.py) · [Node](https://github.com/svsd-0001/onesend-deploy/blob/15c649ff31c8fee253631a3a794c97ba8522c1c9/examples/receipt.mjs) · [GitHub Actions](https://github.com/svsd-0001/onesend-deploy#github-actions) · [Русский](https://github.com/svsd-0001/onesend-deploy/blob/15c649ff31c8fee253631a3a794c97ba8522c1c9/README.ru.md)
