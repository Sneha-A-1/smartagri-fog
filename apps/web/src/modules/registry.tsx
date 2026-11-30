import {
  Activity,
  BookMarked,
  BrainCircuit,
  CalendarClock,
  ChartColumn,
  CloudSun,
  Crosshair,
  Database,
  Droplets,
  FileText,
  FlaskConical,
  FolderKanban,
  Funnel,
  Gauge,
  Layers,
  LayoutDashboard,
  Leaf,
  Library,
  type LucideIcon,
  Map as MapIcon,
  Network,
  Play,
  RadioTower,
  Settings,
  ShieldCheck,
  TestTubes,
  Tractor,
  Users,
} from "lucide-react";
import { type ComponentType, lazy } from "react";
import type en from "@/i18n/en";

export type GroupId = keyof typeof en.groups;
export type ModuleId = keyof typeof en.nav;
export type PageStatus = "implemented" | "simulated" | "needs-integration" | "planned";

export type ModuleManifest = {
  id: ModuleId;
  path: string;
  group: GroupId;
  icon: LucideIcon;
  status: PageStatus;
  /** Roadmap phase in which the page becomes functional. */
  phase: number;
  /** Permission needed to see the page in navigation. */
  permission?: string;
  /** What the page lets you do, in plain words. Shown on planned pages and in search. */
  description: string;
  component?: ComponentType;
};

export const GROUPS: GroupId[] = ["monitor", "data", "agri", "infrastructure", "research", "platform"];

/**
 * Every page in the application. To add a page: create its component and add one entry here.
 * Navigation, routing, search and status badges all come from this list.
 */
