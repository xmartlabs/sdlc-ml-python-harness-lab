import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Navigate, Route, Routes, useParams } from "react-router-dom";
import { api, SESSION_EXPIRED_EVENT } from "./api";
import { AdhocTasks } from "./pages/AdhocTasks";
import { AdhocTaskDetailPage } from "./pages/AdhocTaskDetail";
import { Storage } from "./pages/Storage";
import { ActiveNow } from "./pages/ActiveNow";
import { Library } from "./pages/Library";
import { CaseEditor } from "./components/CaseEditor";
import { CaseSkillTrial } from "./components/CaseSkillTrial";
import { Layout } from "./components/Layout";
import { RunDetailRoute } from "./components/RunDetailRoute";
import { defineMessages, useMessages } from "./i18n";
import { Audit } from "./pages/Audit";
import { Checkup } from "./pages/Checkup";
import { Cases } from "./pages/Cases";
import { Compare } from "./pages/Compare";
import { ShareComparison } from "./pages/ShareComparison";
import { Experiments } from "./pages/Experiments";
import { Findings } from "./pages/Findings";
import { Repositories } from "./pages/Repositories";
import { RepositoryDetail } from "./pages/RepositoryDetail";
import { Dashboard } from "./pages/Dashboard";
import { Guide } from "./pages/Guide";
import { AgentClis } from "./pages/AgentClis";
import { Health } from "./pages/Health";
import { HarnessByModel } from "./pages/HarnessByModel";
import { CompareModels } from "./pages/CompareModels";
import { Home } from "./pages/Home";
import { BenchmarksHub } from "./pages/hubs/BenchmarksHub";
import { HarnessHub } from "./pages/hubs/HarnessHub";
import { ModelsHub } from "./pages/hubs/ModelsHub";
import { RepoHub } from "./pages/hubs/RepoHub";
import { ResultsHub } from "./pages/hubs/ResultsHub";
import { SystemHub } from "./pages/hubs/SystemHub";
import { FlowPage } from "./pages/flows/FlowPage";
import { Improvements } from "./pages/Improvements";
import { Login } from "./pages/Login";
import { LocalModels } from "./pages/LocalModels";
import { LocalResults } from "./pages/LocalResults";
import { NewEvaluation } from "./pages/NewEvaluation";
import { Runs } from "./pages/Runs";
import { Settings } from "./pages/Settings";
import { Skills } from "./pages/Skills";
import { SubjectValidation } from "./pages/SubjectValidation";
import { applyTheme, getStoredTheme } from "./theme";
import type { ThemeMode } from "./theme";
import type {
  CaseCreatePayload,
  RetryMode,
  CaseRecord,
  RunBatchPayload,
  RunCreatePayload,
  RunRecord,
  SessionState
} from "./types";

const RacingComparison = lazy(() => import("./pages/RacingComparison").then(module => ({ default: module.RacingComparison })));
const Racing = lazy(() => import("./pages/RacingRuntime").then(module => ({ default: module.RacingRuntime })));

const MESSAGES = defineMessages({
  en: { previewMode: "Preview mode" },
  es: { previewMode: "Modo de vista previa" }
});

/** Sentinel for `apiStatus`: the health check never reached the API. Mapped to
 * text at render time (not stored translated) so a language switch updates it
 * without a refetch. */
const PREVIEW_MODE = "__preview_mode__";
// How often the run list is re-read while the tab is visible.
const RUNS_REFRESH_MS = 15_000;

const previewCase: CaseRecord = {
  case_id: "tetris-v1",
  name: "Tetris pilot case",
  type: "single_prompt",
  status: "active",
  sync_state: "imported_from_yaml",
  description: "Seeded local preview for the Tetris benchmark."
};

const previewRun: RunRecord = {
  run_id: "tetris-v1-A-001",
  state: "completed",
  command: ["uv", "run", "python", "scripts/bench_run.py", "--case", "tetris-v1"],
  score: 3,
  interventions: 1,
  failure_reason: null
};

const fallbackCases: CaseRecord[] = [previewCase];
const fallbackRuns: RunRecord[] = [previewRun];

