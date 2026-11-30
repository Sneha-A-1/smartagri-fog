import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, type Experiment, type Job, type LitEntry } from "./client";

async function unwrap<T>(p: Promise<{ data?: T; error?: unknown }>): Promise<T> {
  const { data, error } = await p;
  if (error !== undefined) throw new Error(errorMessage(error));
  return data as T;
}

export const useHealth = () =>
  useQuery({ queryKey: ["health"], queryFn: () => unwrap(api.GET("/api/health")), refetchInterval: 15000 });

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: () => unwrap(api.GET("/api/auth/me")) });

export const useSystemInfo = () =>
  useQuery({ queryKey: ["system-info"], queryFn: () => unwrap(api.GET("/api/system/info")) });

export const usePlugins = () => useQuery({ queryKey: ["plugins"], queryFn: () => unwrap(api.GET("/api/plugins")) });

export const usePlugin = (id: string) =>
  useQuery({
    queryKey: ["plugin", id],
    queryFn: () => unwrap(api.GET("/api/plugins/{plugin_id}", { params: { path: { plugin_id: id } } })),
  });

export const useJobs = () =>
  useQuery({ queryKey: ["jobs"], queryFn: () => unwrap(api.GET("/api/jobs", { params: { query: { limit: 100 } } })) });

export const useJob = (id: string) =>
  useQuery({
    queryKey: ["job", id],
    enabled: !!id,
    queryFn: () => unwrap(api.GET("/api/jobs/{job_id}", { params: { path: { job_id: id } } })),
  });

export const useJobResult = (id: string, enabled: boolean) =>
  useQuery({
    queryKey: ["job-result", id],
    enabled,
    queryFn: () => unwrap(api.GET("/api/jobs/{job_id}/result", { params: { path: { job_id: id } } })),
  });

export function useStartJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { plugin_id: string; params: Record<string, unknown>; project_id?: string | null }) =>
      unwrap(api.POST("/api/jobs", { body })),
    onSuccess: (job: Job) => {
      qc.setQueryData<Job[]>(["jobs"], (old) => [job, ...(old ?? [])]);
    },
  });
}

export function useCancelJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.POST("/api/jobs/{job_id}/cancel", { params: { path: { job_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs"] }),
  });
}

export const useProjects = () =>
  useQuery({ queryKey: ["projects"], queryFn: () => unwrap(api.GET("/api/projects")) });

export function useCreateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; description: string; default_seed: number }) =>
      unwrap(api.POST("/api/projects", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects"] }),
  });
}

export function useDeleteProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/api/projects/{project_id}", { params: { path: { project_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects"] }),
  });
}

export const useUsers = (enabled: boolean) =>
  useQuery({ queryKey: ["users"], enabled, queryFn: () => unwrap(api.GET("/api/users")) });

export function useCreateUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; display_name: string; password: string; roles: string[] }) =>
      unwrap(api.POST("/api/users", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["users"] }),
  });
}

export const useServerSettings = () =>
  useQuery({ queryKey: ["settings"], queryFn: () => unwrap(api.GET("/api/settings/me")) });

export function useSaveServerSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (values: Record<string, unknown>) => unwrap(api.PUT("/api/settings/me", { body: { values } })),
    onSuccess: (data) => qc.setQueryData(["settings"], data),
  });
}

// --- experiments -------------------------------------------------------------------------------

const ACTIVE = new Set(["queued", "running"]);

export const useExperimentSchema = () =>
  useQuery({ queryKey: ["experiment-schema"], queryFn: () => unwrap(api.GET("/api/experiments/schema")), staleTime: Infinity });

export const useExperiments = () =>
  useQuery({
    queryKey: ["experiments"],
    queryFn: () => unwrap(api.GET("/api/experiments")),
    refetchInterval: (q) => (q.state.data?.some((e) => ACTIVE.has(e.status)) ? 2000 : false),
  });

export const useExperiment = (id: string) =>
  useQuery({
    queryKey: ["experiment", id],
    enabled: Boolean(id),
    queryFn: () => unwrap(api.GET("/api/experiments/{exp_id}", { params: { path: { exp_id: id } } })),
    refetchInterval: (q) => (q.state.data && ACTIVE.has(q.state.data.status) ? 1500 : false),
  });

