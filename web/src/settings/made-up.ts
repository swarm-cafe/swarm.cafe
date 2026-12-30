// Data for the tests and stories. None of it is real.
import { line } from '../board/made-up'
import type { AccountShown, AccountsShown, ArchivedShown, BackupShown, ChannelsShown, ChecksShown, GeneralShown, LimitsShown, ModelsShown, RepositoriesShown, RepositorySet, SettingsFile, SettingsPage, SettingsShown, SignInShown, TeamShown } from '../data'

const offered = [{ name: 'claude', models: ['fable', 'opus', 'sonnet'], efforts: ['low', 'medium', 'high'] }]

export const account = (name: string, more: Partial<AccountShown> = {}): AccountShown =>
  ({ name, kind: 'provider', state: 'connected', since: null, until: null, employees: 0, app: null, signing_in: null, ...more })
export const signIn = (more: Partial<SignInShown> = {}): SignInShown =>
  ({ way: 'claude', step: 'prepares', link: null, code: null, takes_code: false, form: null, says: null, wrong: null, repository: null, ...more })
export const accounts: AccountsShown = {
  name: 'accounts', wrong: null, github_wrong: null, signing_in: null, repository: 'acme/shop',
  providers: [account('claude', { employees: 10 })],
  github: [account('github:acme', { kind: 'app', app: 'swarm-cafe-1a2b' })],
}
export const limits: LimitsShown = { name: 'limits', coders: 2, coder_minutes: 60, answer_minutes: 15, plan_minutes: 30, ci_minutes: 180, thread_messages: 50, check: 1, verify: 1, port: 4747 }
export const models: ModelsShown = { name: 'models', assistant: { provider: 'claude', model: 'sonnet medium' }, importer: { provider: 'claude', model: 'opus high' }, offered }
export const backup: BackupShown = { name: 'backup', address: null }
export const archived: ArchivedShown = {
  name: 'archived', projects: [
    { name: 'old-shop', since: '2025-12-12T10:30:00Z', state: 'archived', why: null },
    { name: 'wiki', since: '2026-01-04T10:30:00Z', state: 'comes_back', why: null },
    { name: 'trial', since: '2025-11-02T10:30:00Z', state: 'deleting', why: null },
  ],
}
export const general: GeneralShown = { name: 'general', approval: 'none', where: 'machine', protected: ['docs/design/**'], has_adopted: true, author_name: null, author_address: null, branch_prefix: 'swarm/', archives: false }

const employee = (name: string, role: string, difficulty: string) => ({ name, role, difficulty, provider: null, model: null, personality: '' })
export const team: TeamShown = {
  name: 'team',
  employees: [
    employee('product manager', 'product_manager', 'high'), employee('dev lead', 'dev_lead', 'high'), employee('coder', 'coder', 'medium'),
    { ...employee('QA lead', 'qa_lead', 'high'), difficulty: null, provider: 'claude', model: 'opus high', personality: 'Dry, and to the point.' }, employee('CI agent', 'ci_agent', 'medium'),
  ],
  roles: [
    { role: 'product_manager', called: 'product manager', does: 'Talks to you and writes the epics' }, { role: 'dev_lead', called: 'dev lead', does: 'Plans the tasks and reviews the code' },
    { role: 'coder', called: 'coder', does: 'Builds the tasks' }, { role: 'qa_lead', called: 'QA lead', does: 'Tries what was built' }, { role: 'ci_agent', called: 'CI agent', does: 'Gets epics merged' },
  ],
  default_provider: 'claude',
  providers: [{ provider: 'claude', difficulties: [{ name: 'high', model: 'fable high' }, { name: 'medium', model: 'opus high' }, { name: 'low', model: 'sonnet medium' }] }],
  transitions: 'sonnet low', offered,
}
export const channels: ChannelsShown = {
  name: 'channels', employees: team.employees.map(({ name }) => name),
  channels: [{ name: 'product', members: ['product manager'] }, { name: 'dev', members: ['dev lead', 'coder', 'QA lead', 'CI agent'] }],
}
export const repository = (name: string, more: Partial<RepositorySet> = {}): RepositorySet =>
  ({ name, address: `git@example.com:you/${name}`, branch: 'main', merge: 'rebase', needs: null, adopted: true, waits: false, adopting: null, ...more })
export const repositories: RepositoriesShown = {
  name: 'repositories', adds: false,
  repositories: [repository('shop', { needs: ['api'] }), repository('api', { adopted: false }), repository('mails', { adopted: false, needs: [], adopting: line(71, 'epic', 'Adopt mails', 'in_progress') })],
}
export const checks: ChecksShown = {
  name: 'checks', adopted: [],
  requirements: { name: 'requirements', text: 'The tests need a free port 5432.\n', seen: 'r1', wrong: null, later: false },
  scripts: [
    { name: 'check', text: 'cd shop\nnpm run lint\nnpm test\n', seen: 'c1', wrong: null, later: false },
    { name: 'verify', text: 'cd shop\nnpm run test:all\n', seen: 'v1', wrong: null, later: true },
  ],
  check_minutes: 10, verify_minutes: 30, base: 'node:24-trixie', setup: ['apt-get install -y just'], caches: [{ variable: 'npm_config_cache', folder: 'npm' }],
}

const TITLES: Record<SettingsShown['name'], string> = {
  accounts: 'Accounts', limits: 'Limits', models: 'Models', backup: 'Backup', archived: 'Archived projects', general: 'General', team: 'Team', channels: 'Channels', repositories: 'Repositories', checks: 'Checks',
}
const OF_ALL = ['accounts', 'limits', 'models', 'backup', 'archived']

/** A page with this on it. */
export function settings(shown: SettingsShown, file: Partial<SettingsFile> = {}, more: Partial<SettingsPage> = {}): SettingsPage {
  const project = OF_ALL.includes(shown.name) ? null : 'shop'
  const which = project === null ? 'shared' : shown.name === 'checks' ? 'gates' : 'project'
  const path = { shared: 'shared.yaml', project: 'shop/project.yaml', gates: 'shop/gates/gates.yaml' }[which]
  return {
    page: 'settings', project, title: TITLES[shown.name], fixed: null, shown,
    file: shown.name === 'archived' || shown.name === 'accounts' ? null : { file: which, path: `/home/you/.swarm-cafe/default/settings/${path}`, seen: 'one', wrong: [], later: [], ...file }, ...more,
  }
}
