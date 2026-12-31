# Replay contract

## Two commits, four paths, eight checks per input

| Path | Job prepared on | Retry built on |
| --- | --- | --- |
| base/base | Old | Old |
| head/head | New | New |
| base/head | Old | New |
| head/base | New | Old |

OneSend resolves both revisions before starting any adapters. Git supplies tracked blob bytes. Working tree changes, smudge filters, export substitutions and replacement refs do not supply test code.

1. Prepare A and serialize its durable job to JSON. Call the first request builder on a copy.
2. Start a fresh target process. Prepare independent B with the same synthetic payload. Build B's request before retrying A. This catches local counters that restart at one.
3. Build the retry from A's saved job. Never call the new release's `prepare` to recreate A.
4. Replay A, B and late A against a new in-memory receiver for each fault. In the **before** case A's first request never reaches the receiver. In the **after** case A commits and loses its reply. The receiver sees B in both cases.
5. Count writes by intent and check receipt ownership. Even before a write, changing the key or body violates the strict retry contract.

The receiver replays a receipt for the same key and JSON body, accepts a distinct key, and returns a simulated 409 for a changed body under a used key. This is a reduced model inspired by [Resend idempotency](https://resend.com/docs/dashboard/emails/idempotency-keys) and [error codes](https://resend.com/docs/api-reference/errors). It assumes one endpoint, account and active deduplication window. Object field order is ignored. Array order and JSON types matter. Keys are nonblank strings of at most 256 characters.

## Adapter

`prepare(intent, payload)` returns a JSON object representing the durable job. `request(job)` returns exactly `{"key": "…", "body": {...}}`. Both functions must be deterministic and side-effect free. Include every meaningful request field in the body. Keep timestamps and generated IDs stable across a retry by preserving them with the job. Use strings for large identifiers.

Python files expose two synchronous functions. JavaScript files export them by name or as a default object. Async functions are supported in Node. Keep each adapter and all local imports inside the selected scope. The Python worker searches the adapter directory, scope root and its `src/` directory before installed packages. Use a clean environment with only shared dependencies. An installed or editable copy of your own app can mask an import missing in one revision.

Node resolves imports from the snapshot. Untracked `node_modules` in your checkout will be absent. Use self-contained modules or a committed bundle. OneSend does not run installation scripts for either commit.

Each process gets a fresh copy of the scoped tree. Cases are batched within a process. For independent process state per input, use one input per invocation. Both fault positions use the same request pair. No actual network failure is injected. Response handling, queue scheduling, overlapping attempts, provider expiration, message eligibility and delivery require separate tests.

## Action and CLI

| Action input | CLI | Default |
| --- | --- | --- |
| `base` | `--base` | PR base SHA or push before SHA. Required locally. |
| `head` | `--head` | PR head SHA or pushed SHA. Required locally. |
| `adapter` | `--adapter` | Required file relative to scope. |
| `scope` | `--scope` | Repository root. Use a subdirectory for a monorepo. |
| `payloads` | `--payloads` | One synthetic receipt. Supply a JSON array of 1–32 objects. |
| `timeout` | `--timeout` | 15 seconds per process, valid range 1–120. |

The CLI uses the current repository or `--repo DIR`. `--out DIR` writes to a new or empty directory. Each input file is local to the caller, outside the two snapshots. The Action expects a full checkout at the workspace root. PRs use the two tip commits, including when the checkout is a merge ref. A new branch with an all-zero previous tip needs an explicit base.

Action outputs are `verdict`, `base-sha`, `head-sha`, `total`, `failed` and `report-dir`. An incomplete check sets `verdict=error` without a report. A completed check writes `report.json`, `report.html` and `summary.md`. The GitHub summary contains at most twelve failed rows. JSON and HTML include every row.

## Reading the evidence

| Field or finding | Meaning |
| --- | --- |
| `accepted` / `control` | Receiver writes for A / B. Each must equal one. |
| `status` | Simulated response to the retry of A. A conflict on B can coexist with a 200 on A. |
| `key_changed` / `body_changed` | The retry differs from the original request. |
| `duplicate` / `lost` | The receiver wrote A twice / never wrote A. |
| `conflict` | A used key received a different body. |
| `collision` / `wrong_receipt` | Two intents share a key / an intent gets the other's receipt. |
| `missing_control` | B was never accepted. |

If only the forward path passes, check rollback before deploying. A bridge release can teach both workers to read saved requests before new jobs start using a different format. Existing jobs without a saved envelope need their own migration plan.

## Runtime boundaries

The default target is Linux with Git and Python 3.11+. Node 22+ is needed only for JS. Each scoped snapshot permits up to 10,000 files, 128 MiB of file contents and 8 MiB of path metadata. Symlinks and submodules inside scope are rejected. LFS pointer blobs remain pointers. Each worker exchange is limited to 4 MiB of UTF-8 JSON. Oversized, missing or invalid input yields an error.

**Run trusted adapters only.** Subprocesses use a small environment including `ONESEND_TEST=1`. No provider SDK, model, email or credentials are required by the tool. A subprocess is not a security sandbox. Imported code can access the host filesystem and network. Review both commits, use isolated ephemeral workers, read-only checkout permissions, no secrets and synthetic inputs. Avoid privileged pull request workflows. The reports omit raw requests and user logs. Review any files your own code creates separately.

## Check the checker

Run `python3 -B -m unittest discover -v`. The [workflow](../.github/workflows/ci.yml) also runs the local composite action on two Git revisions and checks the [counterexamples](../tests/proof.py) against the original [receipt examples](https://github.com/svsd-0001/onesend-deploy/tree/b48338f66ec8cfc0fbe1f676036f8465e586881d/examples). A negative example passes CI only if the CLI exits 1 and the individual findings, counts, directions and status codes match.
