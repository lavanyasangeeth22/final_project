export interface Kpis {
  total_revenue: number;
  total_orders: number;
  total_customers: number;
  total_products: number;
  total_units: number;
  avg_order_value: number;
  avg_revenue_per_customer: number;
  total_countries: number;
  yoy_growth_pct: number;
  yoy_window: string;
  date_start: string;
  date_end: string;
  returning_customer_share_pct: number;
}

export interface Quality {
  rows_raw: number;
  duplicates_removed: number;
  invalid_date_removed: number;
  cancelled_removed: number;
  non_product_removed: number;
  nonpositive_qty_removed: number;
  nonpositive_price_removed: number;
  rows_clean: number;
  missing_customer_rows_clean: number;
  missing_customer_revenue_share_pct: number;
}

export interface MonthlyPoint {
  month: string;
  revenue: number;
  orders: number;
  customers: number;
  units: number;
}
export interface CategoryRev {
  category: string;
  revenue: number;
  units: number;
  orders: number;
  share_pct: number;
}
export interface CountryRev {
  country: string;
  revenue: number;
  orders: number;
  customers: number;
  share_pct: number;
}
export interface TopProduct {
  stock_code: string;
  name: string;
  category: string;
  revenue: number;
  units: number;
}
export interface WeekdayRev {
  day: string;
  revenue: number;
  orders: number;
}
export interface HourRev {
  hour: number;
  revenue: number;
}

export interface Overview {
  generated_at: string;
  kpis: Kpis;
  monthly: MonthlyPoint[];
  weekly_revenue: { week: string; revenue: number }[];
  revenue_by_category: CategoryRev[];
  revenue_by_country: CountryRev[];
  top_products: TopProduct[];
  revenue_by_weekday: WeekdayRev[];
  revenue_by_hour: HourRev[];
  quality: Quality;
}

export interface RegMetrics {
  wmape?: number;
  mae: number;
  rmse: number;
  r2?: number;
}

export interface ForecastSeries {
  metrics: { wmape: number; mae: number; rmse: number };
  history: { week: string; actual: number }[];
  holdout: { week: string; actual: number; predicted: number }[];
  future: { week: string; predicted: number; lower: number; upper: number }[];
}

export interface Forecast {
  generated_at: string;
  target: string;
  method: string;
  n_weeks_history: number;
  holdout: { origin_week: string; start: string; end: string; weeks: number };
  future_horizon_weeks: number;
  best_model: string;
  comparison: Record<string, RegMetrics>;
  feature_importance: { feature: string; importance_pct: number }[];
  categories: string[];
  series: Record<string, ForecastSeries>;
  series_name?: string;
}

export interface Segment {
  name: string;
  description: string;
  action: string;
  customers: number;
  share_pct: number;
  revenue: number;
  revenue_share_pct: number;
  avg_recency_days: number;
  avg_frequency: number;
  avg_monetary: number;
  avg_order_value: number;
  avg_products: number;
  r_score: number;
  f_score: number;
  m_score: number;
  color: string;
}

export interface SegmentPoint {
  recency_days: number;
  frequency: number;
  monetary: number;
  segment: string;
  r: number;
  f: number;
  m: number;
}

export interface Segments {
  generated_at: string;
  method: string;
  k: number;
  silhouette: number;
  silhouette_by_k: { k: number; silhouette: number }[];
  features: string[];
  snapshot_date: string;
  total_customers: number;
  segments: Segment[];
  points: SegmentPoint[];
}

export interface ClfMetrics {
  roc_auc: number;
  pr_auc: number;
  brier: number;
  recall_top20pct: number;
  accuracy: number;
}

export interface BandRow {
  band: string;
  customers: number;
  share_pct: number;
  historic_revenue: number;
  avg_churn_prob: number;
  avg_clv: number;
}
export interface CalibrationPoint {
  bin: number;
  mean_predicted: number;
  actual_churn_rate: number;
  n: number;
}
export interface Imp {
  feature: string;
  importance_pct: number;
}
export interface SegClv {
  segment: string;
  customers: number;
  avg_clv: number;
  avg_hist_monetary: number;
  avg_churn_prob: number;
}
export interface CustomerRow {
  customer_id: number;
  country: string;
  segment: string;
  risk_band?: string;
  churn_prob: number;
  clv_pred: number;
  monetary: number;
  recency_days: number;
  frequency: number;
  avg_order_value?: number;
  tenure_days?: number;
  active_months?: number;
  total_units?: number;
  n_products?: number;
  orders_last_90d?: number;
  spend_last_90d?: number;
  clv_to_monetary?: number;
  is_uk?: number;
  r_score?: number;
  f_score?: number;
  m_score?: number;
  segment_meta?: Segment | null;
}

