// Made from swarm_cafe.website.data with `python -m checks.data_types`. Change that, not this file.

export interface AccountGiven {
  name: string
}

export interface AccountShown {
  name: string
  kind: "provider" | "app" | "account"
  state: "none" | "connected" | "refused" | "used_up"
  since: string | null
  until: string | null
  employees: number
  app: string | null
  signing_in: SignInShown | null
}

export interface AccountsShown {
  name: "accounts"
  wrong: string | null
  providers: AccountShown[]
  github: AccountShown[]
  github_wrong: string | null
  signing_in: SignInShown | null
  repository: string | null
}

export interface ActivityPage {
  page: "activity"
  items: Item[]
  more: boolean
  opened: string | null
  message: number | null
  thread: ThreadOpened | null
  ticket: TicketOpened | null
}

export interface AddGiven {
  repositories: RepositoryGiven[]
  name: string | null
}

export interface AddPage {
  page: "add"
}

export interface AddRepositoryGiven {
  project: string
  repositories: RepositoryGiven[]
}

export interface Added {
  project: string
}

export interface AdoptGiven {
  project: string
  repository: string
}

export interface AnswerGiven {
  project: string
  text: string
}

export interface ArchivedProject {
  name: string
  since: string
  state: "archived" | "comes_back" | "deleting"
  why: string | null
}

export interface ArchivedShown {
  name: "archived"
  projects: ArchivedProject[]
}

export interface BackupGiven {
  address: string | null
}

export interface BackupShown {
  name: "backup"
  address: string | null
}

export interface BoardPage {
  page: "board"
  project: string
  level: "epics" | "stories" | "tasks"
  columns: Column[]
  empty: StateName[]
  ticket: TicketShown | null
}

export interface BranchesFound {
  branches: string[]
  usual: string | null
}

export interface BranchesGiven {
  address: string
}

export interface CacheSet {
  variable: string
  folder: string
}

export interface Card {
  id: number
  title: string
  state: StateName
  who: string[]
  waits_for: string | null
  waits_for_you: boolean
  done: number
  children: number
  comments: number
}

export interface ChannelInSidebar {
  name: string
  unread: number
}

export interface ChannelPage {
  page: "channel"
  project: string | null
  channel: string
  threads: ThreadLine[]
  more: boolean
  unread_to: number | null
  thread: ThreadShown | null
  can_write: boolean
  note: string | null
}

export interface ChannelSet {
  name: string
  members: string[]
}

export interface ChannelsShown {
  name: "channels"
  channels: ChannelSet[]
  employees: string[]
}

export interface ChecksShown {
  name: "checks"
  requirements: ScriptShown
  scripts: ScriptShown[]
  adopted: string[]
  check_minutes: number | null
  verify_minutes: number | null
  base: string | null
  setup: string[]
  caches: CacheSet[]
}

export interface Column {
  state: StateName
  cards: Card[]
  more: number
}

export interface DeleteGiven {
  project: string
  typed: string
}

export interface DifficultiesSet {
  provider: string
  difficulties: DifficultySet[]
}

export interface DifficultySet {
  name: string
  model: string
}

export interface EmployeeInSidebar {
  name: string
  tag: string
  working: boolean
}

export interface EmployeePage {
  page: "employee"
  project: string
  name: string
  role: string
  does: string | null
  model: string | null
  effort: string | null
  channels: string[]
  now: RunShown[]
  before: RunShown[]
  note: string | null
}

export interface EmployeeSet {
  name: string
  role: string
  difficulty: string | null
  provider: string | null
  model: string | null
  personality: string
}

export interface FailedLast {
  kind: "check" | "ci" | "merge"
  at: string
  output: string
  all_output: number | null
  run: string | null
}

export interface FindingShown {
  what: string
  place: string
  fix: string
  how: string | null
  is_open: boolean
}

export interface GeneralShown {
  name: "general"
  approval: string | null
  where: string | null
  protected: string[]
  has_adopted: boolean
  author_name: string | null
  author_address: string | null
  branch_prefix: string | null
  archives: boolean
}

export interface Happened {
  at: string
  who: string | null
  text: string
  run: string | null
  note: string | null
  all_note: number | null
}

export interface Hit {
  project: string | null
  kind: "message" | "ticket"
  at: string
  title: string
  who: string | null
  text: string
  opens: string
}

export interface Hits {
  found: Hit[]
  left_out: string[]
}

export interface ImportPage {
  page: "import"
  project: string
  steps: ImportStep[]
  question: MessageShown | null
  failed: string | null
  run: string | null
  since: string | null
}