export const useExperimentResult = (id: string, enabled: boolean, jobId: string | null | undefined) =>
  useQuery({
    queryKey: ["experiment-result", id, jobId],
    enabled,
    staleTime: Infinity,
    queryFn: () => unwrap(api.GET("/api/experiments/{exp_id}/result", { params: { path: { exp_id: id } } })),
  });

function useExperimentMutation<T>(fn: (arg: T) => Promise<Experiment>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (exp) => {
      qc.setQueryData(["experiment", exp.id], exp);
      qc.invalidateQueries({ queryKey: ["experiments"] });
    },
  });
}

export const useCreateExperiment = () =>
  useExperimentMutation((body: { spec: Record<string, unknown>; project_id?: string | null }) =>
    unwrap(api.POST("/api/experiments", { body })),
  );

export const useUpdateExperiment = () =>
  useExperimentMutation(({ id, spec }: { id: string; spec: Record<string, unknown> }) =>
    unwrap(api.PUT("/api/experiments/{exp_id}", { params: { path: { exp_id: id } }, body: { spec } })),
  );

export const useRunExperiment = () =>
  useExperimentMutation((id: string) =>
    unwrap(api.POST("/api/experiments/{exp_id}/run", { params: { path: { exp_id: id } } })),
  );

export const useCancelExperiment = () =>
  useExperimentMutation((id: string) =>
    unwrap(api.POST("/api/experiments/{exp_id}/cancel", { params: { path: { exp_id: id } } })),
  );

export const useDuplicateExperiment = () =>
  useExperimentMutation((id: string) =>
    unwrap(api.POST("/api/experiments/{exp_id}/duplicate", { params: { path: { exp_id: id } } })),
  );

export function useDeleteExperiment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/api/experiments/{exp_id}", { params: { path: { exp_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["experiments"] }),
  });
}

// --- designed topologies and workloads ---------------------------------------------------------

export const useDesignPresets = () =>
  useQuery({ queryKey: ["design-presets"], queryFn: () => unwrap(api.GET("/api/topologies/presets")), staleTime: Infinity });

export const useTopologies = () => useQuery({ queryKey: ["topologies"], queryFn: () => unwrap(api.GET("/api/topologies")) });

export const useTopology = (id: string) =>
  useQuery({
    queryKey: ["topology", id],
    enabled: Boolean(id),
    queryFn: () => unwrap(api.GET("/api/topologies/{topo_id}", { params: { path: { topo_id: id } } })),
  });

type TopologyBody = { name: string; description: string; topology: Record<string, unknown>; layout: Record<string, unknown>; project_id?: string | null };

export function useSaveTopology() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: TopologyBody }) =>
      id
        ? unwrap(api.PUT("/api/topologies/{topo_id}", { params: { path: { topo_id: id } }, body }))
        : unwrap(api.POST("/api/topologies", { body })),
    onSuccess: (row) => {
      qc.setQueryData(["topology", row.id], row);
      qc.invalidateQueries({ queryKey: ["topologies"] });
    },
  });
}

export function useDuplicateTopology() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.POST("/api/topologies/{topo_id}/duplicate", { params: { path: { topo_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["topologies"] }),
  });
}

export function useDeleteTopology() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/topologies/{topo_id}", { params: { path: { topo_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["topologies"] }),
  });
}

export const generateTopology = (params: Record<string, unknown>) =>
  unwrap(api.POST("/api/topologies/generate", { body: params as never }));

export const validateTopology = (topology: Record<string, unknown>) =>
  unwrap(api.POST("/api/topologies/validate", { body: { topology } }));

export const useWorkloadTemplate = () =>
  useQuery({ queryKey: ["workload-template"], queryFn: () => unwrap(api.GET("/api/workloads/template")), staleTime: Infinity });

export const useWorkloads = () => useQuery({ queryKey: ["workloads"], queryFn: () => unwrap(api.GET("/api/workloads")) });