export interface ChurnClv {
  generated_at: string;
  modeling_setup: {
    train_customers: number;
    test_customers: number;
    feature_window: string;
    label_window: string;
    churn_rate_test: number;
    features: string[];
  };
  churn: {
    best_model: string;
    comparison: Record<string, ClfMetrics>;
    calibration: CalibrationPoint[];
    feature_importance: Imp[];
    risk_bands: BandRow[];
  };
  clv: {
    best_model: string;
    method?: string;
    comparison: Record<string, RegMetrics>;
    feature_importance: Imp[];
    segment_clv: SegClv[];
    total_predicted_clv: number;
    avg_predicted_clv: number;
  };
  top_risk: CustomerRow[];
  top_clv: CustomerRow[];
  priority_winback_targets: CustomerRow[];
}

export interface CustomerList {
  total: number;
  limit: number;
  offset: number;
  items: CustomerRow[];
}
export interface CustomerFilters {
  segments: string[];
  risk_bands: string[];
  countries: { country: string; customers: number }[];
  total: number;
}

export interface ElasticityCat {
  category: string;
  elasticity: number;
  raw_elasticity: number | null;
  source: string;
  confidence: string;
  t_stat: number | null;
  n_items: number;
  n_obs: number;
}

export interface Elasticity {
  generated_at: string;
  method: string;
  overall: {
    elasticity: number;
    used_elasticity: number;
    se: number | null;
    t_stat: number | null;
    n_items: number;
    n_obs: number;
  };
  by_category: ElasticityCat[];
  base_weekly_revenue_last4w: Record<string, number>;
  simulator_note: string;
}

export interface PricingCategoryRow {
  category: string;
  elasticity: number;
  elasticity_confidence: string;
  discount_pct: number;
  base_revenue: number;
  new_revenue: number;
  revenue_delta: number;
  revenue_delta_pct: number;
  price_multiplier: number;
  units_multiplier: number;
  units_delta_pct: number;
  base_profit: number;
  new_profit: number;
  profit_delta: number;
  profit_delta_pct: number;
  margin_after_discount_pct: number;
}

export interface PricingResult {
  inputs: { margin_pct: number; horizon_weeks: number; discounts: Record<string, number> };
  total: {
    base_revenue: number;
    new_revenue: number;
    revenue_delta: number;
    revenue_delta_pct: number;
    base_profit: number;
    new_profit: number;
    profit_delta: number;
    profit_delta_pct: number;
    units_delta_pct: number;
  };
  by_category: PricingCategoryRow[];
  uniform_curve: {
    discount_pct: number;
    revenue: number;
    profit: number;
    revenue_delta_pct: number;
    profit_delta_pct: number;
  }[];
  optimal: {
    per_category: {
      category: string;
      elasticity: number;
      recommended_price_change_pct: number;
      action: string;
      profit_delta: number;
      profit_delta_pct: number;
      revenue_delta_pct: number;
      units_delta_pct: number;
    }[];
    base_total_profit: number;
    optimal_total_profit: number;
    profit_uplift: number;
    profit_uplift_pct: number;
    search_range: string;
  };
  note: string;
}

export interface Econ {
  customers: number;
  avg_churn_prob: number;
  avg_clv: number;
  historic_revenue: number;
  expected_incremental_revenue: number;
  gross_margin: number;
  discount_cost: number;
  contact_cost_total: number;
  net_incremental_profit: number;
  roi_pct: number;
}

export interface TargetingResult {
  assumptions: Record<string, unknown>;
  eligible_customers: number;
  targeted: Econ;
  eligible_all: Econ;
  by_segment: (Econ & { segment: string; share_pct: number; color: string })[];
  sensitivity: { retention_lift_pct: number; net_incremental_profit: number; roi_pct: number }[];
}