export interface ImportStep {
  what: string
  detail: string | null
  state: "done" | "now" | "later" | "failed"
}

export interface Item {
  id: string
  project: string | null
  kind: "message" | "ticket" | "merged" | "import" | "account"
  at: string
  title: string
  who: string | null
  text: string
  new: boolean
  waits_for: string | null
  waits_for_you: boolean
  opens: string
}

export type LeadsTo = "import" | "settings"

export type LevelName = "epic" | "story" | "task"

export interface LimitsShown {
  name: "limits"
  coders: number | null
  coder_minutes: number | null
  answer_minutes: number | null
  plan_minutes: number | null
  ci_minutes: number | null
  thread_messages: number | null
  check: number | null
  verify: number | null
  port: number | null
}

export interface MessageShown {
  id: number
  author: string
  you: boolean
  at: string
  text: string
  reactions: ReactionShown[]
  replaces: number | null
  replaced_by: number | null
  run: string | null
  tags_you: boolean
  waits: boolean
}

export interface Missing {
  page: "missing"
  why: string | null
  leads_to: LeadsTo | null
}

export interface ModelSet {
  provider: string | null
  model: string | null
}

export interface ModelsShown {
  name: "models"
  assistant: ModelSet
  importer: ModelSet
  offered: ProviderOffered[]
}

export type Page = ChannelPage | BoardPage | ActivityPage | RunPage | EmployeePage | WorkflowPage | AddPage | ImportPage | SettingsPage | Missing

export interface PlaceGiven {
  channel: string | null
  thread: number | null
  ticket: number | null
}

export interface PostGiven {
  project: string | null
  place: PlaceGiven
  text: string
  id: string
  replaces: number | null
}

export interface ProjectGiven {
  project: string
}

export interface ProjectInMenu {
  name: string
  employees: number
  new: number
  note: string | null
}

export interface ProviderOffered {
  name: string
  models: string[]
  efforts: string[]
}

export interface ReactGiven {
  project: string | null
  message: number
  emoji: string
  id: string
}

export interface ReactionShown {
  emoji: string
  who: string[]
  you: boolean
}

export interface RepositoriesShown {
  name: "repositories"
  repositories: RepositorySet[]
  adds: boolean
}

export interface RepositoryGiven {
  address: string
  branch: string
}

export interface RepositorySet {
  name: string
  address: string
  branch: string
  merge: string
  needs: string[] | null
  adopted: boolean
  waits: boolean
  adopting: TicketLine | null
}

export interface ReviewShown {
  id: number
  who: string
  at: string
  approved: boolean
  from_ci: boolean
  text: string | null
  findings: FindingShown[]
  run: string | null
}

export interface RoleOffered {
  role: string
  called: string
  does: string
}

export interface RuleShown {
  number: number
  text: string
}

export interface RunPage {
  page: "run"
  project: string | null
  who: string
  employee: boolean
  its: RunShown
  goes_on: boolean
  model: string | null
  effort: string | null
  said: SaidShown[]
  more: boolean
  most: number
  note: string | null
}

export interface RunShown {
  run: string
  what: string
  ticket: TicketLine | null
  started: string | null
  ended: string | null
  how: "finished" | "failed" | "stopped" | null
}

export interface SaidShown {
  kind: "text" | "tool" | "raw" | "end" | "again"
  line: number
  text: string
  at: string | null
  all_text: number | null
  tool: string | null
  output: string | null
  all_output: number | null
  output_below: boolean
  failed: boolean
}

export interface Saved {
  seen: string
}

export type ScriptFileName = "check" | "verify" | "requirements"

export interface ScriptGiven {
  project: string
  name: ScriptFileName
  text: string
  seen: string
}

export interface ScriptShown {
  name: ScriptFileName
  text: string
  seen: string
  wrong: string | null
  later: boolean
}

export interface SeenGiven {
  project: string | null
  place: PlaceGiven
  until: number
  id: string
}

export interface Sent {
  shell: Shell
  page: Page
}

export interface SetGiven {
  file: SettingsFileName
  project: string | null
  path: (string | number)[]
  value: SettingValue
  seen: string
}