export const MODULES: ModuleManifest[] = [
  {
    id: "overview", path: "/", group: "monitor", icon: LayoutDashboard, status: "implemented", phase: 0,
    description: "Platform status, build progress, recent jobs and system health.",
    component: lazy(() => import("@/pages/Overview")),
  },
  {
    id: "digitalTwin", path: "/digital-twin", group: "monitor", icon: MapIcon, status: "implemented", phase: 2,
    permission: "project:read",
    description: "Map of farms, fields coloured by water status, sensors, valves and gateways, with switchable layers.",
    component: lazy(() => import("@/pages/DigitalTwin")),
  },
  {
    id: "farms", path: "/farms", group: "monitor", icon: Tractor, status: "implemented", phase: 2,
    permission: "project:read",
    description: "Farms and fields on a satellite map, with crop, sowing date, soil and irrigation method.",
    component: lazy(() => import("@/pages/Farms")),
  },
  {
    id: "devices", path: "/devices", group: "monitor", icon: RadioTower, status: "implemented", phase: 2,
    permission: "project:read",
    description: "Simulated and real sensors, weather stations, valves and gateways, with readings and token-based ingestion.",
    component: lazy(() => import("@/pages/Devices")),
  },
  {
    id: "acquisition", path: "/data/acquisition", group: "data", icon: Database, status: "implemented", phase: 3,
    permission: "project:read",
    description: "Upload CSV, Excel or JSON datasets, profile and validate them, map columns to sensor metrics.",
    component: lazy(() => import("@/pages/DataAcquisition")),
  },
  {
    id: "retrieval", path: "/data/retrieval", group: "data", icon: Funnel, status: "implemented", phase: 3,
    permission: "project:read",
    description: "Validate, detect, predict and reduce sensor streams at the edge, and see which readings become urgent tasks.",
    component: lazy(() => import("@/pages/Retrieval")),
  },
  {
    id: "processing", path: "/data/processing", group: "data", icon: FlaskConical, status: "implemented", phase: 6,
    permission: "job:read",
    description: "Data quality, PCA, clustering and anomaly detection on registered datasets, compared over seeded subsamples.",
    component: lazy(() => import("@/pages/Processing")),
  },
  {
    id: "irrigation", path: "/irrigation", group: "agri", icon: Droplets, status: "implemented", phase: 2,
    permission: "project:read",
    description: "FAO-56 soil-water balance per field and irrigation advice. Pump and valve control arrives with the device simulator.",
    component: lazy(() => import("@/pages/Irrigation")),
  },
  {
    id: "cropHealth", path: "/crop-health", group: "agri", icon: Leaf, status: "implemented", phase: 6,
    permission: "job:read",
    description: "Train classifiers on labelled leaf photos and diagnose new photos with confidence, cautions and per-class advice.",
    component: lazy(() => import("@/pages/CropHealth")),
  },
  {
    id: "weather", path: "/weather", group: "agri", icon: CloudSun, status: "implemented", phase: 2,
    permission: "project:read",
    description: "Daily weather per farm (Open-Meteo, station CSV or synthetic) and FAO-56 reference evapotranspiration.",
    component: lazy(() => import("@/pages/Weather")),
  },
  {
    id: "mlLab", path: "/ml-lab", group: "agri", icon: BrainCircuit, status: "implemented", phase: 6,
    permission: "job:read",
    description: "Compare classifiers and regressors with seeded cross-validation and tests, save model versions and predict.",
    component: lazy(() => import("@/pages/MlLab")),
  },
  {
    id: "topology", path: "/topology", group: "infrastructure", icon: Network, status: "implemented", phase: 1,
    permission: "plugin:read",
    description: "Drag-and-drop edge, fog and cloud nodes and links, or generate large topologies from parameters.",
    component: lazy(() => import("@/pages/Topologies")),
  },
  {
    id: "resources", path: "/resources", group: "infrastructure", icon: Gauge, status: "simulated", phase: 7,
    permission: "job:read",
    description: "Utilisation, queues, power, down time and link traffic per node over time, from traced simulations (live device monitoring is not implemented).",
    component: lazy(() => import("@/pages/Resources")),
  },
  {
    id: "catalogue", path: "/algorithms", group: "research", icon: Library, status: "implemented", phase: 0,
    permission: "plugin:read",
    description: "Browse every algorithm with its status, parameters and the phase it arrives in; run runnable ones.",
    component: lazy(() => import("@/pages/Catalogue")),
  },
  {
    id: "scheduling", path: "/scheduling", group: "research", icon: CalendarClock, status: "implemented", phase: 7,
    permission: "job:read",
    description: "Decision trace explaining why each scheduler placed tasks where it did, task timelines, and outcomes compared task by task.",
    component: lazy(() => import("@/pages/Scheduling")),
  },
  {
    id: "optimization", path: "/optimization", group: "research", icon: Crosshair, status: "implemented", phase: 4,
    permission: "job:read",
    description: "Benchmark GA, PSO, ACO, GWO, WOA and NSGA-II on identical scheduling windows, and train and test a DQN scheduler.",
    component: lazy(() => import("@/pages/Optimization")),
  },
  {
    id: "simulation", path: "/simulation", group: "research", icon: Play, status: "implemented", phase: 1,
    permission: "plugin:read",
    description: "Define workloads and run the discrete-event simulator on a saved topology.",
    component: lazy(() => import("@/pages/Simulation")),
  },
  {
    id: "experiments", path: "/experiments", group: "research", icon: TestTubes, status: "implemented", phase: 1,
    permission: "job:read",
    description: "Reproducible experiments: scenario, algorithms, seeded replications, significance tests and exports.",
    component: lazy(() => import("@/pages/Experiments")),
  },
  {
    id: "evaluation", path: "/evaluation", group: "research", icon: ChartColumn, status: "implemented", phase: 4,
    permission: "job:read",
    description: "Evaluate AURA against its ablations and the baselines on stress scenarios, with significance tests and hypothesis checks.",
    component: lazy(() => import("@/pages/Evaluation")),
  },
  {
    id: "literature", path: "/literature", group: "research", icon: BookMarked, status: "implemented", phase: 1,
    permission: "project:read",
    description: "Import BibTeX, screen with the PRISMA 2020 flow, tag papers and build the research-gap matrix.",
    component: lazy(() => import("@/pages/Literature")),
  },
  {
    id: "advanced", path: "/advanced", group: "research", icon: Layers, status: "implemented", phase: 7,
    permission: "job:read",
    description: "Federated learning across farms, explainable AI for saved models, remote sensing of fields from Sentinel-2, and Edge AI profiling of models.",
    component: lazy(() => import("@/pages/Advanced")),
  },
  {
    id: "jobs", path: "/jobs", group: "platform", icon: Activity, status: "implemented", phase: 0,
    permission: "job:read",
    description: "Background jobs with live progress, cancellation and results.",
    component: lazy(() => import("@/pages/Jobs")),
  },
  {
    id: "projects", path: "/projects", group: "platform", icon: FolderKanban, status: "implemented", phase: 0,
    permission: "project:read",
    description: "Create projects that group your experiments, datasets and results.",
    component: lazy(() => import("@/pages/Projects")),
  },
  {
    id: "reports", path: "/reports", group: "platform", icon: FileText, status: "implemented", phase: 5,
    permission: "job:read",
    description: "PDF, Excel and LaTeX reports, publication figures and reproducibility bundles.",
    component: lazy(() => import("@/pages/Reports")),
  },
  {
    id: "security", path: "/security", group: "platform", icon: ShieldCheck, status: "implemented", phase: 7,
    description: "Checks of the installation, device identities and signed readings, access rules, the audit log, HTTPS, and security-aware scheduling.",
    component: lazy(() => import("@/pages/SecurityPage")),
  },
  {
    id: "settings", path: "/settings", group: "platform", icon: Settings, status: "implemented", phase: 0,
    description: "Theme, language, beginner or researcher mode, and system information.",
    component: lazy(() => import("@/pages/SettingsPage")),
  },
  {
    id: "users", path: "/users", group: "platform", icon: Users, status: "implemented", phase: 0,
    permission: "user:manage",
    description: "Users, roles and permissions for multi-user deployments.",
    component: lazy(() => import("@/pages/UsersPage")),
  },
];

export function visibleModules(permissions: string[] | undefined): ModuleManifest[] {
  return MODULES.filter((m) => !m.permission || !permissions || permissions.includes(m.permission));
}