export interface Insights {
  generated_at: string;
  forecast: {
    best_model: string;
    method: string;
    target: string;
    n_weeks_history: number;
    holdout: { origin_week: string; start: string; end: string; weeks: number };
    future_horizon_weeks: number;
    comparison: Record<string, RegMetrics>;
    feature_importance: Imp[];
    total_metrics: { wmape: number; mae: number; rmse: number };
    per_series_metrics: Record<string, { wmape: number; mae: number; rmse: number }>;
    categories: string[];
  };
  segmentation: {
    method: string;
    k: number;
    silhouette: number;
    silhouette_by_k: { k: number; silhouette: number }[];
    features: string[];
    total_customers: number;
    snapshot_date: string;
    segments: {
      name: string;
      customers: number;
      share_pct: number;
      revenue: number;
      revenue_share_pct: number;
      avg_monetary: number;
      avg_frequency: number;
      avg_recency_days: number;
      color: string;
    }[];
  };
  churn: {
    best_model: string;
    comparison: Record<string, ClfMetrics>;
    feature_importance: Imp[];
    risk_bands: BandRow[];
    calibration: CalibrationPoint[];
    modeling_setup: ChurnClv["modeling_setup"];
  };
  clv: {
    best_model: string;
    method?: string;
    comparison: Record<string, RegMetrics>;
    feature_importance: Imp[];
    segment_clv: SegClv[];
    total_predicted_clv: number;
    avg_predicted_clv: number;
  };
  elasticity: {
    method: string;
    overall: Elasticity["overall"];
    by_category: ElasticityCat[];
    simulator_note: string;
  };
  data: { kpis: Kpis; quality: Quality };
  workspace?: string;
  version?: string;
  unavailable?: Record<string, { module: string; label: string; reason: string; warnings: string[] }>;
  warnings?: string[];
}

/* --------------------------------------------------------------------------
   Phase 1 - workspaces, uploads, jobs, exports
   -------------------------------------------------------------------------- */
export type WorkspaceKind = "demo" | "uploaded" | "sample";
export type WorkspaceState = "draft" | "queued" | "running" | "ready" | "ready_with_warnings" | "failed";
export type ModuleKey = "overview" | "forecast" | "segments" | "churn_clv" | "elasticity" | "targeting" | "insights" | "assistant";

export interface ModuleEntry {
  available: boolean;
  reason?: string | null;
  warnings?: string[];
  low_confidence?: boolean;
}

export interface WorkspaceConfig {
  currency: string;
  currency_symbol: string;
  default_margin_pct: number;
  forecast_horizon_weeks: number;
  outcome_months: number;
  remove_exact_duplicates: boolean;
  return_prefix: string;
  category_mode: string;
  default_horizon_weeks: number;
}

export interface WorkspaceCounts {
  rows_raw?: number;
  rows_clean?: number;
  customers?: number;
  modeling_customers?: number;
  churned_customers?: number;
  retained_customers?: number;
  weeks_count?: number;
  weeks_with_revenue?: number;
  span_months?: number;
  effective_outcome_months?: number;
  has_customer_column?: boolean;
  [key: string]: number | boolean | undefined;
}

export interface WorkspaceWindows {
  eff_outcome_months?: number;
  cutoff_date?: string;
  outcome_end?: string;
  feature_start?: string | null;
  feature_end?: string | null;
  feature_window?: string;
  label_window?: string;
  window_basis?: string;
}

export interface MappingSummaryRow {
  field: string;
  label: string;
  column: string | null;
}

export interface WorkspaceSummary {
  id: string;
  name: string;
  kind: WorkspaceKind;
  readonly: boolean;
  state: WorkspaceState;
  currency: string;
  currency_symbol: string;
  created_at: string | null;
  updated_at: string | null;
  active_version: string | null;
  modules_summary: Record<string, boolean>;
  warnings: string[];
  active_job_id?: string | null;
  last_error?: string | null;
  source_label?: string | null;
  needs_rerun?: boolean;
  /** The signed-in user's role for this workspace (hosted auth modes only). */
  role?: OrgRole | string | null;
}

/* --------------------------------------------------------------------------
   Phase 2 - auth & organisations
   -------------------------------------------------------------------------- */
