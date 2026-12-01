import { mkdir, readFile, readdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';
import { build, transform } from 'esbuild';
import postcss from 'postcss';
import tailwind from 'tailwindcss';

const root = fileURLToPath(new URL('.', import.meta.url));
const output = join(root, '../web/batches');
const outputAssets = join(output, 'assets');
const notice = '/*! Third-party notices: /batches/THIRD-PARTY.txt */';

// Sonner ships its stylesheet separately and also injects it at runtime. Use
// only the stylesheet so the page can load with the Python server's strict CSP.
const staticSonnerStyles = {
  name: 'static-sonner-styles',
  setup(builder) {
    builder.onLoad({ filter: /[\\/]sonner[\\/]dist[\\/]index\.mjs$/ }, async ({ path }) => {
      const code = await readFile(path, 'utf8');
      const injection = /^__insertCSS\(.*\);$/m;
      if (!injection.test(code)) throw new Error('Sonner style injection changed. Review its CSP compatibility.');
      return { contents: code.replace(injection, ''), loader: 'js' };
    });
  },
};

const js = await build({
  absWorkingDir: root,
  entryPoints: ['src/main.tsx'],
  outfile: join(outputAssets, 'workspace.js'),
  bundle: true,
  platform: 'browser',
  target: ['es2022'],
  // Escape multiline library strings so generated lines have no trailing spaces.
  supported: { 'template-literal': false },
  minify: true,
  write: false,
  metafile: true,
  legalComments: 'none',
  banner: { js: notice },
  define: { 'process.env.NODE_ENV': '"production"' },
  plugins: [staticSonnerStyles],
});

const stylePath = join(root, 'src/styles.css');
const style = await readFile(stylePath, 'utf8');
const sonnerCss = await readFile(join(root, 'node_modules/sonner/dist/styles.css'), 'utf8');
const compiled = await postcss([tailwind({ content: [join(root, 'src/**/*.{ts,tsx}')] })]).process(style, { from: stylePath });
const css = await transform(`${sonnerCss}\n${compiled.css}`, { loader: 'css', minify: true, legalComments: 'none' });

const libraries = new Map();
const bundledInputs = Object.values(js.metafile.outputs).flatMap(file =>
  Object.keys(file.inputs).filter(input => file.inputs[input].bytesInOutput > 0));
for (const input of [...bundledInputs, 'node_modules/tailwindcss/LICENSE']) {
  const sections = input.split('node_modules/');
  if (sections.length === 1) continue;
  const parts = sections.at(-1).split('/');
  const name = parts.slice(0, parts[0].startsWith('@') ? 2 : 1).join('/');
  const dir = join(root, ...sections.slice(0, -1).join('node_modules/').split('/'), 'node_modules', name);
  libraries.set(dir, name);
}

const licenses = ['Third-party notices for the Reference Review Studio batch workspace.'];
for (const [dir, name] of [...libraries].sort((a, b) => a[1].localeCompare(b[1], 'en'))) {
  const { version, license } = JSON.parse(await readFile(join(dir, 'package.json'), 'utf8'));
  const files = (await readdir(dir)).filter(file => /^(licen[cs]e|copying|notice)([.-]|$)/i.test(file)).sort();
  const texts = await Promise.all(files.map(file => readFile(join(dir, file), 'utf8')));
  if (!texts.length) {
    const source = name.startsWith('embla-carousel') ? 'embla-carousel' : name;
    const text = await readFile(join(root, 'licenses', `${source}.txt`), 'utf8').catch(() => null);
    if (text) texts.push(text);
  }
  if (!texts.length) throw new Error(`No packaged license found for ${name}@${version}`);
  licenses.push(`${name}@${version}${license ? ` (${license})` : ''}\n\n${texts.map(text => text.trim()).join('\n\n')}`);
}
for (const [name, file] of [['Magic UI Border Beam', 'magic-ui.txt'], ['shadcn/ui Button', 'shadcn.txt']]) {
  licenses.push(`${name} (MIT)\n\n${(await readFile(join(root, 'licenses', file), 'utf8')).trim()}`);
}

await mkdir(outputAssets, { recursive: true });
const jsBytes = js.outputFiles[0].contents;
const cssText = `${notice}\n${css.code}`;
await Promise.all([
  writeFile(join(outputAssets, 'workspace.js'), jsBytes),
  writeFile(join(outputAssets, 'workspace.css'), cssText),
  writeFile(join(output, 'THIRD-PARTY.txt'), `${licenses.join('\n\n' + '='.repeat(76) + '\n\n')}\n`),
]);
for (const [name, contents] of [['workspace.js', jsBytes], ['workspace.css', cssText]]) {
  const bytes = Buffer.byteLength(contents);
  console.log(`${name} ${(bytes / 1024).toFixed(1)} KiB (${(gzipSync(contents).length / 1024).toFixed(1)} KiB gzip)`);
}
