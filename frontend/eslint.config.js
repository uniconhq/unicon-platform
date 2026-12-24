import js from '@eslint/js';
import globals from 'globals';
import tseslint from 'typescript-eslint';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import prettier from 'eslint-config-prettier';

const mantineOnlyInUi = {
  name: '@mantine/core',
  message:
    'Import the wrapper from src/ui instead. Only src/ui, src/theme, src/app.tsx and src/test use @mantine/core directly.',
};

const markdownOnlyInUi = ['react-markdown', 'remark-gfm'].map((name) => ({
  name,
  message: 'Render Markdown with src/ui/Markdown instead.',
}));

/**
 * Every link has one of two looks: in the app (PageLink) and out of it
 * (OutLink); a thing that does something is a Button. So a page never draws a
 * link of its own.
 */
const linksOnlyInUi = {
  name: 'react-router',
  importNames: ['Link', 'NavLink'],
  message: 'Link with src/ui/PageLink, or a Button for an action.',
};
const noBareAnchor = {
  selector: 'JSXOpeningElement[name.name="a"]',
  message: 'Link with src/ui/PageLink or src/ui/OutLink, or a Button with href.',
};

/** `escape` is the way up from the file to src/features. */
const crossFeature = (escape, ...patterns) => ({
  patterns: [
    {
      group: [`${escape}*`, `${escape}*/**`, '@/features/*', '@/features/*/**'],
      message:
        'A feature may not import from another feature. Move the shared piece into ui/, lib/, api/ or theme/.',
    },
    ...patterns,
  ],
  paths: [mantineOnlyInUi, ...markdownOnlyInUi, linksOnlyInUi],
});

/** The organiser's folders: each may import only from those after it. */
const ORGANISE = [
  'contest',
  'task',
  'org',
  'gradings',
  'threads',
  'people',
  'contestants',
  'invites',
  'workflow',
  'formula',
  'flow',
  'shared',
];
/** The folders inside one of them, in the same way. */
const WITHIN = {
  contest: ['settings', 'tasks', 'leaderboards'],
  task: ['editor', 'cards', 'scoring', 'statement', 'entry', 'files'],
  workflow: ['editor', 'version', 'panels', 'graph', 'draft'],
};

/** No import from the folders of `list` that come before `folder`, `up` from the file. */
const notBefore = (list, folder, up, where) => {
  const earlier = list.slice(0, list.indexOf(folder));
  return earlier.length === 0
    ? []
    : [
        {
          group: earlier.map((each) => `${up}${each}/**`),
          message: `${where}/${folder} may import only from the folders after it in eslint.config.js.`,
        },
      ];
};
const ordered = (files, escape, groups) => ({
  files: [`src/features/organise/${files}.{ts,tsx}`],
  rules: { 'no-restricted-imports': ['error', crossFeature(escape, ...groups)] },
});
const organiseOrder = ORGANISE.flatMap((folder) => [
  ordered(`${folder}/*`, '../../', notBefore(ORGANISE, folder, '../', 'organise')),
  ordered(
    `${folder}/*/*`,
    '../../../',
    notBefore(ORGANISE, folder, '../../', 'organise'),
  ),
  ...(WITHIN[folder] ?? []).map((inner) =>
    ordered(`${folder}/${inner}/*`, '../../../', [
      ...notBefore(ORGANISE, folder, '../../', 'organise'),
      ...notBefore(WITHIN[folder], inner, '../', `organise/${folder}`),
    ]),
  ),
]);

export default tseslint.config(
  {
    ignores: [
      'dist',
      'coverage',
      'playwright-report',
      'test-results',
      'src/api/schema.d.ts',
    ],
  },

  js.configs.recommended,
  tseslint.configs.recommendedTypeChecked,
  prettier,

  {
    languageOptions: {
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
    },
    rules: {
      eqeqeq: 'error',
      '@typescript-eslint/no-deprecated': 'error',
      '@typescript-eslint/no-unnecessary-condition': 'error',
      '@typescript-eslint/switch-exhaustiveness-check': 'error',
      // The one way to give a library's interface a type of ours.
      '@typescript-eslint/no-empty-object-type': [
        'error',
        { allowInterfaces: 'with-single-extends' },
      ],
    },
  },

  {
    files: ['src/**/*.{ts,tsx}'],
    rules: {
      complexity: ['error', 15],
      '@typescript-eslint/no-non-null-assertion': 'error',
    },
  },

  {
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: { globals: globals.browser },
    plugins: { 'react-hooks': reactHooks, 'react-refresh': reactRefresh },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
      '@typescript-eslint/consistent-type-imports': [
        'error',
        { fixStyle: 'inline-type-imports' },
      ],
    },
  },

  {
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['src/ui/**', 'src/theme/**', 'src/app.tsx', 'src/test/**'],
    rules: {
      'no-restricted-imports': [
        'error',
        { paths: [mantineOnlyInUi, ...markdownOnlyInUi, linksOnlyInUi] },
      ],
      'no-restricted-syntax': ['error', noBareAnchor],
    },
  },

  {
    files: ['src/features/*/*.{ts,tsx}'],
    rules: { 'no-restricted-imports': ['error', crossFeature('../')] },
  },
  {
    files: ['src/features/*/*/*.{ts,tsx}'],
    rules: { 'no-restricted-imports': ['error', crossFeature('../../')] },
  },
  {
    files: ['src/features/*/*/*/*.{ts,tsx}'],
    rules: { 'no-restricted-imports': ['error', crossFeature('../../../')] },
  },
  ...organiseOrder,

  {
    files: ['src/router.tsx'],
    rules: { 'react-refresh/only-export-components': 'off' },
  },

  {
    files: ['scripts/**/*.ts', 'e2e/**/*.ts', '*.config.ts', 'vitest.setup.ts'],
    languageOptions: { globals: globals.node },
  },

  { files: ['**/*.js'], extends: [tseslint.configs.disableTypeChecked] },
);
