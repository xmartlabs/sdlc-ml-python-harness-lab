import type { ShareFacts } from "./share/shareReport.mjs";
import type {
  ActivityReport,
  Checkup,
  CheckupAnswer,
  CheckupExport,
  CheckupObjective,
  LibraryExport,
  LibraryItem,
  AdhocApplyCheck,
  AdhocPatch,
  AdhocRunRecord,
  AdhocSource,
  AdhocTask,
  AdhocTaskDetail,
  AdhocTaskSummary,
  ArtifactRecord,
  AttentionFeed,
  AttributionRecord,
  PruningOverviewRow,
  SkillCensusRecord,
  SkillProfileRecord,
  StepRewardRecord,
  AuditRecord,
  CompareAuditRecord,
  ExperimentAuditRecord,
  ImprovementsDoc,
  CaseCreatePayload,
  CaseCandidates,
  CaseDraftRequest,
  CaseDraftResponse,
  ConditionRecord,
  CaseRecord,
  ContextProbeResult,
  DocContent,
  ExperimentRecord,
  ExperimentSummary,
  LaunchConfigSummary,
  FindingRecord,
  DocEntry,
  EnvSettings,
  EnvUpdateResult,
  EvidenceSummary,
  GatewayModelRecord,
  NativeModelRecord,
  GatewayTestResult,
  HarnessSkill,
  HealResult,
  HealthReport,
  NativeCliStatus,
  NativeConnectState,
  ApiKeyOpState,
  AgyModelsState,
  LangfuseExport,
  LangfuseStatus,
  LMStudioCatalog,
  ModelRefreshResult,
  OllamaCatalog,
  RuntimeFacts,
  LeaderboardRunRow,
  MetricCriteria,
  ModelCatalog,
  SkillAuditResult,
  ModelComparison,
  OverviewReport,
  OfficialReferenceRow,
  ReadinessReport,
  CheckoutState,
  CheckoutSummary,
  LocalSourceListing,
  GateCheckRecord,
  GroupIssueResult,
  LocalGuardReport,
  LocalHubSearchResult,
  LocalHistoryRow,
  LocalLoadConfig,
  LocalLoadResult,
  LocalPullJob,
  LocalPullStarted,
  LocalMachine,
  LocalMemoryEstimate,
  LocalModelInfo,
  LocalModelLoadCheck,
  LocalProfileCompareResult,
  LocalProfileCreatePayload,
  LocalReference,
  LocalReferenceDevices,
  LocalResults,
  LocalServedConfig,
  LocalServerKind,
  LocalServerTestResult,
  LocalTestSession,
  LocalTuningProfile,
  MachineSpec,
  ProposalIssue,
  RunConfigPayload,
  ScoreRecord,
  RunBatchPayload,
  RunBatchResult,
  RunCreatePayload,
  RunValidationResult,
  SaveImprovementsResult,
  SavedProposalRecord,
  StoragePurgeResult,
  StoragePurgeScope,
  StorageReport,
  SessionState,
  RunContext,
  RacingReplayRecord,
  InterviewRecord,
  RunPrompts,
  RunEventRecord,
  RetryMode,
  RetryOptions,
  RunProgress,
  RunWait,
  RunRecord,
  SandboxRecord,
  StagedSkillFileRecord,
  StagedSkillImportChoices,
  StagedSkillImportPreview,
  StagedSkillPromoteResult,
  StagedSkillRecord,
  AdhocHarnessLevel,
  AdhocReviewDepth,
  AdhocDeleteUnkeptResult,
  SuggestionRecord,
  SwebenchProInstance,
  TargetCreatePayload,
  TargetRecord,
  TargetResolveResult,
  ValidationRecord,
  RepositoryAuditRecord
} from "./types";

export class ApiError extends Error {
  status: number;
  /**
   * The parsed `detail` payload, when the server sent one and it was a JSON
   * object rather than a string. The host guard's 409s carry `{guard: ...}`
   * here (and `tests` sometimes `{session: ...}`); a caller that needs the
   * structured body reads `error.detail` instead of re-parsing `message`.
   */
  detail?: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

/** Why the host's terminal helper did not open an export (ADR-0114). */
export type TerminalOpenFailure = "not_running" | "unreachable" | "failed";

export class TerminalOpenError extends Error {
  reason: TerminalOpenFailure;