export const useWorkload = (id: string) =>
  useQuery({
    queryKey: ["workload", id],
    enabled: Boolean(id),
    queryFn: () => unwrap(api.GET("/api/workloads/{wl_id}", { params: { path: { wl_id: id } } })),
  });

type WorkloadBody = { name: string; description: string; spec: Record<string, unknown>; project_id?: string | null };

export function useSaveWorkload() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: WorkloadBody }) =>
      id
        ? unwrap(api.PUT("/api/workloads/{wl_id}", { params: { path: { wl_id: id } }, body }))
        : unwrap(api.POST("/api/workloads", { body })),
    onSuccess: (row) => {
      qc.setQueryData(["workload", row.id], row);
      qc.invalidateQueries({ queryKey: ["workloads"] });
    },
  });
}

export function useDeleteWorkload() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/workloads/{wl_id}", { params: { path: { wl_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["workloads"] }),
  });
}

export const previewWorkload = (spec: Record<string, unknown>, topology?: Record<string, unknown> | null) =>
  unwrap(api.POST("/api/workloads/preview", { body: { spec, topology: topology ?? null } }));

export function useStartSimulation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { topology_id: string; workload_id: string; placement: string; discipline: string; seed: number; settings: Record<string, unknown>; project_id?: string | null }) =>
      unwrap(api.POST("/api/simulations", { body: body as never })),
    onSuccess: (job: Job) => qc.setQueryData<Job[]>(["jobs"], (old) => [job, ...(old ?? [])]),
  });
}

export const fetchTopology = (id: string) =>
  unwrap(api.GET("/api/topologies/{topo_id}", { params: { path: { topo_id: id } } }));
export const fetchWorkload = (id: string) => unwrap(api.GET("/api/workloads/{wl_id}", { params: { path: { wl_id: id } } }));

// --- literature ----------------------------------------------------------------------------------

export const useLiterature = () => useQuery({ queryKey: ["literature"], queryFn: () => unwrap(api.GET("/api/literature")) });

export const useLitVocabulary = () =>
  useQuery({ queryKey: ["literature-vocabulary"], queryFn: () => unwrap(api.GET("/api/literature/vocabulary")) });

export const useLitPrisma = () =>
  useQuery({ queryKey: ["literature-prisma"], queryFn: () => unwrap(api.GET("/api/literature/prisma")) });

export const useLitMatrix = (rows: string, cols: string, stage: string) =>
  useQuery({
    queryKey: ["literature-matrix", rows, cols, stage],
    queryFn: () => unwrap(api.GET("/api/literature/matrix", { params: { query: { rows: rows as never, cols: cols as never, stage } } })),
  });

function invalidateLiterature(qc: ReturnType<typeof useQueryClient>) {
  for (const key of ["literature", "literature-prisma", "literature-matrix", "literature-vocabulary"])
    qc.invalidateQueries({ queryKey: [key] });
}

export function useUpdateLit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Record<string, unknown> }) =>
      unwrap(api.PATCH("/api/literature/{entry_id}", { params: { path: { entry_id: id } }, body: patch as never })),
    onSuccess: (row) => {
      qc.setQueryData<LitEntry[]>(["literature"], (old) => old?.map((e) => (e.id === row.id ? row : e)));
      invalidateLiterature(qc);
    },
  });
}

export function useCreateLit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { title: string; authors: string; year: number | null; venue: string; doi: string }) =>
      unwrap(api.POST("/api/literature", { body: { url: "", abstract: "", bibtex_key: "", ...body } })),
    onSuccess: () => invalidateLiterature(qc),
  });
}

export function useDeleteLit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/literature/{entry_id}", { params: { path: { entry_id: id } } })),
    onSuccess: () => invalidateLiterature(qc),
  });
}

export function useImportLit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ file, source }: { file: File; source: string }) => {
      const form = new FormData();
      form.append("file", file);
      form.append("source", source);
      return unwrap(api.POST("/api/literature/import", { body: form as never, bodySerializer: (b) => b as unknown as FormData }));
    },
    onSuccess: () => invalidateLiterature(qc),
  });
}

// --- farms, weather and irrigation ---------------------------------------------------------------