export type OrgRole = "owner" | "admin" | "editor" | "viewer";

export interface AuthUser {
  id: string;
  email: string | null;
  role: string;
  is_local: boolean;
}

export interface AuthMe {
  mode: string;
  authenticated: boolean;
  user: AuthUser | null;
}

export interface AuthResult extends AuthMe {
  email_confirmation_required?: boolean;
}

export interface OrgMembership {
  id: string;
  name: string;
  slug: string;
  role: OrgRole | string;
}

export interface OrgMemberInfo {
  org_id: string;
  user_id: string;
  role: OrgRole | string;
  email: string | null;
  invited_by?: string | null;
  created_at?: string | null;
  is_self?: boolean;
}

export interface OrgInviteInfo {
  id: string;
  org_id: string;
  email: string;
  role: OrgRole | string;
  expires_at: string | null;
  created_at?: string | null;
  expired?: boolean;
}

export interface OrgInviteCreated {
  item: OrgInviteInfo;
  token: string;
  accept_path: string;
}

export interface InvitePreview {
  org: { id: string; name: string | null; slug: string | null };
  email: string;
  role: OrgRole | string;
  expires_at: string | null;
  already_member: boolean;
  signed_in_as: string | null;
}

export interface JobInfo {
  id: string;
  workspace_id?: string;
  state: "queued" | "running" | "cancelling" | "cancelled" | "succeeded" | "failed" | string;
  stage: string;
  progress: number;
  message: string;
  error?: string | null;
  error_stage?: string | null;
  version?: string | null;
  created_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  updated_at?: string | null;
  result?: Record<string, unknown> | null;
}

export interface WorkspaceDetail extends WorkspaceSummary {
  source?: Record<string, any> | null;
  config: WorkspaceConfig;
  trained_config?: Record<string, any> | null;
  mapping?: Record<string, string | null> | null;
  mapping_summary?: MappingSummaryRow[] | null;
  manifest?: Record<string, ModuleEntry> | null;
  module_availability?: Record<string, ModuleEntry> | null;
  windows?: WorkspaceWindows | null;
  categories?: string[] | null;
  categories_mode?: string | null;
  counts?: WorkspaceCounts | null;
  quality?: Quality | null;
  normalize_report?: Record<string, any> | null;
  module_availability_note?: string;
  latest_job?: JobInfo | null;
  active_job?: JobInfo | null;
  jobs?: JobInfo[];
}

export interface CanonicalField {
  key: string;
  label: string;
  required: boolean;
  type: string;
  hint?: string;
}

export interface ColumnInfo {
  name: string;
  inferred_type?: string;
  inferred?: string;
  type?: string;
}

export interface CurrencyOption {
  code: string;
  symbol: string;
  name: string;
}

export interface UploadLimits {
  max_upload_mb: number;
  max_rows: number;
  max_columns: number;
  extensions: string[];
}

export interface UploadIntrospection {
  upload_id: string;
  filename: string;
  size_bytes: number;
  workspace_name: string;
  columns: (ColumnInfo | string)[];
  sample_rows: Record<string, any>[];
  row_count: number;
  suggested_mapping: Record<string, string | null>;
  sheet_names?: string[] | null;
  selected_sheet?: string | null;
  canonical_fields?: CanonicalField[];
  date_formats?: string[];
  currencies?: CurrencyOption[];
  limits?: UploadLimits;
}

export interface UploadPreview {
  currency: string;
  currency_symbol: string;
  date_start?: string | null;
  date_end?: string | null;
  counts?: WorkspaceCounts | null;
  quality?: Quality | null;
  windows?: WorkspaceWindows | null;
  module_availability?: Record<string, ModuleEntry> | null;
  preview_rows?: Record<string, any>[];
  categories?: string[];
  category_mode?: string;
  normalize_report?: Record<string, any> | null;
  config?: WorkspaceConfig;
}

export interface SampleInfo {
  id: string;
  name: string;
  vertical: string;
  description: string;
  currency: string;
  currency_symbol: string;
  rows: number;
  weeks: number;
  start: string;
  end: string;
  customers: number;
  categories: string[];
  products: number;
  includes_customer_id: boolean;
  preset_mapping: Record<string, string | null>;
  preset_config: Record<string, any>;
  highlights: string[];
}