  constructor(reason: TerminalOpenFailure, message: string) {
    super(message);
    this.name = "TerminalOpenError";
    this.reason = reason;
  }
}

/** Fired when any request comes back 401, so the shell can show the login form. */
export const SESSION_EXPIRED_EVENT = "harness-lab:session-expired";

/** Percent-encode each segment but keep the `/` separators the route expects. */
function encodeFilePath(path: string): string {
  return path.split("/").map(encodeURIComponent).join("/");
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  // A multipart upload must let the browser set its own boundary header.
  const isFormData = typeof FormData !== "undefined" && options?.body instanceof FormData;
  const response = await fetch(path, {
    // The session cookie is same-origin (the dev proxy and the nginx prod build
    // both serve /api from this origin), and never sent cross-site.
    credentials: "same-origin",
    headers: {
      ...(isFormData ? {} : { "Content-Type": "application/json" }),
      ...(options?.headers ?? {})
    },
    ...options
  });

  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/api/auth/")) {
      // The session expired or the secret was rotated. Tell the shell once
      // instead of letting every page render its own auth error.
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
    }
    const text = await response.text();
    let message = text || response.statusText;
    let objectDetail: unknown;
    try {
      const parsed = JSON.parse(text) as {
        detail?: string | string[] | { msg?: string }[] | Record<string, unknown>;
      };
      // A 422 from case validation carries one `detail` entry per offending
      // field, and FastAPI's own body errors carry objects. Joined here, so a
      // caller can render `error.message` verbatim instead of stringifying an
      // array into "a,b".
      if (Array.isArray(parsed.detail)) {
        const lines = parsed.detail
          .map((item) =>
            typeof item === "string" ? item : (item?.msg ?? JSON.stringify(item))
          )
          .filter(Boolean);
        if (lines.length > 0) {
          message = lines.join("\n");
        }
      } else if (parsed.detail && typeof parsed.detail === "object") {
        // The local-tuning host guard: `{detail: {guard: GuardReport}}` (and
        // `{detail: {session: TestSession}}` on a busy test host, or
        // `{detail: {instances, message}}` on an unload the lab did not load
        // itself). Kept structured in `detail` rather than stringified, so a
        // caller that needs the shape reads `error.detail` instead of
        // re-parsing `message` — but `message` itself is still made readable
        // here, so a caller that ignores `detail` never shows a bare
        // "Conflict".
        objectDetail = parsed.detail;
        const asRecord = parsed.detail as Record<string, unknown>;
        if (asRecord.session && typeof asRecord.session === "object") {
          const session = asRecord.session as { model_id?: string };
          message = session.model_id
            ? `A test session is already running on this host (${session.model_id}).`
            : "A test session is already running on this host.";
        } else if (typeof asRecord.message === "string") {
          message = asRecord.message;
        } else if (asRecord.guard) {
          // Handled by the host guard modal; a plain message still matters for
          // a caller that does not render that flow.
          message = "This host is busy with a lab run.";
        } else {
          message = response.statusText || text;
        }
      } else if (parsed.detail) {
        message = parsed.detail;
      }
    } catch {
      // Response body was not JSON; fall back to the raw text.
    }
    throw new ApiError(message, response.status, objectDetail);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

/** Compare's selection as repeated `run_id` params, in the order they appear. */
function compareQuery(runIds: string[]): string {
  const params = new URLSearchParams();
  for (const runId of runIds) params.append("run_id", runId);
  return params.toString();
}

export const api = {
  health: () => request<{ status: string }>("/api/health"),
  readSession: () => request<SessionState>("/api/auth/session"),
  login: (password: string) =>
    request<SessionState>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ password })
    }),
  logout: () => request<{ authenticated: boolean }>("/api/auth/logout", { method: "POST" }),
  listHarnessSkills: () => request<HarnessSkill[]>("/api/harness/skills"),
  listSkillProfiles: () =>
    request<Record<string, SkillProfileRecord>>("/api/harness/profiles"),
  // `refresh` drops the gateway and LM Studio caches before rebuilding the
  // list — the two halves of the picker have different cache lifetimes, so a
  // reload has to clear both or it looks like it only half-worked.
  listModels: (refresh = false) =>
    request<ModelCatalog>(`/api/models${refresh ? "?refresh=true" : ""}`),
  listLmstudioModels: (refresh = false) =>
    request<LMStudioCatalog>(`/api/lmstudio/models${refresh ? "?refresh=true" : ""}`),
  listOllamaModels: (refresh = false) =>
    request<OllamaCatalog>(`/api/ollama/models${refresh ? "?refresh=true" : ""}`),
  listModelCatalog: () => request<GatewayModelRecord[]>("/api/models/catalog"),
  /** Native CLI model menus with gateway coverage (ADR-0069). */
  listNativeModels: () =>
    request<Record<string, NativeModelRecord[]>>("/api/models/native"),
  refreshModelCatalog: () =>
    request<ModelRefreshResult>("/api/models/refresh", { method: "POST" }),
  checkModelContext: (modelId: string, requiredTokens?: number) =>
    request<ContextProbeResult>(
      `/api/models/${modelId}/context-check` +
        (requiredTokens ? `?required_tokens=${requiredTokens}` : ""),
      { method: "POST" }
    ),
  updateGatewayModel: (
    modelId: string,
    changes: { label?: string; enabled?: boolean; is_default?: boolean }
  ) =>
    request<GatewayModelRecord>(`/api/models/${modelId}`, {
      method: "PATCH",
      body: JSON.stringify(changes)
    }),
  readEnvSettings: () => request<EnvSettings>("/api/settings/env"),
  writeEnvSettings: (updates: Record<string, string>) =>
    request<EnvUpdateResult>("/api/settings/env", {
      method: "PUT",
      body: JSON.stringify({ updates })
    }),
  readRuntimeFacts: () => request<RuntimeFacts>("/api/settings/runtime"),
  testGateway: (baseUrl: string, token: string) =>
    request<GatewayTestResult>("/api/settings/gateway/test", {
      method: "POST",
      body: JSON.stringify({ base_url: baseUrl, token })
    }),
  listDocs: () => request<DocEntry[]>("/api/docs"),
  getDoc: (slug: string) => request<DocContent>(`/api/docs/${slug}`),
  listStagedSkills: () => request<StagedSkillRecord[]>("/api/staged-skills"),
  /** The skills a case ships to be trialled, and whether each is staged (ADR-0091). */
  listCaseCandidateSkills: (caseId: string) =>
    request<{ name: string; source: string; staged: boolean; status: string | null }[]>(
      `/api/cases/${encodeURIComponent(caseId)}/candidate-skills`
    ),
  /** Stage a case's candidate, as `make stage-candidate` does. */
  stageCaseCandidateSkill: (caseId: string, name: string, replace = false) =>
    request<{ name: string; files: number; source: string; warnings: string[] }>(
      `/api/cases/${encodeURIComponent(caseId)}/candidate-skills/${encodeURIComponent(name)}/stage${replace ? "?replace=true" : ""}`,
      { method: "POST" }
    ),
  createStagedSkill: (name: string, description: string, content: string) =>
    request<StagedSkillRecord>("/api/staged-skills", {
      method: "POST",
      body: JSON.stringify({ name, description, content })
    }),
  updateStagedSkill: (
    name: string,
    changes: { description?: string; content?: string; status?: string }
  ) =>
    request<StagedSkillRecord>(`/api/staged-skills/${name}`, {
      method: "PATCH",
      body: JSON.stringify(changes)
    }),
  deleteStagedSkill: (name: string) =>
    request<void>(`/api/staged-skills/${name}`, { method: "DELETE" }),
  promoteStagedSkill: (name: string) =>
    request<StagedSkillPromoteResult>(`/api/staged-skills/${name}/promote`, {
      method: "POST"
    }),
  // Two-step import: without `confirm` the server fetches, validates and
  // returns a preview, writing nothing (ADR-0017).
  // `skill` narrows a catalog source down to one of its skills; without it such
  // a source answers with `choices` instead of a preview.
  previewStagedSkillImport: (url: string, ref: string, name: string, skill = "") =>
    request<StagedSkillImportPreview | StagedSkillImportChoices>(
      "/api/staged-skills/import",
      {
        method: "POST",
        body: JSON.stringify({ url, ref, name, skill, confirm: false })
      }
    ),
  importStagedSkill: (
    url: string,
    ref: string,
    name: string,
    replace: boolean,
    skill = ""
  ) =>
    request<StagedSkillRecord>("/api/staged-skills/import", {
      method: "POST",
      body: JSON.stringify({ url, ref, name, skill, confirm: true, replace })
    }),
  uploadStagedSkill: (
    file: File,
    options: {
      name?: string;
      skill?: string;
      confirm?: boolean;
      replace?: boolean;
    } = {}
  ) => {
    const form = new FormData();
    form.append("file", file);
    form.append("name", options.name ?? "");
    form.append("skill", options.skill ?? "");
    form.append("confirm", String(options.confirm ?? false));
    form.append("replace", String(options.replace ?? false));
    return request<
      StagedSkillImportPreview | StagedSkillImportChoices | StagedSkillRecord
    >("/api/staged-skills/upload", { method: "POST", body: form });
  },
  listStagedSkillFiles: (name: string) =>
    request<StagedSkillFileRecord[]>(`/api/staged-skills/${name}/files`),
  readStagedSkillFile: (name: string, path: string) =>
    request<StagedSkillFileRecord>(
      `/api/staged-skills/${name}/files/${encodeFilePath(path)}`
    ),
  writeStagedSkillFile: (name: string, path: string, content: string) =>
    request<StagedSkillFileRecord>(
      `/api/staged-skills/${name}/files/${encodeFilePath(path)}`,
      { method: "PUT", body: JSON.stringify({ content }) }
    ),
  deleteStagedSkillFile: (name: string, path: string) =>
    request<void>(`/api/staged-skills/${name}/files/${encodeFilePath(path)}`, {
      method: "DELETE"
    }),
  getOverview: () => request<OverviewReport>("/api/overview"),
  // The home page's two calls. Kept separate because they answer different
  // questions: what should I do next, and what does the lab currently hold.
  getRunContext: (runId: string) => request<RunContext>(`/api/runs/${runId}/context`),
  getRacingReplay: (runId: string) =>
    request<RacingReplayRecord>(`/api/runs/${runId}/racing-replay`),
  getInterview: (runId: string) => request<InterviewRecord>(`/api/runs/${runId}/interview`),
  getRunPrompts: (runId: string) => request<RunPrompts>(`/api/runs/${runId}/prompts`),
  getAttention: () => request<AttentionFeed>("/api/attention"),
  getEvidenceSummary: () => request<EvidenceSummary>("/api/evidence-summary"),
  listExperiments: () => request<ExperimentRecord[]>("/api/experiments"),
  getExperimentAudit: (id: string) =>
    request<ExperimentAuditRecord>(`/api/experiments/${id}/audit`),
  runExperimentAudit: (id: string, auditorModel?: string) => {
    const query = auditorModel ? `?auditor_model=${encodeURIComponent(auditorModel)}` : "";
    return request<{ status: string; experiment_id: string }>(
      `/api/experiments/${id}/audit${query}`,
      { method: "POST" }
    );
  },
  // Compare is ad-hoc: the run ids travel as repeated query params so the
  // client never has to know how the server keys the selection.
  getCompareAudit: (runIds: string[]) =>
    request<CompareAuditRecord>(`/api/compare/audit?${compareQuery(runIds)}`),
  // The numbers of a comparison, ready to be told outside the lab (ADR-0124).
  getShareFacts: (runIds: string[]) =>
    request<ShareFacts>(`/api/compare/share?${compareQuery(runIds)}`),
  runCompareAudit: (runIds: string[], auditorModel?: string) => {
    const params = new URLSearchParams();
    for (const runId of runIds) params.append("run_id", runId);
    if (auditorModel) params.set("auditor_model", auditorModel);
    return request<{ status: string; comparison_key: string }>(
      `/api/compare/audit?${params.toString()}`,
      { method: "POST" }
    );
  },
  getExperiment: (id: string) =>
    request<
      ExperimentRecord & {
        conditions: ConditionRecord[];
        runs: unknown[];
        launch_config: LaunchConfigSummary | null;
      }
    >(`/api/experiments/${id}`),
  createExperiment: (payload: unknown) =>
    request<ExperimentRecord>("/api/experiments", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  /**
   * An additive skill trial (ADR-0089): the profile vs the profile plus one
   * skill, asked for. Created, never launched — the caller sends the person to
   * the Experiments page, where the shared launch form and preflight run.
   */
  createSkillTrial: (payload: {
    skill: string;
    model: string;
    case_ids: string[];
    profile?: string;
    repetitions?: number;
    harness?: "claude" | "opencode" | "codex" | "gemini" | "antigravity_cli";
    /** Reasoning effort pinned in every arm (ADR-0081); "" = the CLI default. */
    effort?: string;
    /** "catalog": profile vs profile + skill. "staged": no skill vs a staged one (ADR-0091). */
    source?: "catalog" | "staged";
  }) =>
    request<ExperimentRecord & { warnings?: string[] }>("/api/experiments/skill-trial", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  /**
   * A skill trialled on a chosen base (ADR-0092): minimal, full, or both — both
   * is two clean A/Bs in one family. An identical A/B already in the lab is
   * reused, not re-run. Created, never launched.
   */
  createSkillTrialOnBase: (payload: {
    skill: string;
    model: string;
    case_ids: string[];
    source: "catalog" | "staged";
    base: "minimal" | "full" | "both";
    repetitions: number;
    harness?: "claude" | "opencode" | "codex" | "gemini" | "antigravity_cli";
    /** Reasoning effort pinned in every arm (ADR-0081); "" = the CLI default. */
    effort?: string;
    reuse_measured?: boolean;
    /** Preview only: which bases would be reused or created. Writes nothing. */
    dry_run?: boolean;
  }) =>
    request<{
      family_id: string;
      experiments: (ExperimentRecord & { base: string; warnings?: string[] })[];
      reused: (ExperimentRecord & { base: string })[];
    }>("/api/experiments/skill-trial", { method: "POST", body: JSON.stringify(payload) }),
  /** None / minimal / full on one case and model, as a ladder of A/Bs (ADR-0093). */
  createHarnessLevels: (payload: {
    case_id: string;
    model: string;
    levels: string[];
    repetitions: number;
    harness?: "claude" | "opencode" | "codex" | "gemini" | "antigravity_cli";
    /** Reasoning effort pinned in every arm (ADR-0081); "" = the CLI default. */
    effort?: string;
    /** Interview language pinned in every arm (ADR-0105); "" = the case's default. */
    case_language?: string;
  }) =>
    request<{ family_id: string; experiments: (ExperimentRecord & { warnings?: string[] })[] }>(
      "/api/experiments/harness-levels",
      { method: "POST", body: JSON.stringify(payload) }
    ),
  /** v1 against a staged v2 of one skill (ADR-0092). Created, never launched. */
  createSkillRefine: (payload: {
    skill: string;
    candidate: string;
    model: string;
    case_ids: string[];
    base?: "minimal" | "full";
    repetitions: number;
    harness?: "claude" | "opencode" | "codex" | "gemini" | "antigravity_cli";
    /** Reasoning effort pinned in every arm (ADR-0081); "" = the CLI default. */
    effort?: string;
  }) =>
    request<ExperimentRecord & { warnings?: string[] }>("/api/experiments/skill-refine", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  /** The LLM as auditor of one skill: diagnosis + a v2 draft. Writes nothing. */
  auditSkill: (name: string, experimentId: string, auditorModel = "") =>
    request<SkillAuditResult>(`/api/skills/${encodeURIComponent(name)}/audit`, {
      method: "POST",
      body: JSON.stringify({ experiment_id: experimentId, auditor_model: auditorModel })
    }),
  /** Stage a reviewed v2 draft. The explicit step after an audit. */
  stageSkillDraft: (name: string, content: string, description = "") =>
    request<{ name: string; status: string }>("/api/skills/drafts", {
      method: "POST",
      body: JSON.stringify({ name, content, description })
    }),
  /** Median cost and minutes per run for a case and model; n=0 means unknown. */
  /** `level` (bare | minimal | full) prices only the runs made at that harness level. */
  estimateRun: (caseId: string, model: string, level = "") =>
    request<{ case_id: string; model: string; n: number; cost_usd?: number | null; minutes?: number | null }>(
      `/api/estimate?case_id=${encodeURIComponent(caseId)}&model=${encodeURIComponent(model)}` +
        (level ? `&level=${encodeURIComponent(level)}` : "")
    ),
  /** The rules that turn numbers into a verdict, read from the code. */
  getMetricCriteria: () => request<MetricCriteria>("/api/metrics/criteria"),
  listExperimentsInFamily: (familyId: string) =>
    request<ExperimentRecord[]>(`/api/experiments?family_id=${encodeURIComponent(familyId)}`),
  /**
   * A regression suite, as an experiment (§13).
   *
   * The suite contributes the design — which cases, repeated how often — and
   * the caller contributes the harness change. There is no second runner: what
   * comes back is an ordinary `harness_evaluation` experiment, read through the
   * same case matrix as everything else.
   */
  createExperimentFromSuite: (payload: {
    experiment_id: string;
    suite_id?: string;
    control: { label: string; description?: string; overrides: Record<string, unknown> };
    treatment: { label: string; description?: string; overrides: Record<string, unknown> };
    prompt_variant?: string;
    question?: string;
    name?: string;
    notes?: string;
  }) =>
    request<ExperimentRecord & { warnings?: string[] }>("/api/experiments/from-suite", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  /** Hide an experiment from the working set; its runs stay in the corpus. */
  abandonExperiment: (id: string) =>
    request<ExperimentRecord>(`/api/experiments/${id}/abandon`, { method: "POST" }),
  /** Erase an experiment and (explicitly) its runs, scores and artifacts. */
  deleteExperiment: (id: string, deleteRuns: boolean) =>
    request<{ experiment_id: string; deleted_runs: number }>(
      `/api/experiments/${id}?delete_runs=${deleteRuns}`,
      { method: "DELETE" }
    ),
  summarizeExperiment: (id: string) =>
    request<ExperimentSummary>(`/api/experiments/${id}/summary`),
  /** Per model: checks, phases, cost and time of each run (a `models-<case>` family). */
  getModelComparison: (id: string) =>
    request<ModelComparison>(`/api/experiments/${id}/model-comparison`),
  /** `parallel` 2 runs two at a time on the second lane (ADR-0082); 1 is the default. */
  launchExperiment: (id: string, config: RunConfigPayload, parallel: 1 | 2 = 1) =>
    request<{ count: number; run_ids: string[] }>(
      `/api/experiments/${id}/launch`,
      { method: "POST", body: JSON.stringify({ config, parallel }) }
    ),
  /** Whether a worker serves the second run lane (null: no worker answered). */
  getRunLanes: () => request<{ parallel: boolean | null; queues: string[] }>("/api/runs/lanes"),
  listFindings: () => request<FindingRecord[]>("/api/findings"),
  createFinding: (payload: unknown) =>
    request<FindingRecord>("/api/findings", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  updateFinding: (id: string, payload: unknown) =>
    request<FindingRecord>(`/api/findings/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  draftExperimentFromFinding: (id: string) =>
    request<Record<string, unknown>>(`/api/findings/${id}/experiment-draft`, {
      method: "POST"
    }),
  listSuggestions: () =>
    request<{ suggestions: SuggestionRecord[] }>("/api/findings/suggestions"),
  // Accepting writes a finding with the accepter's name on it; rejecting
  // writes the refusal down so the pattern is not offered again.
  acceptSuggestion: (
    key: string,
    payload: { author: string; finding_id?: string; overrides?: Record<string, unknown> }
  ) =>
    request<{ finding: FindingRecord; warnings: string[] }>(
      `/api/findings/suggestions/${encodeFilePath(key)}/accept`,
      { method: "POST", body: JSON.stringify(payload) }
    ),
  rejectSuggestion: (key: string, payload: { author: string; reason?: string }) =>
    request<FindingRecord>(
      `/api/findings/suggestions/${encodeFilePath(key)}/reject`,
      { method: "POST", body: JSON.stringify(payload) }
    ),
  getScoreDefinitions: () =>
    request<{
      count: number;
      categories: Record<
        string,
        { name: string; direction: string; provenance: string; category: string }[]
      >;
    }>("/api/scores/definitions"),
  listRunScores: (runId: string) =>
    request<ScoreRecord[]>(`/api/runs/${runId}/scores`),
  evaluateRunScores: (runId: string) =>
    request<ScoreRecord[]>(`/api/runs/${runId}/scores`, { method: "POST" }),
  /** The harness checkup of a repository (ADR-0115): decided by code, no model. */
  getCheckup: (targetId: string, objectives: CheckupObjective[], lang: string) =>
    request<Checkup>(
      `/api/targets/${targetId}/checkup?objectives=${objectives.join(",")}&lang=${lang}`
    ),
  exportCheckup: (
    targetId: string,
    payload: {
      finding_ids: string[];
      objectives: CheckupObjective[];
      hide_terms: string[];
      lang: string;
    }
  ) =>
    request<CheckupExport>(`/api/targets/${targetId}/checkup/export`, {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  askCheckup: (
    targetId: string,
    payload: {
      question: string;
      context: string;
      objectives: CheckupObjective[];
      finding_id: string;
      model: string;
      lang: string;
    }
  ) =>
    request<CheckupAnswer>(`/api/targets/${targetId}/checkup/ask`, {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  listTargets: (includeArchived = false) =>
    request<TargetRecord[]>(
      `/api/targets?include_archived=${includeArchived ? "true" : "false"}`
    ),
  createTarget: (payload: TargetCreatePayload) =>
    request<TargetRecord>("/api/targets", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  updateTarget: (targetId: string, payload: Partial<TargetCreatePayload>) =>
    request<TargetRecord>(`/api/targets/${targetId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  archiveTarget: (targetId: string) =>
    request<void>(`/api/targets/${targetId}`, { method: "DELETE" }),
  // Resolve a ref without creating anything: the operator sees the exact
  // commit a run would be pinned to before spending a container on it.
  resolveTargetRef: (targetId: string, ref: string) =>
    request<TargetResolveResult>(`/api/targets/${targetId}/resolve`, {
      method: "POST",
      body: JSON.stringify({ ref })
    }),
  // Step 2 of the guided audit: what this repository already has, read from
  // the repository rather than assumed.
  getAuditReport: (targetId: string) =>
    request<{ target_id: string; markdown: string }>(
      `/api/targets/${targetId}/audit-report`
    ),
  // The LLM harness audit of a pinned repository: what harness it ships, in
  // which language, and what could be tried on it. Runs in the worker; poll
  // the GET until status leaves "running".
  getRepositoryAudit: (targetId: string) =>
    request<RepositoryAuditRecord>(`/api/targets/${targetId}/repository-audit`),
  runRepositoryAudit: (targetId: string, auditorModel?: string) => {
    const query = auditorModel
      ? `?auditor_model=${encodeURIComponent(auditorModel)}`
      : "";
    return request<{ status: string; target_id: string }>(
      `/api/targets/${targetId}/repository-audit${query}`,
      { method: "POST" }
    );
  },
  getTargetReadiness: (targetId: string) =>
    request<ReadinessReport>(`/api/targets/${targetId}/readiness`),
  // The engineer's own clone: the lab watches for it, it never makes it.
  // Their terminal has their credentials; a run container does not.
  getCheckout: (targetId: string) =>
    request<CheckoutState>(`/api/targets/${targetId}/checkout`),
  // Clones already sitting under data/checkouts, whoever made them. One repo
  // is often cloned once and audited twice; this is what the page offers
  // instead of asking for a second copy of a client's code.
  listCheckouts: () => request<CheckoutSummary[]>("/api/checkouts"),
  // Point a target at one of them. Attaching is not pinning.
  attachCheckout: (targetId: string, name: string) =>
    request<CheckoutState>(`/api/targets/${targetId}/checkout/attach`, {
      method: "POST",
      body: JSON.stringify({ name })
    }),
  // The command that copies a repository they already have, for their own
  // terminal: local, so no network and no credentials — but the lab cannot see
  // the path, so it can only hand over the command.
  localCopyCommand: (targetId: string, source: string) =>
    request<{ target_id: string; command: string }>(
      `/api/targets/${targetId}/checkout/local-command`,
      { method: "POST", body: JSON.stringify({ source }) }
    ),
  // The opt-in picker: one level of the directory they mounted read-only.
  browseLocalSources: (path = "") =>
    request<LocalSourceListing>(
      `/api/local-sources?path=${encodeURIComponent(path)}`
    ),
  // Copy the chosen repository into data/checkouts/<target_id>. A run container
  // mounts only the lab root, so a repository anywhere else is invisible to it.
  cloneFromLocal: (targetId: string, source: string) =>
    request<CheckoutState>(`/api/targets/${targetId}/checkout/from-local`, {
      method: "POST",
      body: JSON.stringify({ source })
    }),
  // Freeze the repository at the commit their clone is on. Every run, report
  // and derived case reads that commit until somebody re-pins.
  pinCheckout: (targetId: string) =>
    request<CheckoutState>(`/api/targets/${targetId}/checkout/pin`, {
      method: "POST"
    }),
  // Measure the repository alone: its own gate, at the pin, with no agent —
  // so a red run afterwards is a fact about the agent, not about the image.
  startGateCheck: (targetId: string) =>
    request<GateCheckRecord>(`/api/targets/${targetId}/gate-check`, {
      method: "POST"
    }),
  getGateCheck: (targetId: string) =>
    request<GateCheckRecord | null>(`/api/targets/${targetId}/gate-check`),
  // Inspect a repository before it is saved: the same readiness report a target
  // would produce, so a mismatch (unsupported runtime, or a command whose
  // toolchain the repo lacks) is caught before creation rather than at a run.
  inspectTarget: (payload: {
    repository_url: string;
    default_ref?: string;
    setup_commands?: string[];
    validation_commands?: string[];
  }) =>
    request<ReadinessReport>("/api/targets/inspect", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  deriveCases: (targetId: string, limit = 20) =>
    request<CaseCandidates>(
      `/api/targets/${targetId}/derive-cases?limit=${limit}`,
      { method: "POST" }
    ),
  listCases: (originTargetId = "") =>
    request<CaseRecord[]>(
      originTargetId
        ? `/api/cases?origin_target_id=${encodeURIComponent(originTargetId)}`
        : "/api/cases"
    ),
  createCase: (payload: CaseCreatePayload) =>
    request<CaseRecord>("/api/cases", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  getCase: (caseId: string) => request<CaseRecord>(`/api/cases/${caseId}`),
  /**
   * Run this case's own checks against the clean, pinned tree.
   *
   * A check that passes here passed before the agent started, so its green says
   * nothing about the agent. The verdict lands on the case as
   * `metadata_json.dry_run`.
   */
  dryRunCase: (caseId: string) =>
    request<{ status: string; case_id: string }>(`/api/cases/${caseId}/dry-run`, {
      method: "POST"
    }),
  getCasePromptContent: (caseId: string, variant: string) =>
    request<{ variant: string; content: string }>(
      `/api/cases/${caseId}/prompt-content?variant=${encodeURIComponent(variant)}`
    ),
  updateCase: (caseId: string, payload: CaseCreatePayload) =>
    request<CaseRecord>(`/api/cases/${caseId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  // Soft delete: the API flips status to `deleted` and returns the case.
  deleteCase: (caseId: string) =>
    request<CaseRecord>(`/api/cases/${caseId}`, { method: "DELETE" }),
  cloneCase: (caseId: string, newCaseId: string, newName: string) =>
    request<CaseRecord>(
      `/api/cases/${caseId}/clone?new_case_id=${encodeURIComponent(
        newCaseId
      )}&new_name=${encodeURIComponent(newName)}`,
      { method: "POST" }
    ),
  syncCase: (caseId: string) =>
    request<{ task_path: string }>(`/api/cases/${caseId}/sync`, { method: "POST" }),
  listCaseRunIds: (caseId: string) =>
    request<{ run_ids: string[] }>(`/api/cases/${caseId}/run-ids`),
  importSwebench: (instanceId: string) =>
    request<CaseRecord>("/api/cases/import-swebench", {
      method: "POST",
      body: JSON.stringify({ instance_id: instanceId })
    }),
  listSwebenchProInstances: () =>
    request<SwebenchProInstance[]>("/api/swebench-pro/instances"),
  importSwebenchPro: (instanceId: string) =>
    request<CaseRecord>("/api/cases/import-swebench-pro", {
      method: "POST",
      body: JSON.stringify({ instance_id: instanceId })
    }),
  generateCaseDraft: (payload: CaseDraftRequest) =>
    request<CaseDraftResponse>("/api/cases/generate-draft", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  seedBenchmarks: () => request<CaseRecord[]>("/api/cases/seed", { method: "POST" }),

  listRuns: () => request<RunRecord[]>("/api/runs"),
  getLeaderboard: () => request<LeaderboardRunRow[]>("/api/leaderboard"),
  getLeaderboardReference: () =>
    request<OfficialReferenceRow[]>("/api/leaderboard/reference"),
  // Pre-creation check on a *configuration*. Not to be confused with
  // `validateRun` below, which validates the artifacts of a finished run.
  preflightRunConfig: (config: RunConfigPayload) =>
    request<RunValidationResult>("/api/runs/preflight", {
      method: "POST",
      body: JSON.stringify(config)
    }),
  createRun: (payload: RunCreatePayload) =>
    request<RunRecord>("/api/runs", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  // All-or-nothing: the server validates every combination before creating any,
  // so a rejection here means nothing was queued.
  createRunBatch: (payload: RunBatchPayload) =>
    request<RunBatchResult>("/api/runs/batch", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  getRun: (runId: string) => request<RunRecord>(`/api/runs/${runId}`),
  listRunLogs: (runId: string) =>
    request<RunEventRecord[]>(`/api/runs/${runId}/logs?ascending=true`),
  cancelRun: (runId: string) =>
    request<RunRecord>(`/api/runs/${runId}/cancel`, { method: "POST" }),
  // Freezes the run's container; `unpause` lets it go on (ADR-0122).
  pauseRun: (runId: string) =>
    request<RunRecord>(`/api/runs/${runId}/pause`, { method: "POST" }),
  unpauseRun: (runId: string) =>
    request<RunRecord>(`/api/runs/${runId}/unpause`, { method: "POST" }),
  getRunWaiting: (runId: string) =>
    request<{ waiting: RunWait | null }>(`/api/runs/${runId}/waiting`),
  getRunProgress: (runId: string) => request<RunProgress>(`/api/runs/${runId}/progress`),
  keepWaiting: (runId: string) =>
    request<{ run_id: string; extra_wait_seconds: number }>(
      `/api/runs/${runId}/keep-waiting`,
      { method: "POST" }
    ),
  // `scratch` reruns the attempt from nothing; `continue` restores the last
  // completed step and runs the rest (ADR-0083). No mode keeps the old retry.
  retryRun: (runId: string, mode?: RetryMode) =>
    request<RunRecord>(
      `/api/runs/${runId}/retry${mode ? `?mode=${mode}` : ""}`,
      { method: "POST" }
    ),
  retryOptions: (runId: string) =>
    request<RetryOptions>(`/api/runs/${runId}/retry-options`),
  cloneRun: (runId: string) =>
    request<RunRecord>(`/api/runs/${runId}/clone`, { method: "POST" }),
  // Queues a child run seeded from this run's workspace (ADR-0026).
  // An empty or missing executorModel keeps the parent's model; an empty or
  // missing harness keeps the parent's harness (ADR-0110, ADR-0113). A missing
  // executorEffort follows the model; "" is a choice: the CLI's default.
  continueRun: (
    runId: string,
    prompt: string,
    maxSteps?: number,
    executorModel?: string,
    harness?: string,
    executorEffort?: string
  ) =>
    request<RunRecord>(`/api/runs/${runId}/continue`, {
      method: "POST",
      body: JSON.stringify({
        prompt,
        max_steps: maxSteps ?? null,
        executor_model: executorModel || null,
        harness: harness || null,
        executor_effort: executorEffort ?? null
      })
    }),
  deleteRun: (runId: string, force = false) =>
    request<void>(`/api/runs/${runId}?force=${force ? "true" : "false"}`, { method: "DELETE" }),
  scoreRun: (runId: string, score: number, interventions: number, notes: string) =>
    request<RunRecord>(`/api/runs/${runId}/score`, {
      method: "POST",
      body: JSON.stringify({ score, interventions, notes })
    }),
  getValidation: (runId: string) =>
    request<ValidationRecord>(`/api/runs/${runId}/validation`),
  validateRun: (runId: string) =>
    request<{ status: string; run_id: string }>(`/api/runs/${runId}/validate`, {
      method: "POST"
    }),
  getAttribution: (runId: string) =>
    request<AttributionRecord>(`/api/runs/${runId}/attribution`),
  getStepReward: (runId: string) =>
    request<StepRewardRecord>(`/api/runs/${runId}/step-reward`),
  listPruning: () => request<PruningOverviewRow[]>("/api/experiments/pruning"),
  getSkillCensus: (by: SkillCensusRecord["by"] = "model") =>
    request<SkillCensusRecord>(`/api/scores/skill-census?by=${by}`),
  indexAttribution: (runId: string) =>
    request<AttributionRecord>(`/api/runs/${runId}/attribution/index`, {
      method: "POST"
    }),
  getAudit: (runId: string) => request<AuditRecord>(`/api/runs/${runId}/audit`),
  getLangfuse: (runId: string) =>
    request<LangfuseStatus>(`/api/runs/${runId}/langfuse`),
  exportLangfuse: (runId: string) =>
    request<LangfuseExport>(`/api/runs/${runId}/langfuse-export`, {
      method: "POST"
    }),
  getImprovements: (runId: string) =>
    request<ImprovementsDoc>(`/api/runs/${runId}/improvements`),
  getProposalIssue: (runId: string) =>
    request<ProposalIssue>(`/api/runs/${runId}/proposal-issue`),
  saveImprovements: (runId: string) =>
    request<SaveImprovementsResult>(`/api/runs/${runId}/improvements/save`, {
      method: "POST"
    }),
  listSavedProposals: () => request<SavedProposalRecord[]>("/api/improvements"),
  deleteSavedProposal: (proposalId: number) =>
    request<void>(`/api/improvements/${proposalId}`, { method: "DELETE" }),
  createGroupIssue: (proposalIds: number[], model?: string) =>
    request<GroupIssueResult>("/api/improvements/group-issue", {
      method: "POST",
      body: JSON.stringify({ proposal_ids: proposalIds, model: model ?? null })
    }),
  runImprove: (runId: string, model?: string, strictness?: string) => {
    const params = new URLSearchParams();
    if (model) params.set("model", model);
    if (strictness) params.set("strictness", strictness);
    const query = params.size > 0 ? `?${params.toString()}` : "";
    return request<{ status: string; run_id: string }>(
      `/api/runs/${runId}/improve${query}`,
      { method: "POST" }
    );
  },
  runAudit: (runId: string, auditorModel?: string) => {
    const query = auditorModel ? `?auditor_model=${encodeURIComponent(auditorModel)}` : "";
    return request<{ status: string; run_id: string }>(`/api/runs/${runId}/audit${query}`, {
      method: "POST"
    });
  },
  indexArtifacts: (runId: string) =>
    request<ArtifactRecord[]>(`/api/runs/${runId}/artifacts/index`, { method: "POST" }),
  listArtifacts: (runId: string) =>
    request<ArtifactRecord[]>(`/api/runs/${runId}/artifacts`),
  readArtifact: (runId: string, name: string) =>
    request<{ content: string }>(`/api/runs/${runId}/artifacts/${name}`),
  getSandbox: (runId: string, kind: string) =>
    request<SandboxRecord>(`/api/runs/${runId}/sandbox?kind=${kind}`),
  startSandbox: (runId: string, kind: string) =>
    request<{ status: string; run_id: string; kind: string }>(
      `/api/runs/${runId}/sandbox?kind=${kind}`,
      { method: "POST" }
    ),
  stopSandbox: (runId: string, kind: string) =>
    request<{ status: string }>(`/api/runs/${runId}/sandbox?kind=${kind}`, {
      method: "DELETE"
    }),
  getActivity: () => request<ActivityReport>("/api/activity"),
  // The library (ADR-0112): runs kept out of the purges, and their export.
  listLibrary: () => request<LibraryItem[]>("/api/library"),
  getLibraryItem: (runId: string) => request<LibraryItem>(`/api/library/${runId}`),
  keepRun: (runId: string, title?: string, note?: string) =>
    request<LibraryItem>(`/api/library/${runId}`, {
      method: "PUT",
      body: JSON.stringify({ title: title ?? null, note: note ?? null })
    }),
  removeFromLibrary: (runId: string) =>
    request<void>(`/api/library/${runId}`, { method: "DELETE" }),
  exportRun: (runId: string) =>
    request<LibraryExport>(`/api/library/${runId}/export`, { method: "POST" }),
  /**
   * Opens a terminal at an export (ADR-0114). The API, in Docker, only says
   * where the host's terminal helper listens and hands over its token; the
   * page then calls the helper itself, on this computer's loopback.
   */
  openExportInTerminal: async (folder: string): Promise<void> => {
    let helper: { url: string; token: string };
    try {
      helper = await request<{ url: string; token: string }>("/api/terminal-helper");
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw new TerminalOpenError("not_running", error.message);
      }
      throw error;
    }
    let response: Response;
    try {
      response = await fetch(`${helper.url}/open`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ folder, token: helper.token })
      });
    } catch {
      throw new TerminalOpenError("unreachable", helper.url);
    }
    if (!response.ok) {
      const body = (await response.json().catch(() => ({}))) as { detail?: string };
      throw new TerminalOpenError("failed", body.detail ?? response.statusText);
    }
  },
  libraryCoverUrl: (runId: string) => `/api/library/${runId}/cover`,
  reconcileActivity: () =>
    request<{ status: string }>("/api/activity/reconcile", { method: "POST" }),
  readHealth: () => request<HealthReport>("/api/health/detail"),
  listNativeClis: () =>
    request<{ clis: NativeCliStatus[] }>("/api/harness/clis"),
  connectNativeCli: (harness: string, regenerate = false) =>
    request<NativeConnectState>(
      `/api/harness/clis/${harness}/connect${regenerate ? "?regenerate=true" : ""}`,
      { method: "POST" }
    ),
  readNativeCliLogin: (harness: string) =>
    request<NativeConnectState>(`/api/harness/clis/${harness}/connect`),
  /** The code Google showed after an Antigravity sign-in (ADR-0097). */
  submitNativeCliCode: (harness: string, code: string) =>
    request<NativeConnectState>(`/api/harness/clis/${harness}/connect/code`, {
      method: "POST",
      body: JSON.stringify({ code })
    }),
  disconnectNativeCli: (harness: string) =>
    request<{ harness: string; state: string }>(
      `/api/harness/clis/${harness}/connect`,
      { method: "DELETE" }
    ),
  testNativeCli: (harness: string, model = "") =>
    request<NativeConnectState>(
      `/api/harness/clis/${harness}/test?model=${encodeURIComponent(model)}`,
      { method: "POST" }
    ),
  readNativeCliTest: (harness: string) =>
    request<NativeConnectState>(`/api/harness/clis/${harness}/test`),
  /**
   * Store an API-key CLI's key (ADR-0096). The worker writes it; poll
   * `readCliApiKeyOp` until "saved" or "failed". Never echoed back.
   */
  saveCliApiKey: (harness: string, apiKey: string) =>
    request<ApiKeyOpState>(`/api/harness/clis/${harness}/api-key`, {
      method: "PUT",
      body: JSON.stringify({ api_key: apiKey })
    }),
  readCliApiKeyOp: (harness: string) =>
    request<ApiKeyOpState>(`/api/harness/clis/${harness}/api-key`),
  /** Forget the key, its last test and its model list. */
  removeCliApiKey: (harness: string) =>
    request<ApiKeyOpState>(`/api/harness/clis/${harness}/api-key`, { method: "DELETE" }),
  /** Ask the CLI which model slugs it offers with this key; poll `readCliModels`. */
  refreshCliModels: (harness: string) =>
    request<AgyModelsState>(`/api/harness/clis/${harness}/models`, { method: "POST" }),
  readCliModels: (harness: string) =>
    request<AgyModelsState>(`/api/harness/clis/${harness}/models`),
  heal: (action: string) =>
    request<HealResult>("/api/health/heal", {
      method: "POST",
      body: JSON.stringify({ action })
    }),

  // --- Ad hoc tasks on the operator's own repository (ADR-0095) -------------
  getAdhocSource: (path: string) =>
    request<AdhocSource>(`/api/adhoc/source?path=${encodeURIComponent(path)}`),
  createAdhocTask: (payload: {
    source?: string;
    library_run_id?: string;
    new_folder?: string;
    title?: string;
    prompt: string;
    setup_commands?: string[];
    validation_commands?: string[];
    trial_skill?: string;
    invoke_trial_skill?: boolean;
  }) =>
    request<AdhocTask>("/api/adhoc/tasks", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  /** Review one pull request whose head is already in the folder (ADR-0100). */
  createAdhocPrReview: (payload: {
    source: string;
    pr_number: number;
    head_ref: string;
    base_ref?: string;
    repo?: string;
    pr_title?: string;
    pr_body?: string;
    depth?: AdhocReviewDepth;
    trial_skill?: string;
    invoke_trial_skill?: boolean;
  }) =>
    request<AdhocTask>("/api/adhoc/pr-reviews", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  listAdhocTasks: () => request<AdhocTaskSummary[]>("/api/adhoc/tasks"),
  getAdhocTask: (taskId: string) =>
    request<AdhocTaskDetail>(`/api/adhoc/tasks/${taskId}`),
  updateAdhocTask: (taskId: string, changes: { title?: string; prompt?: string; keep?: boolean }) =>
    request<AdhocTask>(`/api/adhoc/tasks/${taskId}`, {
      method: "PATCH",
      body: JSON.stringify(changes)
    }),
  deleteUnkeptAdhocTasks: () =>
    request<AdhocDeleteUnkeptResult>("/api/adhoc/tasks/delete-unkept", { method: "POST" }),
  deleteAdhocTask: (taskId: string, force = false) =>
    request<void>(`/api/adhoc/tasks/${taskId}?force=${force ? "true" : "false"}`, {
      method: "DELETE"
    }),
  launchAdhocRun: (
    taskId: string,
    payload: {
      harness: string;
      executor_model?: string;
      executor_effort?: string;
      max_steps?: number;
      harness_level?: AdhocHarnessLevel;
      trial_skill?: string;
      invoke_trial_skill?: boolean;
    }
  ) =>
    request<AdhocRunRecord>(`/api/adhoc/tasks/${taskId}/runs`, {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  getAdhocRun: (runId: string) => request<AdhocRunRecord>(`/api/adhoc/runs/${runId}`),
  getAdhocPatch: (runId: string) => request<AdhocPatch>(`/api/adhoc/runs/${runId}/patch`),
  getAdhocApplyCheck: (runId: string) =>
    request<AdhocApplyCheck>(`/api/adhoc/runs/${runId}/apply-check`),
  applyAdhocRun: (runId: string) =>
    request<AdhocRunRecord>(`/api/adhoc/runs/${runId}/apply`, { method: "POST" }),
  judgeAdhocRun: (runId: string) =>
    request<AdhocRunRecord>(`/api/adhoc/runs/${runId}/judge`, { method: "POST" }),
  undoAdhocRun: (runId: string) =>
    request<AdhocRunRecord>(`/api/adhoc/runs/${runId}/undo`, { method: "POST" }),
  decideAdhocRun: (
    runId: string,
    payload: { decision: "approved" | "rejected" | "discarded"; reason?: string; notes?: string }
  ) =>
    request<AdhocRunRecord>(`/api/adhoc/runs/${runId}/decision`, {
      method: "POST",
      body: JSON.stringify(payload)
    }),

  // --- Storage (ADR-0095) ---------------------------------------------------
  getStorage: () => request<StorageReport>("/api/storage"),
  purgeStorage: (scope: StoragePurgeScope, olderThanDays?: number) =>
    request<StoragePurgeResult>("/api/storage/purge", {
      method: "POST",
      body: JSON.stringify({ scope, older_than_days: olderThanDays ?? null })
    }),

  // --- Tune your local model (spec 2026-11-08-local-model-tuning) ----------
  local: {
    getReference: () => request<LocalReference>("/api/local/reference"),
    referenceDevices: () =>
      request<LocalReferenceDevices>("/api/local/reference-devices"),

    listMachines: () => request<LocalMachine[]>("/api/local/machines"),
    createMachine: (payload: Omit<LocalMachine, "id" | "created_at">) =>
      request<LocalMachine>("/api/local/machines", {
        method: "POST",
        body: JSON.stringify(payload)
      }),
    updateMachine: (id: number, payload: Partial<Omit<LocalMachine, "id" | "created_at">>) =>
      request<LocalMachine>(`/api/local/machines/${id}`, {
        method: "PUT",
        body: JSON.stringify(payload)
      }),
    deleteMachine: (id: number) =>
      request<void>(`/api/local/machines/${id}`, { method: "DELETE" }),

    testServer: (kind: LocalServerKind, url: string) =>
      request<LocalServerTestResult>("/api/local/servers/test", {
        method: "POST",
        body: JSON.stringify({ kind, url })
      }),

    estimate: (model: LocalModelInfo, config: LocalLoadConfig, machine: MachineSpec) =>
      request<LocalMemoryEstimate>("/api/local/estimate", {
        method: "POST",
        body: JSON.stringify({ model, config, machine })
      }),

    guard: (kind: LocalServerKind, url: string) =>
      request<LocalGuardReport>("/api/local/guard", {
        method: "POST",
        body: JSON.stringify({ kind, url })
      }),

    load: (
      kind: LocalServerKind,
      url: string,
      modelId: string,
      config: LocalLoadConfig,
      acknowledgeGuard = false,
      replace = false
    ) =>
      request<LocalLoadResult>("/api/local/load", {
        method: "POST",
        body: JSON.stringify({
          kind,
          url,
          model_id: modelId,
          config,
          acknowledge_guard: acknowledgeGuard,
          replace
        })
      }),

    unload: (
      kind: LocalServerKind,
      url: string,
      modelId: string,
      acknowledgeGuard = false,
      instanceId: string | null = null,
      force = false
    ) =>
      request<void>("/api/local/unload", {
        method: "POST",
        body: JSON.stringify({
          kind,
          url,
          model_id: modelId,
          acknowledge_guard: acknowledgeGuard,
          instance_id: instanceId,
          force
        })
      }),

    startTests: (
      kind: LocalServerKind,
      url: string,
      model: LocalModelInfo,
      config: LocalLoadConfig,
      machine: MachineSpec,
      served: LocalServedConfig,
      acknowledgeGuard = false,
      machineId: number | null = null,
      estimate: LocalMemoryEstimate | null = null,
      evaluateOnly = false
    ) =>
      request<LocalTestSession>("/api/local/tests", {
        method: "POST",
        body: JSON.stringify({
          kind,
          url,
          model,
          config,
          machine,
          served,
          acknowledge_guard: acknowledgeGuard,
          machine_id: machineId,
          estimate,
          evaluate_only: evaluateOnly
        })
      }),
    getTestSession: (sessionId: string) =>
      request<LocalTestSession>(`/api/local/tests/${sessionId}`),

    listProfiles: (machineId: string, modelId: string) =>
      request<LocalTuningProfile[]>(
        `/api/local/profiles?machine_id=${encodeURIComponent(machineId)}&model_id=${encodeURIComponent(modelId)}`
      ),
    /** A machine's saved test runs, newest first, with the numbers that tell them apart. */
    history: (machineId: number, modelId?: string) =>
      request<LocalHistoryRow[]>(
        `/api/local/history?machine_id=${encodeURIComponent(machineId)}` +
          (modelId ? `&model_id=${encodeURIComponent(modelId)}` : "")
      ),
    /** Speed tests and local-model case runs, each ranked on its own terms. */
    results: () => request<LocalResults>("/api/local/results"),
    createProfile: (payload: LocalProfileCreatePayload) =>
      request<LocalTuningProfile>("/api/local/profiles", {
        method: "POST",
        body: JSON.stringify(payload)
      }),
    getProfile: (id: number) => request<LocalTuningProfile>(`/api/local/profiles/${id}`),
    updateProfile: (id: number, changes: { label?: string; recommended?: boolean; observed_memory_gb?: number | null }) =>
      request<LocalTuningProfile>(`/api/local/profiles/${id}`, {
        method: "PATCH",
        body: JSON.stringify(changes)
      }),
    deleteProfile: (id: number) =>
      request<void>(`/api/local/profiles/${id}`, { method: "DELETE" }),
    compareProfiles: (a: number, b: number) =>
      request<LocalProfileCompareResult>(
        `/api/local/profiles/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`
      ),

    /** Models to download: the curated list (empty query) or a Hugging Face search. */
    hubSearch: (query: string, machine: MachineSpec | null) =>
      request<LocalHubSearchResult>("/api/local/hub/search", {
        method: "POST",
        body: JSON.stringify({ query, machine })
      }),
    /** Ask the server to download a model; poll `getPull` for progress. */
    startPull: (kind: LocalServerKind, url: string, model: string, quantization = "") =>
      request<LocalPullStarted>("/api/local/pulls", {
        method: "POST",
        body: JSON.stringify({ kind, url, model, quantization })
      }),
    getPull: (jobId: string) => request<LocalPullJob>(`/api/local/pulls/${encodeURIComponent(jobId)}`),

    modelLoadCheck: (model: string) =>
      request<LocalModelLoadCheck>(`/api/local/model-load-check?model=${encodeURIComponent(model)}`)
  }
};
