// Link the same imports the display uses, without evaluating the app or settings.
import { readFileSync } from 'node:fs';
import { SourceTextModule, SyntheticModule } from 'node:vm';

const entry = new URL('../static/js/main.js', import.meta.url);
const settings = new URL('config.js', entry).href;
const modules = new Map();

function load(url) {
  const identifier = url.href;
  if (!modules.has(identifier)) {
    const source = readFileSync(identifier === settings ? 0 : url, 'utf8');
    if (url.pathname.endsWith('.json')) {
      JSON.parse(source);
      modules.set(
        identifier,
        new SyntheticModule(['default'], () => {}, { identifier })
      );
    } else {
      modules.set(identifier, new SourceTextModule(source, { identifier }));
    }
  }
  return modules.get(identifier);
}

await load(entry).link((name, parent) =>
  load(new URL(name, parent.identifier))
);
if (!modules.has(settings)) throw new Error('Display did not load config.js');