/** Old path → new home. Nothing moved out of the app, only around inside it. */
const LEGACY_ROUTES: [string, string][] = [
  ["/experiments", "/evaluate/experiments"],
  ["/findings", "/evidence/findings"],
  ["/repositories", "/evidence/repositories"],
  ["/skills", "/evidence/skills"],
  ["/cases", "/evidence/cases"],
  ["/runs", "/advanced/runs"],
  ["/compare", "/advanced/compare"],
  ["/improvements", "/advanced/improvements"],
  ["/dashboard", "/advanced/benchmarks"],
  ["/health", "/system/health"],
  ["/guide", "/system/guide"],
  ["/settings", "/system/settings"]
];

/** `/runs/:runId` carries an id, so it cannot be a static redirect. */
function LegacyRunRedirect() {
  const { runId } = useParams();
  return <Navigate replace to={`/advanced/runs/${runId ?? ""}`} />;
}

export default function App() {
  const [cases, setCases] = useState<CaseRecord[]>(fallbackCases);
  const [runs, setRuns] = useState<RunRecord[]>(fallbackRuns);
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(previewCase.case_id);
  const [apiStatus, setApiStatus] = useState(PREVIEW_MODE);
  const [theme, setTheme] = useState<ThemeMode>(() => getStoredTheme());
  // `null` while the session probe is in flight, so the app never flashes the
  // login form at an already-authenticated operator.
  const [session, setSession] = useState<SessionState | null>(null);
  const m = useMessages(MESSAGES);

  useEffect(() => {
    applyTheme(theme);
  }, [theme]);

  useEffect(() => {
    let active = true;

    api
      .readSession()
      .then((state) => {
        if (active) {
          setSession(state);
        }
      })
      .catch(() => {
        // API unreachable: fall back to preview mode rather than a dead form.
        if (active) {
          setSession({ authenticated: true, auth_enabled: false });
        }
      });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const expire = () => setSession({ authenticated: false, auth_enabled: true });
    window.addEventListener(SESSION_EXPIRED_EVENT, expire);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, expire);
  }, []);

  useEffect(() => {
    let active = true;
    if (session === null || !session.authenticated) {
      return () => {
        active = false;
      };
    }

    Promise.allSettled([api.health(), api.listCases(), api.listRuns()]).then(
      ([healthResult, casesResult, runsResult]) => {
        if (!active) {
          return;
        }

        if (healthResult.status === "fulfilled") {
          setApiStatus(healthResult.value.status);
        }

        if (casesResult.status === "fulfilled" && casesResult.value.length > 0) {
          setCases(casesResult.value);
          setSelectedCaseId((current) => current ?? casesResult.value[0]?.case_id ?? null);
        }

        if (runsResult.status === "fulfilled" && runsResult.value.length > 0) {
          setRuns(runsResult.value);
        }

        if (
          healthResult.status === "rejected" &&
          casesResult.status === "rejected" &&
          runsResult.status === "rejected"
        ) {
          setApiStatus(PREVIEW_MODE);
        }
      }
    );

    return () => {
      active = false;
    };
  }, [session]);

  // Runs are also created outside this page — `make prune`, `make ladder`,
  // another tab — and the list above is read once. Re-read it while the tab is
  // visible, or a whole CLI-launched experiment stays invisible until a reload.
  useEffect(() => {
    if (session === null || !session.authenticated) {
      return undefined;
    }
    const refresh = () => {
      if (document.visibilityState !== "visible") {
        return;
      }
      api
        .listRuns()
        .then((latest) => setRuns(latest))
        .catch(() => undefined);
    };
    const timer = window.setInterval(refresh, RUNS_REFRESH_MS);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [session]);

  const selectedCase = useMemo(
    () => cases.find((item) => item.case_id === selectedCaseId) ?? cases[0] ?? null,
    [cases, selectedCaseId]
  );

  const seedTetris = () => {
    void api
      .seedBenchmarks()
      .then((seeded) => {
        const ids = new Set(seeded.map((item) => item.case_id));
        setCases((current) => [...seeded, ...current.filter((item) => !ids.has(item.case_id))]);
        setSelectedCaseId(seeded[0]?.case_id ?? "");
      })
      .catch(() => {
        setCases((current) => [previewCase, ...current.filter((item) => item.case_id !== previewCase.case_id)]);
        setSelectedCaseId(previewCase.case_id);
      });
  };

  const createCase = async (payload: CaseCreatePayload) => {
    const created = await api.createCase(payload);
    setCases((current) => [created, ...current.filter((item) => item.case_id !== created.case_id)]);
    setSelectedCaseId(created.case_id);
    return created;
  };

  const upsertCase = (item: CaseRecord) => {
    setCases((current) => [item, ...current.filter((row) => row.case_id !== item.case_id)]);
    setSelectedCaseId(item.case_id);
  };

  const removeCase = (caseId: string) => {
    setCases((current) => current.filter((row) => row.case_id !== caseId));
    setSelectedCaseId((current) => (current === caseId ? null : current));
  };

  const importSwebench = async (instanceId: string) => {
    const imported = await api.importSwebench(instanceId);
    setCases((current) => [imported, ...current.filter((item) => item.case_id !== imported.case_id)]);
    setSelectedCaseId(imported.case_id);
    return imported;
  };

  const importSwebenchPro = async (instanceId: string) => {
    const imported = await api.importSwebenchPro(instanceId);
    setCases((current) => [imported, ...current.filter((item) => item.case_id !== imported.case_id)]);
    setSelectedCaseId(imported.case_id);
    return imported;
  };

  const createRun = async (payload: RunCreatePayload) => {
    const created = await api.createRun(payload);
    setRuns((current) => [created, ...current.filter((item) => item.run_id !== created.run_id)]);
    return created;
  };

  /**
   * Queue a whole cross-product, then re-read the list.
   *
   * Unlike `createRun` this does not splice the new rows in from the response:
   * a batch returns ids only, and a batch large enough to be worth the feature
   * is large enough that a refetch is cheaper than N optimistic inserts.
   */
  const createRunBatch = async (payload: RunBatchPayload) => {
    const result = await api.createRunBatch(payload);
    setRuns(await api.listRuns());
    return result;
  };

  const updateRun = (updated: RunRecord) => {
    setRuns((current) =>
      current.map((run) => (run.run_id === updated.run_id ? updated : run))
    );
  };

  const cancelRun = async (runId: string) => {
    const updated = await api.cancelRun(runId);
    updateRun(updated);
    return updated;
  };

  const reloadRun = async (runId: string) => {
    updateRun(await api.getRun(runId));
  };

  const retryRun = async (runId: string, mode?: RetryMode) => {
    const updated = await api.retryRun(runId, mode);
    updateRun(updated);
    return updated;
  };

  const scoreRun = async (runId: string, score: number, interventions: number, notes: string) => {
    const updated = await api.scoreRun(runId, score, interventions, notes);
    updateRun(updated);
    return updated;
  };

  const cloneRun = async (runId: string) => {
    const created = await api.cloneRun(runId);
    setRuns((current) => [created, ...current.filter((run) => run.run_id !== created.run_id)]);
    return created;
  };

  const continueRun = async (
    runId: string,
    prompt: string,
    maxSteps?: number,
    executorModel?: string,
    harness?: string,
    executorEffort?: string
  ) => {
    const created = await api.continueRun(runId, prompt, maxSteps, executorModel, harness, executorEffort);
    setRuns((current) => [created, ...current.filter((run) => run.run_id !== created.run_id)]);
    return created;
  };

  const deleteRun = async (runId: string, force = false) => {
    await api.deleteRun(runId, force);
    setRuns((current) => current.filter((run) => run.run_id !== runId));
  };

  if (session === null) {
    return null;
  }

  if (!session.authenticated) {
    return (
      <Login
        onAuthenticated={() => setSession({ authenticated: true, auth_enabled: true })}
      />
    );
  }

  return (
    <Routes>
      <Route
        element={
          <Layout
            authEnabled={session.auth_enabled}
            onLogout={() => {
              void api.logout().then(() => setSession({ authenticated: false, auth_enabled: true }));
            }}
            onUpdateRun={updateRun}
            runs={runs}
          />
        }
      >
        <Route element={<Home />} path="/" />
        <Route element={<Suspense fallback={<p>Loading comparison…</p>}><RacingComparison /></Suspense>} path="/gameplay/racing/comparison" />
        <Route element={<Suspense fallback={<p>Loading time trial…</p>}><Racing /></Suspense>} path="/gameplay/racing" />
        {/* Capability hubs (ADR-0090): each links to screens that keep their routes. */}
        <Route element={<ModelsHub />} path="/models" />
        <Route element={<HarnessHub />} path="/harness" />
        <Route element={<BenchmarksHub />} path="/benchmarks" />
        <Route element={<RepoHub />} path="/your-repo" />
        <Route element={<ResultsHub />} path="/results" />
        <Route element={<SystemHub />} path="/system" />
        {/* Ad hoc tasks (ADR-0095): run the lab against a real folder on this machine. */}
        <Route element={<AdhocTasks />} path="/adhoc" />
        <Route element={<AdhocTaskDetailPage />} path="/adhoc/:taskId" />
        <Route element={<Storage />} path="/system/storage" />
        <Route element={<ActiveNow />} path="/system/active" />
        {/* The library (ADR-0112): runs kept out of the purges. */}
        <Route element={<Library />} path="/library" />
        {/* Guided flows (ADR-0093): one question per step, a live diagram beside it. */}
        <Route element={<FlowPage />} path="/flows/:flow" />
        <Route element={<NewEvaluation />} path="/evaluate/new" />
        <Route element={<Audit />} path="/evaluate/audit" />
        <Route element={<Checkup />} path="/evaluate/checkup" />
        <Route element={<Checkup />} path="/evaluate/checkup/:targetId" />
        <Route element={<SubjectValidation />} path="/evaluate/subject" />
        <Route element={<HarnessByModel />} path="/evaluate/harness-by-model" />
        <Route element={<CompareModels />} path="/evaluate/compare-models" />
        <Route element={<Experiments />} path="/evaluate/experiments" />
        <Route element={<Findings />} path="/evidence/findings" />
        <Route element={<Repositories />} path="/evidence/repositories" />
        <Route element={<RepositoryDetail />} path="/evidence/repositories/:targetId" />
        <Route element={<Skills />} path="/evidence/skills" />
        <Route element={<LocalModels />} path="/local/tune" />
        <Route element={<LocalResults />} path="/local/results" />
        <Route
          element={
            <>
              <Cases
                cases={cases.length > 0 ? cases : [previewCase]}
                onCreateCase={createCase}
                onImportSwebench={importSwebench}
                onImportSwebenchPro={importSwebenchPro}
                onSeedTetris={seedTetris}
                onSelectCase={setSelectedCaseId}
                selectedCaseId={selectedCaseId}
              />
              {selectedCase !== null ? (
                <>
                  <CaseEditor
                    caseRecord={selectedCase}
                    key={selectedCase.case_id}
                    onCloned={upsertCase}
                    onDeleted={removeCase}
                    onSaved={upsertCase}
                  />
                  {/* Try the case's skill, improve it, or bring yours (ADR-0091). */}
                  <CaseSkillTrial caseRecord={selectedCase} key={`trial-${selectedCase.case_id}`} />
                </>
              ) : null}
            </>
          }
          path="/evidence/cases"
        />
        <Route
          element={
            <Runs
              cases={cases}
              onCancelRun={cancelRun}
              onCloneRun={cloneRun}
              onCreateRun={createRun}
              onCreateRunBatch={createRunBatch}
              onDeleteRun={deleteRun}
              runs={runs}
            />
          }
          path="/advanced/runs"
        />
        <Route
          element={
            <RunDetailRoute
              onCancelRun={cancelRun}
              onContinueRun={continueRun}
              onReloadRun={reloadRun}
              onRetryRun={retryRun}
              onScoreRun={scoreRun}
              runs={runs}
            />
          }
          path="/advanced/runs/:runId"
        />
        <Route element={<Compare runs={runs} />} path="/advanced/compare" />
        <Route element={<ShareComparison />} path="/advanced/compare/share" />
        <Route
          element={
            <Dashboard
              apiStatus={apiStatus === PREVIEW_MODE ? m.previewMode : apiStatus}
              cases={cases}
              runs={runs}
            />
          }
          path="/advanced/benchmarks"
        />
        <Route element={<Improvements />} path="/advanced/improvements" />
        <Route element={<Health />} path="/system/health" />
        <Route element={<AgentClis />} path="/system/agent-clis" />
        <Route element={<Guide />} path="/system/guide" />
        <Route
          element={<Settings onThemeChange={setTheme} theme={theme} />}
          path="/system/settings"
        />
        {/* The flat routes the app shipped with. Kept as redirects rather than
            deleted: a bookmark or a link in an ADR should not break because the
            navigation was regrouped. */}
        {LEGACY_ROUTES.map(([from, to]) => (
          <Route element={<Navigate replace to={to} />} key={from} path={from} />
        ))}
        <Route
          element={<LegacyRunRedirect />}
          path="/runs/:runId"
        />
        <Route element={<Navigate replace to="/" />} path="*" />
      </Route>
    </Routes>
  );
}