export type WeatherSource = "open_meteo" | "csv" | "synthetic";

export const useAgroPresets = () =>
  useQuery({ queryKey: ["agro-presets"], staleTime: Infinity, queryFn: () => unwrap(api.GET("/api/agro/presets")) });

export const useFarms = () => useQuery({ queryKey: ["farms"], queryFn: () => unwrap(api.GET("/api/farms")) });

export const useFarm = (id: string) =>
  useQuery({
    queryKey: ["farm", id],
    enabled: Boolean(id),
    queryFn: () => unwrap(api.GET("/api/farms/{farm_id}", { params: { path: { farm_id: id } } })),
  });

function invalidateFarms(qc: ReturnType<typeof useQueryClient>) {
  for (const key of ["farms", "farm", "water-balance"]) qc.invalidateQueries({ queryKey: [key] });
}

export function useCreateFarm() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: FarmBody) => unwrap(api.POST("/api/farms", { body: { description: "", region: "", ...body } })),
    onSuccess: () => invalidateFarms(qc),
  });
}

export type FarmBody = { name: string; latitude: number; longitude: number; elevation_m: number; region?: string; description?: string; project_id?: string | null };

export function useUpdateFarm() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Partial<FarmBody> }) =>
      unwrap(api.PATCH("/api/farms/{farm_id}", { params: { path: { farm_id: id } }, body: patch })),
    onSuccess: () => invalidateFarms(qc),
  });
}

export function useDeleteFarm() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/farms/{farm_id}", { params: { path: { farm_id: id } } })),
    onSuccess: () => invalidateFarms(qc),
  });
}

export function useCreateField() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ farmId, body }: { farmId: string; body: Record<string, unknown> }) =>
      unwrap(api.POST("/api/farms/{farm_id}/fields", { params: { path: { farm_id: farmId } }, body: body as never })),
    onSuccess: () => invalidateFarms(qc),
  });
}

export function useUpdateField() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Record<string, unknown> }) =>
      unwrap(api.PATCH("/api/fields/{field_id}", { params: { path: { field_id: id } }, body: patch as never })),
    onSuccess: () => invalidateFarms(qc),
  });
}

export function useDeleteField() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/fields/{field_id}", { params: { path: { field_id: id } } })),
    onSuccess: () => invalidateFarms(qc),
  });
}

export const useFarmWeather = (farmId: string, source: WeatherSource, start?: string, end?: string) =>
  useQuery({
    queryKey: ["weather", farmId, source, start, end],
    enabled: Boolean(farmId),
    retry: false,
    queryFn: () =>
      unwrap(api.GET("/api/farms/{farm_id}/weather", { params: { path: { farm_id: farmId }, query: { source, start, end } } })),
  });

export function useImportWeatherCsv() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ farmId, file }: { farmId: string; file: File }) => {
      const form = new FormData();
      form.append("file", file);
      return unwrap(
        api.POST("/api/farms/{farm_id}/weather/csv", {
          params: { path: { farm_id: farmId } },
          body: form as never,
          bodySerializer: (b) => b as unknown as FormData,
        }),
      );
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["weather"] });
      qc.invalidateQueries({ queryKey: ["water-balance"] });
    },
  });
}

export const useWaterBalance = (fieldId: string, source: WeatherSource, useSensors = false, trigger?: number) =>
  useQuery({
    queryKey: ["water-balance", fieldId, source, useSensors, trigger],
    enabled: Boolean(fieldId),
    retry: false,
    queryFn: () =>
      unwrap(
        api.GET("/api/fields/{field_id}/water-balance", {
          params: { path: { field_id: fieldId }, query: { source, trigger, use_sensors: useSensors } },
        }),
      ),
  });

export const placeSearch = (q: string) => unwrap(api.GET("/api/geo/search", { params: { query: { q } } }));
export const elevationAt = (latitude: number, longitude: number) =>
  unwrap(api.GET("/api/geo/elevation", { params: { query: { latitude, longitude } } }));

// --- devices and digital twin --------------------------------------------------------------------

export const useDeviceKinds = () =>
  useQuery({ queryKey: ["device-kinds"], staleTime: Infinity, queryFn: () => unwrap(api.GET("/api/devices/kinds")) });

