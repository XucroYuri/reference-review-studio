import { mkdir, readFile, readdir, unlink, writeFile } from 'node:fs/promises';
import { basename, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';
import { build, transform } from 'esbuild';
import postcss from 'postcss';
import tailwind from 'tailwindcss';

const root = fileURLToPath(new URL('.', import.meta.url));
const output = join(root, '../web/batches');
const outputAssets = join(output, 'assets');
const notice = '/*! Third-party notices: /batches/THIRD-PARTY.txt */';

const js = await build({
  absWorkingDir: root,
  entryPoints: { workspace: 'src/main.tsx', 'workspace-chart': 'src/BatchChart.tsx',
    'workspace-help': 'src/positionHelp.ts', 'workspace-notice': 'src/OffscreenNotice.tsx' },
  outdir: outputAssets,
  chunkNames: 'workspace-shared-[hash]',
  bundle: true,
  splitting: true,
  format: 'esm',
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
  plugins: [{
    name: 'sonner-csp',
    setup(builder) {
      builder.onLoad({ filter: /[\\/]sonner[\\/]dist[\\/]index\.mjs$/ }, async ({ path }) => {
        const original = await readFile(path, 'utf8');
        const contents = original.replace(/^__insertCSS\(.*\);$/m, '');
        if (original === contents) throw new Error('Review Sonner inline stylesheet for CSP compatibility.');
        return { contents, loader: 'js' }; // The workspace styles its single unstyled toast.
      });
    },
  }],
});

const stylePath = join(root, 'src/styles.css');
const style = await readFile(stylePath, 'utf8');
const utilities = await postcss([tailwind({
  content: { files: [join(root, 'src/**/*.tsx')], extract: {
    tsx: line => [...line.matchAll(/\bclassName="([^"]+)"/g)].flatMap(match => match[1].split(/\s+/)),
  } },
  theme: { screens: { wide: '801px' } },
  corePlugins: ['accessibility', 'display', 'gridTemplateColumns', 'alignItems', 'gap', 'textOverflow'],
})]).process(style, { from: stylePath });
const css = await transform(utilities.css, { loader: 'css', minify: true, legalComments: 'none' });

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
  licenses.push(`${name}@${version}${license ? ` (${license})` : ''}\n\n${texts.map(text => text.trim().replace(/\r\n/g, '\n')).join('\n\n')}`);
}
for (const [name, file] of [['shadcn/ui Button', 'shadcn.txt'], ['Magic UI Border Beam', 'magic-ui.txt']]) {
  const text = await readFile(join(root, 'licenses', file), 'utf8');
  licenses.push(`${name} (MIT)\n\n${text.trim()}`);
}

await mkdir(outputAssets, { recursive: true });
const assets = [...js.outputFiles.map(file => [basename(file.path), file.contents]), ['workspace.css', `${notice}\n${css.code}`]];
await Promise.all([
  ...assets.map(([name, contents]) => writeFile(join(outputAssets, name), contents)),
  writeFile(join(output, 'THIRD-PARTY.txt'), `${licenses.join('\n\n' + '='.repeat(76) + '\n\n')}\n`),
]);
const current = new Set(assets.map(([name]) => name));
for (const entry of await readdir(outputAssets, { withFileTypes: true })) {
  if (entry.isFile() && /^workspace-shared(?:-[A-Z0-9]{8})?\.js$/.test(entry.name) && !current.has(entry.name)) {
    await unlink(join(outputAssets, entry.name));
  }
}
for (const [name, contents] of assets) {
  const bytes = Buffer.byteLength(contents);
  console.log(`${name} ${(bytes / 1024).toFixed(1)} KiB (${(gzipSync(contents).length / 1024).toFixed(1)} KiB gzip)`);
}
