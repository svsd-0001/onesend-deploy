// Node adapter. No npm dependencies. Worker stdout is the result channel.
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

console.log = console.error;
const module = await import(pathToFileURL(resolve(process.argv[2])).href);
const { prepare, request } = module.default ?? module;

function freeze(value) {
  return JSON.parse(JSON.stringify(value, (_, v) => {
    if (['function', 'undefined', 'symbol'].includes(typeof v) ||
        (typeof v === 'number' && (!Number.isFinite(v) || (Number.isInteger(v) && !Number.isSafeInteger(v))))) {
      throw new Error('Value is not JSON');
    }
    return v;
  }));
}

const rows = [];
for (const example of freeze(JSON.parse(readFileSync(0, 'utf8')))) {
  if (Object.hasOwn(example, 'resume')) {
    rows.push(freeze(await request(example.resume)));
  } else {
    const job = freeze(await prepare(example.intent, example.input));
    rows.push({ job, request: freeze(await request(structuredClone(job))) });
  }
}
process.stdout.write(JSON.stringify(rows));