export const useDevices = (farmId?: string) =>
  useQuery({
    queryKey: ["devices", farmId],
    refetchInterval: 60_000,
    retry: false,
    queryFn: () => unwrap(api.GET("/api/devices", { params: { query: { farm_id: farmId } } })),
  });

function invalidateDevices(qc: ReturnType<typeof useQueryClient>) {
  for (const key of ["devices", "readings", "twin", "water-balance", "security"]) qc.invalidateQueries({ queryKey: [key] });
}

export function useCreateDevice() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ farmId, body }: { farmId: string; body: Record<string, unknown> }) =>
      unwrap(api.POST("/api/farms/{farm_id}/devices", { params: { path: { farm_id: farmId } }, body: body as never })),
    onSuccess: () => invalidateDevices(qc),
  });
}

export function useUpdateDevice() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Record<string, unknown> }) =>
      unwrap(api.PATCH("/api/devices/{device_id}", { params: { path: { device_id: id } }, body: patch as never })),
    onSuccess: () => invalidateDevices(qc),
  });
}

export function useDeleteDevice() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/devices/{device_id}", { params: { path: { device_id: id } } })),
    onSuccess: () => invalidateDevices(qc),
  });
}

export function useResetDeviceToken() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.POST("/api/devices/{device_id}/token", { params: { path: { device_id: id } } })),
    onSuccess: () => invalidateDevices(qc),
  });
}

export const useReadings = (deviceId: string, metric: string, days = 14) =>
  useQuery({
    queryKey: ["readings", deviceId, metric, days],
    enabled: Boolean(deviceId && metric),
    refetchInterval: 60_000,
    queryFn: () =>
      unwrap(
        api.GET("/api/devices/{device_id}/readings", {
          params: {
            path: { device_id: deviceId },
            query: { metric, start: new Date(Date.now() - days * 864e5).toISOString(), max_points: 600 },
          },
        }),
      ),
  });

export const useTwin = (source: WeatherSource, useSensors: boolean) =>
  useQuery({
    queryKey: ["twin", source, useSensors],
    refetchInterval: 60_000,
    retry: false,
    queryFn: () => unwrap(api.GET("/api/twin", { params: { query: { source, use_sensors: useSensors } } })),
  });

// --- data retrieval framework --------------------------------------------------------------------

export function useRunRetrieval() {
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => unwrap(api.POST("/api/retrieval/run", { body: body as never })),
  });
}

// --- datasets ------------------------------------------------------------------------------------

export const useDatasets = () => useQuery({ queryKey: ["datasets"], queryFn: () => unwrap(api.GET("/api/datasets")) });

export const useDataset = (id: string) =>
  useQuery({
    queryKey: ["dataset", id],
    enabled: Boolean(id),
    queryFn: () => unwrap(api.GET("/api/datasets/{dataset_id}", { params: { path: { dataset_id: id } } })),
  });

export const useDatasetMetrics = () =>
  useQuery({ queryKey: ["dataset-metrics"], staleTime: Infinity, queryFn: () => unwrap(api.GET("/api/datasets/metrics")) });

export const useDatasetPreview = (id: string, offset: number) =>
  useQuery({
    queryKey: ["dataset-preview", id, offset],
    enabled: Boolean(id),
    queryFn: () =>
      unwrap(api.GET("/api/datasets/{dataset_id}/preview", { params: { path: { dataset_id: id }, query: { offset, limit: 25 } } })),
  });

export const useDatasetValidation = (id: string, version: string) =>
  useQuery({
    queryKey: ["dataset-validation", id, version],
    enabled: Boolean(id),
    retry: false,
    queryFn: () => unwrap(api.GET("/api/datasets/{dataset_id}/validation", { params: { path: { dataset_id: id } } })),
  });

function invalidateDatasets(qc: ReturnType<typeof useQueryClient>) {
  for (const key of ["datasets", "dataset", "dataset-preview", "dataset-validation"]) qc.invalidateQueries({ queryKey: [key] });
}