export type SettingName = "limits.coders" | "limits.coder_minutes" | "limits.answer_minutes" | "limits.plan_minutes" | "limits.ci_minutes" | "limits.thread_messages" | "slots.check" | "slots.verify" | "assistant" | "importer" | "backup" | "port" | "repositories[].name" | "repositories[].address" | "repositories[].branch" | "repositories[].merge" | "repositories[].needs" | "author" | "branch_prefix" | "protected" | "approval" | "where" | "transitions" | "default_provider" | "providers" | "employees[].name" | "employees[].role" | "employees[].difficulty" | "employees[].provider" | "employees[].model" | "employees[].personality" | "channels" | "check.silence_minutes" | "verify.silence_minutes" | "tools.base" | "tools.setup" | "tools.caches"

export type SettingValue = string | number | boolean | SettingValue[] | { [name: string]: SettingValue } | null

export interface SettingsFile {
  file: SettingsFileName
  path: string
  seen: string
  wrong: WrongSetting[]
  later: string[]
}

export type SettingsFileName = "shared" | "project" | "gates"

export interface SettingsPage {
  page: "settings"
  project: string | null
  title: string
  fixed: string | null
  file: SettingsFile | null
  shown: SettingsShown | null
}

export type SettingsShown = AccountsShown | LimitsShown | ModelsShown | BackupShown | ArchivedShown | GeneralShown | TeamShown | ChannelsShown | RepositoriesShown | ChecksShown

export interface Shell {
  version: string
  swarm: string
  project: string | null
  projects: ProjectInMenu[]
  new: number
  help_unread: number
  channels: ChannelInSidebar[]
  employees: EmployeeInSidebar[]
  note: string | null
  note_leads_to: LeadsTo | null
}

export interface SignInCodeGiven {
  name: string
  code: string
}

export interface SignInForm {
  action: string
  manifest: string
}

export interface SignInGiven {
  name: string
  way: SignInWay
  repository: string | null
}

export interface SignInShown {
  way: SignInWay
  step: "prepares" | "agrees" | "looks" | "makes" | "installs" | "enters" | "tries" | "works" | "failed"
  link: string | null
  code: string | null
  takes_code: boolean
  form: SignInForm | null
  says: string | null
  wrong: string | null
  repository: string | null
}

export type SignInWay = "claude" | "app" | "account"

export type StateName = "backlog" | "ready" | "in_progress" | "product_review" | "code_review" | "qa_review" | "ci" | "release" | "blocked" | "done" | "cancelled"

export interface StateShown {
  name: StateName
  meaning: string
}

export interface Suggestions {
  tickets: TicketSuggested[]
}

export interface TeamShown {
  name: "team"
  employees: EmployeeSet[]
  roles: RoleOffered[]
  default_provider: string | null
  providers: DifficultiesSet[]
  transitions: string | null
  offered: ProviderOffered[]
}

export interface ThreadLine {
  first: MessageShown
  replies: number
  unread: number
  last: string | null
  who: string[]
}

export interface ThreadOpened {
  project: string | null
  channel: string
  thread: ThreadShown
  can_write: boolean
  note: string | null
}

export interface ThreadShown {
  first: MessageShown
  replies: MessageShown[]
  unread_from: number | null
  unread_to: number | null
  working: WorkingOn[]
}

export interface TicketInWorkflow {
  id: number
  title: string
  state: StateName
}

export interface TicketLine {
  id: number
  level: LevelName
  title: string
  state: StateName
  who: string[]
}

export interface TicketOpened {
  project: string
  ticket: TicketShown
}

export interface TicketShown {
  id: number
  level: LevelName
  title: string
  state: StateName
  who: string[]
  waits_for: string | null
  waits_for_you: boolean
  failed: FailedLast | null
  repository: string | null
  text: string
  rules: RuleShown[]
  parents: TicketLine[]
  children: TicketLine[]
  fixes: FindingShown[]
  findings: FindingShown[]
  reviews: ReviewShown[]
  small_fixes: string[]
  history: Happened[]
  comments: MessageShown[]
  unread_to: number | null
  working: WorkingOn[]
  can_write: boolean
  note: string | null
}

export interface TicketSuggested {
  id: number
  level: LevelName
  title: string
}

export interface TransitionShown {
  name: string
  source: StateName
  target: StateName
  title: string
  applies: string
  rare: boolean
  decided_by: "swarm" | "model"
}

export interface WorkflowPage {
  page: "workflow"
  project: string
  level: LevelName
  states: StateShown[]
  transitions: TransitionShown[]
  tickets: TicketInWorkflow[]
  ticket: number | null
  at: StateName | null
  since: string | null
  way: StateName[]
}

export interface WorkingOn {
  employee: string
  run: string
}

export interface WrongSetting {
  at: string
  why: string
}