export function useUploadDataset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ file, origin, name, source_note }: { file: File; origin: string; name: string; source_note: string }) => {
      const form = new FormData();
      form.append("file", file);
      form.append("origin", origin);
      form.append("name", name);
      form.append("source_note", source_note);
      return unwrap(api.POST("/api/datasets", { body: form as never, bodySerializer: (b) => b as unknown as FormData }));
    },
    onSuccess: () => invalidateDatasets(qc),
  });
}

export function useUpdateDataset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Record<string, unknown> }) =>
      unwrap(api.PATCH("/api/datasets/{dataset_id}", { params: { path: { dataset_id: id } }, body: patch as never })),
    onSuccess: () => invalidateDatasets(qc),
  });
}

export function useDeleteDataset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/datasets/{dataset_id}", { params: { path: { dataset_id: id } } })),
    onSuccess: () => invalidateDatasets(qc),
  });
}

export type ReportListItem = {
  job_id: string;
  plugin_id: string;
  plugin_name: string;
  kind: string;
  title: string;
  dedicated_layout: boolean;
  data_origin: string | null;
  created_at: string | null;
  finished_at: string | null;
};

export type ReportPreview = {
  job_id: string;
  plugin_id: string;
  kind: string;
  title: string;
  subtitle: string;
  data_origin: string;
  summary: string[];
  caveats: string[];
  tables: { key: string; caption: string; columns: string[]; numeric: boolean[]; rows: string[][]; notes: string; highlight_row: number | null }[];
  figures: { key: string; caption: string }[];
  formats: string[];
};

export const useReports = () =>
  useQuery({ queryKey: ["reports"], queryFn: async () => (await unwrap(api.GET("/api/reports"))) as unknown as ReportListItem[] });

export const useReportPreview = (jobId: string) =>
  useQuery({
    queryKey: ["report-preview", jobId],
    enabled: !!jobId,
    queryFn: async () =>
      (await unwrap(api.GET("/api/reports/{job_id}/preview", { params: { path: { job_id: jobId } } }))) as unknown as ReportPreview,
  });

// --- ML lab: saved model versions -------------------------------------------------------------------------

export const useMlModels = () => useQuery({ queryKey: ["ml-models"], queryFn: () => unwrap(api.GET("/api/ml/models")) });

export function useSaveMlModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { job_id: string; model_key: string; name: string; description?: string }) =>
      unwrap(api.POST("/api/ml/models", { body: { description: "", ...body } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ml-models"] }),
  });
}

export function useDeleteMlModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/ml/models/{model_id}", { params: { path: { model_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ml-models"] }),
  });
}

export const usePredict = () =>
  useMutation({
    mutationFn: ({ id, rows }: { id: string; rows: Record<string, unknown>[] }) =>
      unwrap(api.POST("/api/ml/models/{model_id}/predict", { params: { path: { model_id: id } }, body: { rows } })),
  });

export const usePredictFile = () =>
  useMutation({
    mutationFn: ({ id, file }: { id: string; file: File }) => {
      const form = new FormData();
      form.append("file", file);
      return unwrap(
        api.POST("/api/ml/models/{model_id}/predict-file", {
          params: { path: { model_id: id } },
          body: form as never,
          bodySerializer: (b) => b as unknown as FormData,
        }),
      );
    },
  });

// --- crop health: leaf-image collections and diagnosis ----------------------------------------------------

export const useImageDatasets = () =>
  useQuery({ queryKey: ["image-datasets"], queryFn: () => unwrap(api.GET("/api/image-datasets")) });

export const useImageExamples = (id: string) =>
  useQuery({
    queryKey: ["image-datasets", id, "examples"],
    queryFn: () => unwrap(api.GET("/api/image-datasets/{image_dataset_id}/examples", { params: { path: { image_dataset_id: id }, query: { per_class: 4 } } })),
    enabled: !!id,
    staleTime: Infinity,
  });

export function useUploadImageDataset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ file, origin, name, source_note }: { file: File; origin: string; name: string; source_note: string }) => {
      const form = new FormData();
      form.append("file", file);
      form.append("origin", origin);
      form.append("name", name);
      form.append("source_note", source_note);
      return unwrap(api.POST("/api/image-datasets", { body: form as never, bodySerializer: (b) => b as unknown as FormData }));
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["image-datasets"] }),
  });
}

export function useUpdateImageDataset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Record<string, unknown> }) =>
      unwrap(api.PATCH("/api/image-datasets/{image_dataset_id}", { params: { path: { image_dataset_id: id } }, body: patch as never })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["image-datasets"] }),
  });
}

export function useDeleteImageDataset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/image-datasets/{image_dataset_id}", { params: { path: { image_dataset_id: id } } })),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["image-datasets"] });
      qc.invalidateQueries({ queryKey: ["ml-models"] });
    },
  });
}

export const useDiagnose = () =>
  useMutation({
    mutationFn: ({ id, files }: { id: string; files: File[] }) => {
      const form = new FormData();
      for (const f of files) form.append("files", f);
      return unwrap(
        api.POST("/api/ml/models/{model_id}/diagnose", {
          params: { path: { model_id: id } },
          body: form as never,
          bodySerializer: (b) => b as unknown as FormData,
        }),
      );
    },
  });

export const useExplain = () =>
  useMutation({
    mutationFn: ({ id, row, cls }: { id: string; row: Record<string, unknown>; cls?: string }) =>
      unwrap(api.POST("/api/ml/models/{model_id}/explain", { params: { path: { model_id: id } }, body: { row, class: cls ?? null } as never })),
  });

// --- satellite scenes (remote sensing) --------------------------------------------------------------

export const useScenes = (farmId?: string) =>
  useQuery({
    queryKey: ["satellite-scenes", farmId ?? ""],
    queryFn: () => unwrap(api.GET("/api/satellite-scenes", { params: { query: farmId ? { farm_id: farmId } : {} } })),
  });

export const useScenePreview = (id: string) =>
  useQuery({
    queryKey: ["satellite-scenes", "preview", id],
    enabled: !!id,
    staleTime: Infinity,
    queryFn: () => unwrap(api.GET("/api/satellite-scenes/{scene_id}/preview", { params: { path: { scene_id: id } } })),
  });

function invalidateScenes(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ["satellite-scenes"] });
  qc.invalidateQueries({ queryKey: ["farms"] });
}

export function useSearchScenes() {
  return useMutation({
    mutationFn: (q: { farm_id: string; start: string; end: string; max_cloud_pct: number }) =>
      unwrap(api.GET("/api/satellite-scenes/search", { params: { query: q } })),
  });
}

export function useFetchScenes() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { farm_id: string; item_ids: string[] }) => unwrap(api.POST("/api/satellite-scenes/fetch", { body: { margin_m: 100, ...body } })),
    onSuccess: () => invalidateScenes(qc),
  });
}

export function useLoadSceneSample() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/satellite-scenes/sample")),
    onSuccess: () => invalidateScenes(qc),
  });
}

export function useUploadScene() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { file: File; origin: string; name: string; source_note: string; acquired_on: string; band_order: string; farm_id: string }) => {
      const form = new FormData();
      for (const [k, val] of Object.entries(v)) if (val) form.append(k, val);
      return unwrap(api.POST("/api/satellite-scenes", { body: form as never, bodySerializer: (b) => b as unknown as FormData }));
    },
    onSuccess: () => invalidateScenes(qc),
  });
}

export function useDeleteScene() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE("/api/satellite-scenes/{scene_id}", { params: { path: { scene_id: id } } })),
    onSuccess: () => invalidateScenes(qc),
  });
}

// --- security -----------------------------------------------------------------------------------------

export const useSecurityOverview = () =>
  useQuery({ queryKey: ["security", "overview"], queryFn: () => unwrap(api.GET("/api/security/overview")) });

export const useSecurityAccess = () =>
  useQuery({ queryKey: ["security", "access"], queryFn: () => unwrap(api.GET("/api/security/access")) });

export const useSecurityAudit = (q: { action: string; days: number }) =>
  useQuery({
    queryKey: ["security", "audit", q],
    queryFn: () => unwrap(api.GET("/api/security/audit", { params: { query: { action: q.action, days: q.days, limit: 300 } } })),
  });
